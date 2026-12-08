import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from companion.jarvis_companion.ai_core import (
    SYSTEM_PROMPT,
    AICore,
    AIServiceError,
    LLMConfig,
    OpenAICompatibleProvider,
    _validate_provider_url,
)
from companion.jarvis_companion.conversation_store import ConversationStore


class FakeProvider:
    def __init__(self):
        self.messages = []
        self.responses = ["Hello.", "How can I help with that?"]
        self.failure = None

    def complete(self, messages):
        self.messages.append(messages)
        if self.failure:
            raise self.failure
        return self.responses[min(len(self.messages) - 1, len(self.responses) - 1)]


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.config = LLMConfig(
            base_url="https://provider.example/v1",
            model="test-model",
            api_key="server-secret-never-returned",
            timeout_seconds=2,
        )
        self.provider = OpenAICompatibleProvider(self.config)

    @staticmethod
    def response(body):
        class FakeResponse:
            def __init__(self, value):
                self.value = value

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, limit):
                return self.value[:limit]

        return FakeResponse(json.dumps(body).encode())

    def test_sends_server_key_and_configured_model_to_compatible_provider(self):
        fake_response = self.response(
            {"choices": [{"message": {"content": "  Good evening.  "}}]}
        )
        with patch(
            "companion.jarvis_companion.ai_core.urlopen",
            return_value=fake_response,
        ) as open_url:
            result = self.provider.complete([{"role": "user", "content": "Hello"}])

        self.assertEqual(result, "Good evening.")
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "https://provider.example/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer server-secret-never-returned")
        self.assertEqual(
            json.loads(request.data),
            {
                "model": "test-model",
                "messages": [{"role": "user", "content": "Hello"}],
                "max_tokens": 700,
            },
        )
        self.assertEqual(open_url.call_args.kwargs["timeout"], 2)

    def test_missing_provider_key_returns_configuration_error(self):
        provider = OpenAICompatibleProvider(
            LLMConfig("https://provider.example/v1", "model", None)
        )

        with self.assertRaises(AIServiceError) as caught:
            provider.complete([])

        self.assertEqual(caught.exception.status, 503)
        self.assertEqual(caught.exception.code, "ai_not_configured")

    def test_invalid_provider_key_is_sanitized(self):
        error = HTTPError(
            "https://provider.example/v1/chat/completions",
            401,
            "Unauthorized",
            {},
            io.BytesIO(b"private provider response body"),
        )
        with patch(
            "companion.jarvis_companion.ai_core.urlopen",
            side_effect=error,
        ):
            with self.assertRaises(AIServiceError) as caught:
                self.provider.complete([])

        self.assertEqual(caught.exception.status, 502)
        self.assertEqual(caught.exception.code, "ai_provider_authentication_failed")
        self.assertNotIn(self.config.api_key, caught.exception.message)
        self.assertNotIn("private provider response body", caught.exception.message)

    def test_provider_timeout_has_retryable_error(self):
        with patch(
            "companion.jarvis_companion.ai_core.urlopen",
            side_effect=TimeoutError(),
        ):
            with self.assertRaises(AIServiceError) as caught:
                self.provider.complete([])

        self.assertEqual(caught.exception.status, 504)
        self.assertEqual(caught.exception.code, "ai_provider_timeout")

    def test_provider_network_error_has_retryable_error(self):
        with patch(
            "companion.jarvis_companion.ai_core.urlopen",
            side_effect=URLError("private network detail"),
        ):
            with self.assertRaises(AIServiceError) as caught:
                self.provider.complete([])

        self.assertEqual(caught.exception.status, 503)
        self.assertNotIn("private network detail", caught.exception.message)

    def test_invalid_provider_json_is_rejected(self):
        class InvalidResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, limit):
                return b'{"choices":[]}'

        with patch(
            "companion.jarvis_companion.ai_core.urlopen",
            return_value=InvalidResponse(),
        ):
            with self.assertRaises(AIServiceError) as caught:
                self.provider.complete([])

        self.assertEqual(caught.exception.code, "invalid_provider_response")

    def test_provider_requires_https_except_for_loopback_development(self):
        with self.assertRaisesRegex(ValueError, "must use HTTPS"):
            _validate_provider_url("http://provider.example/v1")
        _validate_provider_url("http://127.0.0.1:8080/v1")

    def test_provider_configuration_is_read_from_server_environment(self):
        with patch.dict(
            os.environ,
            {
                "JARVIS_LLM_BASE_URL": "https://llm.example/v1/",
                "JARVIS_LLM_MODEL": "private-model",
                "JARVIS_LLM_API_KEY": "server-only-key",
                "JARVIS_LLM_TIMEOUT_SECONDS": "9",
            },
        ):
            config = LLMConfig.from_env()

        self.assertEqual(config.base_url, "https://llm.example/v1")
        self.assertEqual(config.model, "private-model")
        self.assertEqual(config.api_key, "server-only-key")
        self.assertEqual(config.timeout_seconds, 9)

    def test_invalid_provider_timeout_is_rejected(self):
        with patch.dict(os.environ, {"JARVIS_LLM_TIMEOUT_SECONDS": "0"}):
            with self.assertRaisesRegex(ValueError, "between 1 and 120"):
                LLMConfig.from_env()


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.store = ConversationStore(Path(self.temp_directory.name) / "chat.sqlite3")
        self.provider = FakeProvider()
        self.core = AICore(self.store, self.provider)
        self.conversation_id = "45b3e780-d734-4d15-9c55-f8345fe4a9eb"

    def tearDown(self):
        self.temp_directory.cleanup()

    def test_system_personality_and_follow_up_history(self):
        first = self.core.chat(None, "turn_0000001", "Hello")
        second = self.core.chat(
            first["conversation_id"],
            "turn_0000002",
            "What did I just say?",
        )

        self.assertEqual(first["reply"], "Hello.")
        self.assertEqual(second["reply"], "How can I help with that?")
        self.assertEqual(self.provider.messages[0][0], {"role": "system", "content": SYSTEM_PROMPT})
        self.assertEqual(
            self.provider.messages[1][1:],
            [
                {"role": "user", "content": "Hello"},
                {"role": "assistant", "content": "Hello."},
                {"role": "user", "content": "What did I just say?"},
            ],
        )
        self.assertEqual(len(self.store.get_conversation(first["conversation_id"])["messages"]), 4)

    def test_turn_retries_are_idempotent(self):
        first = self.core.chat(None, "turn_retry_0001", "Hello")
        retried = self.core.chat(None, "turn_retry_0001", "Hello")

        self.assertEqual(first, retried)
        self.assertEqual(len(self.provider.messages), 1)
        self.assertEqual(len(self.store.get_conversation(first["conversation_id"])["messages"]), 2)

    def test_provider_failure_does_not_save_unanswered_user_message(self):
        self.provider.failure = AIServiceError(503, "offline", "Provider unavailable")

        with self.assertRaises(AIServiceError):
            self.core.chat(self.conversation_id, "turn_failed_0001", "Keep this for retry")

        self.assertEqual(self.store.recent_messages(self.conversation_id), [])

    def test_memory_is_separate_from_conversation_and_requires_explicit_creation(self):
        self.core.chat(None, "turn_memory_001", "My favorite color is blue")
        memory = self.store.create_memory("Prefers blue", "preference")

        self.assertEqual(self.store.list_memories(), [memory])
        self.assertEqual(
            [item["content"] for item in self.store.recent_messages(
                self.store.list_conversations()[0]["id"]
            )],
            ["My favorite color is blue", "Hello."],
        )
        self.assertEqual(self.store.update_memory(memory["id"], "Prefers teal", "preference")["content"], "Prefers teal")
        self.assertTrue(self.store.delete_memory(memory["id"]))
        self.assertEqual(self.store.list_memories(), [])

    def test_conversations_persist_when_store_is_reopened(self):
        result = self.core.chat(None, "turn_persist_01", "Remember this conversation")
        reopened = ConversationStore(self.store.path)

        self.assertEqual(len(reopened.get_conversation(result["conversation_id"])["messages"]), 2)


if __name__ == "__main__":
    unittest.main()
