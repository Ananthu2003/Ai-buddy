import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from companion.jarvis_companion.conversation_store import ConversationStore
from companion.jarvis_companion.server import RateLimiter, load_or_create_token, make_server


class FakeAICore:
    def __init__(self):
        self.calls = []

    def public_status(self):
        return {"configured": True, "model": "test-model"}

    def chat(self, conversation_id, turn_id, message):
        self.calls.append((conversation_id, turn_id, message))
        return {
            "conversation_id": conversation_id or "45b3e780-d734-4d15-9c55-f8345fe4a9eb",
            "turn_id": turn_id,
            "reply": "The configured assistant replied.",
            "created_at": "2026-11-09T00:00:00.000Z",
        }


class CompanionServerTests(unittest.TestCase):
    def setUp(self):
        self.token = "test-token-with-more-than-thirty-two-characters"
        self.directory = tempfile.TemporaryDirectory()
        self.store = ConversationStore(Path(self.directory.name) / "chat.sqlite3")
        self.ai_core = FakeAICore()
        self.server = make_server(
            "127.0.0.1",
            0,
            self.token,
            lambda: {"cpu_percent": 12.5},
            store=self.store,
            ai_core=self.ai_core,
            allowed_hosts=frozenset({"localhost", "127.0.0.1", "jarvis.example.com"}),
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.directory.cleanup()

    def request(self, path, headers=None, method="GET", body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        body = response.read()
        result = response.status, response.headers, body
        connection.close()
        return result

    def test_health_is_available_without_exposing_system_data(self):
        status, headers, body = self.request("/health")

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))

    def test_system_status_requires_bearer_token(self):
        status, _, body = self.request("/api/v1/system/status")

        self.assertEqual(status, 401)
        self.assertEqual(json.loads(body), {"error": "unauthorized"})

    def test_valid_bearer_token_returns_system_status(self):
        status, headers, body = self.request(
            "/api/v1/system/status",
            {"Authorization": f"Bearer {self.token}"},
        )

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": {"cpu_percent": 12.5}})
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")

    def test_rejects_foreign_host_header(self):
        status, _, body = self.request(
            "/api/v1/system/status",
            {"Host": "attacker.example", "Authorization": f"Bearer {self.token}"},
        )

        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body), {"error": "local_host_required"})

    def test_allowed_reverse_proxy_host_supports_a_public_tls_port(self):
        status, _, body = self.request(
            "/health",
            {"Host": "jarvis.example.com:8443"},
        )

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})

    def test_rejects_malformed_reverse_proxy_host_port(self):
        status, _, body = self.request(
            "/health",
            {"Host": "jarvis.example.com:"},
        )

        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body), {"error": "local_host_required"})

    def test_reports_metric_failures_without_fake_success(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.server = make_server(
            "127.0.0.1",
            0,
            self.token,
            lambda: (_ for _ in ()).throw(OSError("metrics unavailable")),
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port

        with self.assertLogs("jarvis.companion", level="ERROR"):
            status, _, body = self.request(
                "/api/v1/system/status",
                {"Authorization": f"Bearer {self.token}"},
            )

        self.assertEqual(status, 503)
        self.assertEqual(json.loads(body), {"error": "system_metrics_unavailable"})

    def test_creates_and_reuses_local_bearer_token(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "companion-token"
            first = load_or_create_token(path)
            second = load_or_create_token(path)

        self.assertGreaterEqual(len(first), 32)
        self.assertEqual(first, second)

    def test_rejects_short_environment_token(self):
        with patch.dict(os.environ, {"JARVIS_COMPANION_TOKEN": "short"}):
            with self.assertRaisesRegex(ValueError, "at least 32"):
                load_or_create_token(Path("unused-token"))

    def test_chat_endpoint_requires_authentication_and_validates_body(self):
        headers = {"Content-Type": "application/json"}
        status, _, body = self.request(
            "/api/v1/chat",
            headers=headers,
            method="POST",
            body=json.dumps({"message": "Hello"}),
        )
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(body), {"error": "unauthorized"})

        headers["Authorization"] = f"Bearer {self.token}"
        status, _, body = self.request(
            "/api/v1/chat",
            headers=headers,
            method="POST",
            body=json.dumps(
                {
                    "conversation_id": None,
                    "turn_id": "turn_0000001",
                    "message": "   ",
                }
            ),
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body), {"error": "invalid_message"})

    def test_chat_endpoint_passes_only_validated_user_input(self):
        payload = {
            "conversation_id": None,
            "turn_id": "turn_0000001",
            "message": "Hello JARVIS",
        }
        status, _, body = self.request(
            "/api/v1/chat",
            {
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
            "POST",
            json.dumps(payload),
        )

        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(body)["reply"],
            "The configured assistant replied.",
        )
        self.assertEqual(self.ai_core.calls, [(None, "turn_0000001", "Hello JARVIS")])

    def test_backend_status_does_not_expose_provider_credentials(self):
        status, _, body = self.request(
            "/api/v1/ai/status",
            {"Authorization": f"Bearer {self.token}"},
        )

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"configured": True, "model": "test-model"})
        self.assertNotIn(self.token.encode(), body)

    def test_chat_endpoint_rejects_oversized_request_body(self):
        status, _, body = self.request(
            "/api/v1/chat",
            {
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "Content-Length": "16385",
            },
            "POST",
        )

        self.assertEqual(status, 413)
        self.assertEqual(json.loads(body), {"error": "request_too_large"})

    def test_chat_endpoint_is_rate_limited(self):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        for index in range(12):
            status, _, _ = self.request(
                "/api/v1/chat",
                headers,
                "POST",
                json.dumps(
                    {
                        "conversation_id": None,
                        "turn_id": f"turn_rate_{index:03d}",
                        "message": "Hello",
                    }
                ),
            )
            self.assertEqual(status, 200)

        status, response_headers, body = self.request(
            "/api/v1/chat",
            headers,
            "POST",
            json.dumps(
                {
                    "conversation_id": None,
                    "turn_id": "turn_rate_012",
                    "message": "One too many",
                }
            ),
        )
        self.assertEqual(status, 429)
        self.assertGreater(int(response_headers["Retry-After"]), 0)
        self.assertEqual(json.loads(body)["error"], "rate_limited")

    def test_conversation_history_is_viewable_and_deletable(self):
        conversation_id = "45b3e780-d734-4d15-9c55-f8345fe4a9eb"
        self.store.save_turn(conversation_id, "turn_history_01", "Hello", "Good evening.")
        headers = {"Authorization": f"Bearer {self.token}"}

        status, _, body = self.request(
            f"/api/v1/conversations/{conversation_id}",
            headers,
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            [message["role"] for message in json.loads(body)["conversation"]["messages"]],
            ["user", "assistant"],
        )

        status, _, body = self.request(
            f"/api/v1/conversations/{conversation_id}",
            headers,
            "DELETE",
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["deleted"])
        self.assertEqual(self.store.recent_messages(conversation_id), [])

    def test_memory_mutations_require_explicit_confirmation(self):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        body = {"content": "Prefers concise summaries", "category": "preference"}
        status, _, response = self.request(
            "/api/v1/memories",
            headers,
            "POST",
            json.dumps({**body, "confirmed": False}),
        )
        self.assertEqual(status, 400)
        self.assertEqual(self.store.list_memories(), [])

        status, _, response = self.request(
            "/api/v1/memories",
            headers,
            "POST",
            json.dumps({**body, "confirmed": True}),
        )
        self.assertEqual(status, 201)
        memory = json.loads(response)["memory"]

        status, _, response = self.request("/api/v1/memories", {"Authorization": f"Bearer {self.token}"})
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(response)["memories"]), 1)

        status, _, response = self.request(
            f"/api/v1/memories/{memory['id']}",
            headers,
            "PUT",
            json.dumps({"content": "Prefers direct answers", "category": "preference", "confirmed": True}),
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(response)["memory"]["content"], "Prefers direct answers")

        status, _, response = self.request(
            f"/api/v1/memories/{memory['id']}",
            {"Authorization": f"Bearer {self.token}"},
            "DELETE",
        )
        self.assertEqual(status, 200)
        self.assertEqual(self.store.list_memories(), [])

    def test_rate_limiter_rejects_after_configured_window_limit(self):
        limiter = RateLimiter()

        for _ in range(2):
            self.assertEqual(limiter.allow("client", 2, now=120.0), (True, 0))
        allowed, retry_after = limiter.allow("client", 2, now=120.0)

        self.assertFalse(allowed)
        self.assertEqual(retry_after, 60)
        self.assertEqual(limiter.allow("client", 2, now=180.0), (True, 0))


if __name__ == "__main__":
    unittest.main()
