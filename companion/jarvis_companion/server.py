import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .ai_core import AICore, AIServiceError, LLMConfig, OpenAICompatibleProvider
from .conversation_store import ConversationStore
from .system_monitor import get_system_status

LOGGER = logging.getLogger("jarvis.companion")
TOKEN_ENV = "JARVIS_COMPANION_TOKEN"
PORT_ENV = "JARVIS_COMPANION_PORT"
HOSTS_ENV = "JARVIS_COMPANION_ALLOWED_HOSTS"
DB_PATH_ENV = "JARVIS_DATABASE_PATH"
RETENTION_DAYS_ENV = "JARVIS_CONVERSATION_RETENTION_DAYS"
DEFAULT_PORT = 8765
MIN_TOKEN_LENGTH = 32
MAX_REQUEST_BYTES = 16_384
MAX_USER_MESSAGE_LENGTH = 4000
MAX_MEMORY_LENGTH = 1000
MAX_MEMORY_CATEGORY_LENGTH = 40
TURN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
MAX_REQUESTS_PER_MINUTE = 12
MAX_MEMORY_REQUESTS_PER_MINUTE = 30


def _validate_token(token: str) -> str:
    if len(token) < MIN_TOKEN_LENGTH or any(char.isspace() for char in token):
        raise ValueError(
            f"{TOKEN_ENV} must contain at least {MIN_TOKEN_LENGTH} "
            "non-whitespace characters."
        )
    return token


