"""Offline transport unit tests. These are not model-provider verification runs."""

import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from newsagent.model_api import ask


class ModelApiTests(unittest.TestCase):
    def setUp(self):
        self.messages = [{"role": "user", "content": "仅输出 JSON 对象"}]
        self.enterContext(patch.dict(os.environ, {
            "DEEPSEEK_API_KEY": "fake-one", "OPENAI_API_KEY": "fake-two",
        }, clear=True))
        self.opener = self.enterContext(patch("newsagent.model_api.build_opener"))
        self.open = self.opener.return_value.open
        self.response = self.open.return_value.__enter__.return_value
        self.response.status = 200

    def simulate(self, content, reason="stop"):
        self.response.read.return_value = json.dumps({
            "model": "model-actual-version", "usage": {"total_tokens": 123},
            "choices": [{"finish_reason": reason, "message": {
                "role": "assistant", "content": content,
            }}],
        }).encode()

    def test_providers(self):
        for provider, url, token in (
            ("openai", "https://api.openai.com/v1/chat/completions", "fake-two"),
            ("deepseek", "https://api.deepseek.com/chat/completions", "fake-one"),
        ):
            with self.subTest(provider=provider):
                self.simulate('{"candidate":"J3"}')
                actual = ask(self.messages, provider=provider, model="alias")
                self.assertEqual(actual, {
                    "reply": {"candidate": "J3"}, "model": "model-actual-version",
                    "usage": {"total_tokens": 123},
                })
                request = self.open.call_args.args[0]
                self.assertEqual(request.full_url, url)
                self.assertEqual(request.get_header("Authorization"), "Bearer " + token)
                self.assertEqual(json.loads(request.data), {
                    "model": "alias", "messages": self.messages, "stream": False,
                    "response_format": {"type": "json_object"},
                    **({"thinking": {"type": "disabled"}, "max_tokens": 1000}
                       if provider == "deepseek" else {"max_completion_tokens": 1800}),
                })
                handler = self.opener.call_args.args[0]
                self.assertIsNone(handler.redirect_request(
                    request, None, 302, "", {}, "https://example.test"))

    def test_config_rejected_before_network(self):
        del os.environ["DEEPSEEK_API_KEY"]
        with self.assertRaisesRegex(RuntimeError, "DEEPSEEK_API_KEY"):
            ask(self.messages, provider="deepseek", model="alias")
        with self.assertRaises(RuntimeError):
            ask(self.messages, provider="invalid", model="alias")
        with self.assertRaises(RuntimeError):
            ask([dict(self.messages[0], extra="never send")], provider="openai", model="x")
        self.opener.assert_not_called()

    def test_rejects_invalid_or_truncated_json(self):
        for item in ("", " ", "null", "[]", "text {}", "{} trailing",
                     '{"a":NaN}', '{"a":1e999}', '{"a":{"b":1,"b":2}}'):
            with self.subTest(item=item), self.assertRaises(RuntimeError):
                self.simulate(item)
                ask(self.messages, provider="openai", model="alias")
        self.simulate("{}", "length")
        with self.assertRaises(RuntimeError):
            ask(self.messages, provider="openai", model="alias")
        self.response.read.return_value = b"not JSON"
        with self.assertRaises(RuntimeError):
            ask(self.messages, provider="openai", model="alias")

    def test_no_error_body_or_secret_in_http_exception(self):
        self.open.side_effect = HTTPError("https://example.test", 401, "fake-two", {}, None)
        with self.assertRaisesRegex(RuntimeError, "HTTP 401") as caught:
            ask(self.messages, provider="openai", model="alias")
        self.assertNotIn("fake-two", str(caught.exception))
        self.open.assert_called_once()


if __name__ == "__main__":
    unittest.main()
