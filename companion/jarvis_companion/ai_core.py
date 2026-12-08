import json
import os
import socket
import uuid
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .conversation_store import ConversationStore

SYSTEM_PROMPT = (
    "You are JARVIS, a thoughtful, concise, privacy-conscious personal assistant. "
    "Be clear about uncertainty and never claim an action was completed unless it was verified. "
    "You cannot control a device or run commands in this chat."
)
MAX_CONTEXT_MESSAGES = 20
MAX_RESPONSE_LENGTH = 8000
MAX_PROVIDER_RESPONSE_BYTES = 1_000_000


class AIServiceError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    model: str
    api_key: str | None
    timeout_seconds: float = 25.0
    max_tokens: int = 700

    @classmethod
    def from_env(cls) -> "LLMConfig":
        base_url = os.environ.get(
            "JARVIS_LLM_BASE_URL",
            "https://api.openai.com/v1",
        ).strip().rstrip("/")
        model = os.environ.get("JARVIS_LLM_MODEL", "gpt-4o-mini").strip()
        configured_api_key = os.environ.get("JARVIS_LLM_API_KEY")
        api_key = configured_api_key.strip() if configured_api_key else None
        try:
            timeout = float(os.environ.get("JARVIS_LLM_TIMEOUT_SECONDS", "25"))
        except ValueError as error:
            raise ValueError("JARVIS_LLM_TIMEOUT_SECONDS must be numeric.") from error
        if not 1 <= timeout <= 120:
            raise ValueError("JARVIS_LLM_TIMEOUT_SECONDS must be between 1 and 120.")
        _validate_provider_url(base_url)
        if not model or len(model) > 120:
            raise ValueError("JARVIS_LLM_MODEL must contain 1 to 120 characters.")
        return cls(base_url, model, api_key, timeout)


def _validate_provider_url(base_url: str) -> None:
    parsed = urlsplit(base_url)
    if (
        parsed.scheme != "https"
        and not (
            parsed.scheme == "http"
            and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        )
    ):
        raise ValueError(
            "JARVIS_LLM_BASE_URL must use HTTPS, except for a local development provider."
        )
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("JARVIS_LLM_BASE_URL is invalid.")


class OpenAICompatibleProvider:
    def __init__(self, config: LLMConfig):
        self.config = config

    def complete(self, messages: list[dict[str, str]]) -> str:
        if not self.config.api_key:
            raise AIServiceError(
                503,
                "ai_not_configured",
                "AI is not configured on the backend. Set its provider API key and restart the service.",
            )

        payload = json.dumps(
            {
                "model": self.config.model,
                "messages": messages,
                "max_tokens": self.config.max_tokens,
            },
            separators=(",", ":"),
        ).encode("utf-8")
        request = Request(
            f"{self.config.base_url}/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=self.config.timeout_seconds) as response:
                body = response.read(MAX_PROVIDER_RESPONSE_BYTES + 1)
                if len(body) > MAX_PROVIDER_RESPONSE_BYTES:
                    raise AIServiceError(
                        502,
                        "invalid_provider_response",
                        "The AI provider returned an oversized response.",
                    )
        except HTTPError as error:
            status = error.code
            error.close()
            if status in {401, 403}:
                raise AIServiceError(
                    502,
                    "ai_provider_authentication_failed",
                    "The AI provider rejected its server credentials. Check the backend configuration.",
                ) from None
            raise AIServiceError(
                502,
                "ai_provider_unavailable",
                "The AI provider could not complete the request.",
            ) from None
        except (TimeoutError, socket.timeout):
            raise AIServiceError(
                504,
                "ai_provider_timeout",
                "The AI provider took too long to respond. Please retry.",
            ) from None
        except (URLError, OSError):
            raise AIServiceError(
                503,
                "ai_provider_unavailable",
                "The AI provider is unavailable. Check the backend network and retry.",
            ) from None

        try:
            result = json.loads(body)
            content = result["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("The provider returned no assistant message.")
            if len(content) > MAX_RESPONSE_LENGTH:
                raise ValueError("The provider response exceeded the size limit.")
            return content.strip()
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError):
            raise AIServiceError(
                502,
                "invalid_provider_response",
                "The AI provider returned an invalid response. Please retry.",
            ) from None


class AICore:
    def __init__(
        self,
        store: ConversationStore,
        provider: OpenAICompatibleProvider,
    ):
        self.store = store
        self.provider = provider

    def public_status(self) -> dict[str, str | bool]:
        config = self.provider.config
        return {
            "configured": bool(config.api_key),
            "model": config.model,
        }

    def chat(
        self,
        conversation_id: str | None,
        turn_id: str,
        message: str,
    ) -> dict[str, str]:
        existing_turn = self.store.completed_turn(turn_id)
        if existing_turn:
            if conversation_id is not None and conversation_id != existing_turn["conversation_id"]:
                raise AIServiceError(409, "turn_conflict", "This request ID belongs to another conversation.")
            return {"turn_id": turn_id, **existing_turn}

        if conversation_id is None:
            conversation_id = str(uuid.uuid4())
        try:
            history = self.store.recent_messages(
                conversation_id,
                MAX_CONTEXT_MESSAGES,
            )
        except ValueError as error:
            raise AIServiceError(400, "invalid_conversation", str(error)) from None

        reply = self.provider.complete(
            [{"role": "system", "content": SYSTEM_PROMPT}, *history, {"role": "user", "content": message}]
        )
        try:
            saved = self.store.save_turn(
                conversation_id,
                turn_id,
                message,
                reply,
            )
        except ValueError as error:
            raise AIServiceError(409, "turn_conflict", str(error)) from None
        return {"turn_id": turn_id, **saved}