def load_or_create_token(path: Path) -> str:
    configured = os.environ.get(TOKEN_ENV)
    if configured is not None:
        return _validate_token(configured)

    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(
            path,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except FileExistsError:
        return _validate_token(path.read_text(encoding="utf-8").strip())

    token = secrets.token_urlsafe(48)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as token_file:
            token_file.write(token)
            token_file.write("\n")
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return token


def _token_file_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise RuntimeError("LOCALAPPDATA is not set; the Windows companion cannot start.")
    return Path(local_app_data) / "JARVIS" / "companion-token"


def _database_path() -> Path:
    configured = os.environ.get(DB_PATH_ENV)
    if configured:
        return Path(configured)
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise RuntimeError(f"Set {DB_PATH_ENV} when LOCALAPPDATA is not available.")
    return Path(local_app_data) / "JARVIS" / "conversations.sqlite3"


def _allowed_hosts() -> frozenset[str]:
    configured = os.environ.get(HOSTS_ENV, "")
    return frozenset(
        {"localhost", "127.0.0.1"}
        | {
            host.strip().lower()
            for host in configured.split(",")
            if host.strip()
        }
    )


def _validated_retention_days() -> int:
    configured = os.environ.get(RETENTION_DAYS_ENV, "30")
    try:
        retention_days = int(configured)
    except ValueError as error:
        raise ValueError(f"{RETENTION_DAYS_ENV} must be a whole number.") from error
    if not 1 <= retention_days <= 3650:
        raise ValueError(f"{RETENTION_DAYS_ENV} must be between 1 and 3650.")
    return retention_days


class RateLimiter:
    def __init__(self):
        self._lock = threading.Lock()
        self._windows: dict[str, tuple[int, int]] = {}

    def allow(self, identity: str, limit: int, now: float | None = None) -> tuple[bool, int]:
        current_time = time.monotonic() if now is None else now
        window = int(current_time // 60)
        with self._lock:
            previous_window, count = self._windows.get(identity, (window, 0))
            if previous_window != window:
                count = 0
            if count >= limit:
                self._windows[identity] = (window, count)
                return False, max(1, 60 - int(current_time % 60))
            self._windows[identity] = (window, count + 1)
            if len(self._windows) > 1024:
                self._windows = {
                    key: value
                    for key, value in self._windows.items()
                    if value[0] == window
                }
            return True, 0


class CompanionRequestHandler(BaseHTTPRequestHandler):
    server_version = "JARVIS-Companion/0.1"
    sys_version = ""
    expected_token = ""
    status_provider: Callable[[], dict[str, object]] = get_system_status
    store: ConversationStore | None = None
    ai_core: AICore | None = None
    allowed_hosts: frozenset[str] = frozenset({"localhost", "127.0.0.1"})
    rate_limiter = RateLimiter()

    def _send_json(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _has_local_host(self) -> bool:
        host_header = self.headers.get("Host", "")
        if host_header.startswith("["):
            host, separator, remainder = host_header[1:].partition("]")
            port = remainder[1:] if remainder.startswith(":") else ""
            separator = bool(remainder)
        else:
            host, separator, port = host_header.partition(":")
        if host.lower() not in self.allowed_hosts:
            return False
        if separator:
            if not port or not port.isdecimal():
                return False
            if host.lower() not in {"localhost", "127.0.0.1"}:
                try:
                    return 1 <= int(port) <= 65535
                except ValueError:
                    return False
            try:
                return int(port) == self.server.server_port
            except ValueError:
                return False
        return True

    def _is_authorized(self) -> bool:
        authorization = self.headers.get("Authorization", "")
        scheme, separator, token = authorization.partition(" ")
        return (
            separator == " "
            and scheme.lower() == "bearer"
            and hmac.compare_digest(token, self.expected_token)
        )

    def _authorize(self) -> bool:
        if not self._has_local_host():
            self._send_json(403, {"error": "local_host_required"})
            return False
        if not self._is_authorized():
            self._send_json(401, {"error": "unauthorized"})
            return False
        return True

    def _limit_request(self, limit: int, scope: str) -> bool:
        token_hash = hashlib.sha256(self.expected_token.encode()).hexdigest()
        identity = f"{scope}:{token_hash}"
        allowed, retry_after = self.rate_limiter.allow(identity, limit)
        if allowed:
            return True
        self.send_response(429)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Retry-After", str(retry_after))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b'{"error":"rate_limited","message":"Too many requests. Please retry shortly."}')
        return False

    def _read_json(self) -> dict[str, Any] | None:
        content_type = self.headers.get("Content-Type", "")
        if content_type.split(";", 1)[0].strip().lower() != "application/json":
            self._send_json(415, {"error": "application_json_required"})
            return None
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._send_json(400, {"error": "invalid_content_length"})
            return None
        if length < 1:
            self._send_json(400, {"error": "empty_request"})
            return None
        if length > MAX_REQUEST_BYTES:
            self._send_json(413, {"error": "request_too_large"})
            return None
        try:
            body = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json(400, {"error": "invalid_json"})
            return None
        if not isinstance(body, dict):
            self._send_json(400, {"error": "json_object_required"})
            return None
        return body

    def _validate_memory(self, body: dict[str, Any]) -> tuple[str, str] | None:
        if body.get("confirmed") is not True:
            self._send_json(400, {"error": "explicit_memory_confirmation_required"})
            return None
        content = body.get("content")
        category = body.get("category")
        if not isinstance(content, str) or not 1 <= len(content.strip()) <= MAX_MEMORY_LENGTH:
            self._send_json(400, {"error": "invalid_memory_content"})
            return None
        if (
            not isinstance(category, str)
            or not 1 <= len(category.strip()) <= MAX_MEMORY_CATEGORY_LENGTH
        ):
            self._send_json(400, {"error": "invalid_memory_category"})
            return None
        return content.strip(), category.strip()

    def do_GET(self) -> None:
        if not self._has_local_host():
            self._send_json(403, {"error": "local_host_required"})
            return

        route = urlsplit(self.path).path
        if route == "/health":
            self._send_json(200, {"status": "ok"})
            return
        if not route.startswith("/api/v1/"):
            self._send_json(404, {"error": "not_found"})
            return
        if not self._authorize():
            return

        if route == "/api/v1/system/status":
            try:
                status = self.status_provider()
            except (OSError, RuntimeError, ValueError):
                LOGGER.exception("Could not read Windows system metrics.")
                self._send_json(503, {"error": "system_metrics_unavailable"})
                return
            self._send_json(200, {"status": status})
            return

        if route == "/api/v1/ai/status":
            if self.ai_core is None:
                self._send_json(200, {"configured": False, "model": ""})
            else:
                self._send_json(200, self.ai_core.public_status())
            return

        if self.store is None:
            self._send_json(503, {"error": "storage_unavailable"})
            return
        if route == "/api/v1/conversations":
            if not self._limit_request(MAX_MEMORY_REQUESTS_PER_MINUTE, "read"):
                return
            try:
                conversations = self.store.list_conversations()
            except sqlite3.Error:
                LOGGER.exception("Could not read conversation history.")
                self._send_json(503, {"error": "storage_unavailable"})
                return
            self._send_json(200, {"conversations": conversations})
            return
        if route.startswith("/api/v1/conversations/"):
            if not self._limit_request(MAX_MEMORY_REQUESTS_PER_MINUTE, "read"):
                return
            conversation_id = route.removeprefix("/api/v1/conversations/")
            try:
                conversation = self.store.get_conversation(conversation_id)
            except ValueError:
                self._send_json(400, {"error": "invalid_conversation_id"})
                return
            except sqlite3.Error:
                LOGGER.exception("Could not read a conversation.")
                self._send_json(503, {"error": "storage_unavailable"})
                return
            if conversation is None:
                self._send_json(404, {"error": "conversation_not_found"})
                return
            self._send_json(200, {"conversation": conversation})
            return
        if route == "/api/v1/memories":
            if not self._limit_request(MAX_MEMORY_REQUESTS_PER_MINUTE, "read"):
                return
            try:
                memories = self.store.list_memories()
            except sqlite3.Error:
                LOGGER.exception("Could not read saved memories.")
                self._send_json(503, {"error": "storage_unavailable"})
                return
            self._send_json(200, {"memories": memories})
            return
        if route.startswith("/api/v1/memories/"):
            if not self._limit_request(MAX_MEMORY_REQUESTS_PER_MINUTE, "read"):
                return
            memory_id = route.removeprefix("/api/v1/memories/")
            try:
                memory_id = str(uuid.UUID(memory_id))
            except ValueError:
                self._send_json(400, {"error": "invalid_memory_id"})
                return
            try:
                memory = next(
                    (item for item in self.store.list_memories() if item["id"] == memory_id),
                    None,
                )
            except sqlite3.Error:
                LOGGER.exception("Could not read a saved memory.")
                self._send_json(503, {"error": "storage_unavailable"})
                return
            if memory is None:
                self._send_json(404, {"error": "memory_not_found"})
                return
            self._send_json(200, {"memory": memory})
            return

        self._send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if not self._authorize():
            return
        route = urlsplit(self.path).path
        if route == "/api/v1/chat":
            if not self._limit_request(MAX_REQUESTS_PER_MINUTE, "chat"):
                return
            body = self._read_json()
            if body is None:
                return
            if set(body) != {"conversation_id", "turn_id", "message"}:
                self._send_json(400, {"error": "invalid_chat_request"})
                return
            conversation_id = body["conversation_id"]
            if conversation_id is not None:
                try:
                    conversation_id = str(uuid.UUID(conversation_id))
                except (ValueError, AttributeError, TypeError):
                    self._send_json(400, {"error": "invalid_conversation_id"})
                    return
            turn_id = body["turn_id"]
            if not isinstance(turn_id, str) or not TURN_ID_PATTERN.fullmatch(turn_id):
                self._send_json(400, {"error": "invalid_turn_id"})
                return
            message = body["message"]
            if not isinstance(message, str) or not 1 <= len(message.strip()) <= MAX_USER_MESSAGE_LENGTH:
                self._send_json(400, {"error": "invalid_message"})
                return
            if self.ai_core is None:
                self._send_json(503, {"error": "ai_not_configured"})
                return
            try:
                result = self.ai_core.chat(conversation_id, turn_id, message.strip())
            except AIServiceError as error:
                self._send_json(error.status, {"error": error.code, "message": error.message})
                return
            except (OSError, RuntimeError, ValueError):
                LOGGER.exception("The AI request failed.")
                self._send_json(503, {"error": "ai_request_failed", "message": "JARVIS could not complete that request. Please retry."})
                return
            except sqlite3.Error:
                LOGGER.exception("Could not save an AI conversation.")
                self._send_json(503, {"error": "storage_unavailable", "message": "JARVIS could not save this response. Please retry."})
                return
            self._send_json(200, result)
            return

        if route == "/api/v1/memories":
            if not self._limit_request(MAX_MEMORY_REQUESTS_PER_MINUTE, "memory"):
                return
            if self.store is None:
                self._send_json(503, {"error": "storage_unavailable"})
                return
            body = self._read_json()
            if body is None:
                return
            if set(body) != {"content", "category", "confirmed"}:
                self._send_json(400, {"error": "invalid_memory_request"})
                return
            memory = self._validate_memory(body)
            if memory is None:
                return
            try:
                created = self.store.create_memory(*memory)
            except sqlite3.Error:
                LOGGER.exception("Could not save a user-approved memory.")
                self._send_json(503, {"error": "storage_unavailable"})
                return
            self._send_json(201, {"memory": created})
            return

        self._send_json(404, {"error": "not_found"})

    def do_PUT(self) -> None:
        if not self._authorize():
            return
        route = urlsplit(self.path).path
        if not route.startswith("/api/v1/memories/"):
            self._send_json(404, {"error": "not_found"})
            return
        if not self._limit_request(MAX_MEMORY_REQUESTS_PER_MINUTE, "memory"):
            return
        if self.store is None:
            self._send_json(503, {"error": "storage_unavailable"})
            return
        memory_id = route.removeprefix("/api/v1/memories/")
        try:
            memory_id = str(uuid.UUID(memory_id))
        except ValueError:
            self._send_json(400, {"error": "invalid_memory_id"})
            return
        body = self._read_json()
        if body is None:
            return
        if set(body) != {"content", "category", "confirmed"}:
            self._send_json(400, {"error": "invalid_memory_request"})
            return
        memory = self._validate_memory(body)
        if memory is None:
            return
        try:
            updated = self.store.update_memory(memory_id, *memory)
        except sqlite3.Error:
            LOGGER.exception("Could not update a user-approved memory.")
            self._send_json(503, {"error": "storage_unavailable"})
            return
        if updated is None:
            self._send_json(404, {"error": "memory_not_found"})
            return
        self._send_json(200, {"memory": updated})

    def do_DELETE(self) -> None:
        if not self._authorize():
            return
        route = urlsplit(self.path).path
        if not self._limit_request(MAX_MEMORY_REQUESTS_PER_MINUTE, "delete"):
            return
        if self.store is None:
            self._send_json(503, {"error": "storage_unavailable"})
            return
        if route.startswith("/api/v1/conversations/"):
            conversation_id = route.removeprefix("/api/v1/conversations/")
            try:
                deleted = self.store.delete_conversation(conversation_id)
            except ValueError:
                self._send_json(400, {"error": "invalid_conversation_id"})
                return
            except sqlite3.Error:
                LOGGER.exception("Could not delete a conversation.")
                self._send_json(503, {"error": "storage_unavailable"})
                return
            if not deleted:
                self._send_json(404, {"error": "conversation_not_found"})
                return
            self._send_json(200, {"deleted": True})
            return
        if route.startswith("/api/v1/memories/"):
            memory_id = route.removeprefix("/api/v1/memories/")
            try:
                deleted = self.store.delete_memory(memory_id)
            except ValueError:
                self._send_json(400, {"error": "invalid_memory_id"})
                return
            except sqlite3.Error:
                LOGGER.exception("Could not delete a saved memory.")
                self._send_json(503, {"error": "storage_unavailable"})
                return
            if not deleted:
                self._send_json(404, {"error": "memory_not_found"})
                return
            self._send_json(200, {"deleted": True})
            return
        self._send_json(404, {"error": "not_found"})

    def do_PATCH(self) -> None:
        self._send_json(405, {"error": "method_not_allowed"})

    def log_message(self, format: str, *args: object) -> None:
        LOGGER.info("%s - %s", self.address_string(), format % args)


def make_server(
    host: str,
    port: int,
    token: str,
    status_provider: Callable[[], dict[str, object]] = get_system_status,
    store: ConversationStore | None = None,
    ai_core: AICore | None = None,
    allowed_hosts: frozenset[str] = frozenset({"localhost", "127.0.0.1"}),
) -> ThreadingHTTPServer:
    _validate_token(token)
    handler = type(
        "ConfiguredCompanionRequestHandler",
        (CompanionRequestHandler,),
        {
            "expected_token": token,
            "status_provider": staticmethod(status_provider),
            "store": store,
            "ai_core": ai_core,
            "allowed_hosts": allowed_hosts,
            "rate_limiter": RateLimiter(),
        },
    )
    return ThreadingHTTPServer((host, port), handler)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    configured_port = os.environ.get(PORT_ENV, str(DEFAULT_PORT))
    try:
        port = int(configured_port)
    except ValueError as error:
        raise ValueError(f"{PORT_ENV} must be a valid TCP port.") from error
    if not 1024 <= port <= 65535:
        raise ValueError(f"{PORT_ENV} must be between 1024 and 65535.")

    token_path = _token_file_path()
    token = load_or_create_token(token_path)
    store = ConversationStore(_database_path())
    retention_days = _validated_retention_days()
    deleted_conversations = store.delete_expired_conversations(retention_days)
    if deleted_conversations:
        LOGGER.info("Pruned %s expired conversations.", deleted_conversations)
    ai_core = AICore(store, OpenAICompatibleProvider(LLMConfig.from_env()))
    server = make_server(
        "127.0.0.1",
        port,
        token,
        store=store,
        ai_core=ai_core,
        allowed_hosts=_allowed_hosts(),
    )
    LOGGER.info("JARVIS companion listening on http://127.0.0.1:%s", port)
    if os.environ.get(TOKEN_ENV) is None:
        LOGGER.info("Bearer token is stored locally at %s", token_path)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOGGER.info("JARVIS companion stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
