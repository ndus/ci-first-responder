import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from ci_first_responder.llm_client import LLMClient, LLMConfig, LLMError


class LLMConfigTests(unittest.TestCase):
    def test_env_priority(self):
        env = {
            "CI_RESPONDER_LLM_BASE_URL": "http://localhost:11434/v1/",
            "OPENAI_BASE_URL": "https://api.openai.com/v1",
            "CI_RESPONDER_LLM_MODEL": "local-model",
            "OPENAI_API_KEY": "sk-test",
        }
        cfg = LLMConfig.from_env(env)
        self.assertEqual(cfg.base_url, "http://localhost:11434/v1")
        self.assertEqual(cfg.model, "local-model")
        self.assertEqual(cfg.api_key, "sk-test")

    def test_defaults(self):
        cfg = LLMConfig.from_env({})
        self.assertEqual(cfg.base_url, "https://api.openai.com/v1")
        self.assertEqual(cfg.model, "gpt-4o-mini")
        self.assertIsNone(cfg.api_key)


class LLMClientTests(unittest.TestCase):
    def test_chat_round_trip_and_headers(self):
        seen = {}

        def transport(method, url, headers, body):
            seen.update(method=method, url=url, headers=headers, body=body)
            payload = {"choices": [{"message": {"content": '{"root_cause": "x"}'}}]}
            return 200, {}, json.dumps(payload).encode()

        client = LLMClient(
            LLMConfig(base_url="http://llm.local/v1", api_key="k", model="m"),
            transport=transport,
        )
        reply = client.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(reply, '{"root_cause": "x"}')
        self.assertEqual(seen["url"], "http://llm.local/v1/chat/completions")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer k")
        sent = json.loads(seen["body"].decode())
        self.assertEqual(sent["model"], "m")
        self.assertEqual(sent["messages"][0]["content"], "hi")

    def test_no_key_means_no_auth_header(self):
        def transport(method, url, headers, body):
            self.assertNotIn("Authorization", headers)
            return 200, {}, b'{"choices": [{"message": {"content": "ok"}}]}'

        client = LLMClient(LLMConfig(api_key=None), transport=transport)
        self.assertEqual(client.chat([]), "ok")

    def test_http_error_raises(self):
        def transport(method, url, headers, body):
            return 500, {}, b"boom"

        client = LLMClient(LLMConfig(), transport=transport)
        with self.assertRaises(LLMError):
            client.chat([])


if __name__ == "__main__":
    unittest.main()
