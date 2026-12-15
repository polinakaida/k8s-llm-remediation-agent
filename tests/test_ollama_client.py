import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from agent.ollama_client import OPENER, OllamaError, chat_json, parse_reply

MODEL = "qwen3:8b-q4_K_M"


class OllamaClientTests(unittest.TestCase):
    def setUp(self):
        self.response = {
            "model": MODEL, "done": True, "done_reason": "stop",
            "message": {
                "role": "assistant",
                "content": '{"service":"catalogue","replicas":2}',
            },
        }

    def parse(self):
        return parse_reply(self.response, model=MODEL, request={"model": MODEL})

    def test_request_uses_local_endpoint_fixed_options_and_structured_format(self):
        body = io.BytesIO(json.dumps(self.response).encode())
        with patch.object(OPENER, "open", return_value=body) as opened:
            result = chat_json(
                MODEL, [{"role": "user", "content": "example"}], {"type": "object"}
            )
        request = opened.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
        self.assertFalse(payload["stream"])
        self.assertFalse(payload["think"])
        self.assertEqual(payload["options"], {
            "num_ctx": 4096, "num_predict": 512, "seed": 42, "temperature": 0,
        })
        self.assertEqual(payload["format"], {"type": "object"})
        self.assertEqual(result["parsed"], {"service": "catalogue", "replicas": 2})
        self.assertEqual(result["response"], self.response)

    def test_length_limited_generation_is_rejected_even_if_json_parses(self):
        self.response["done_reason"] = "length"
        with self.assertRaises(OllamaError) as caught:
            self.parse()
        self.assertEqual(caught.exception.kind, "incomplete_generation")
        self.assertIs(caught.exception.response, self.response)

    def test_unfinished_generation_is_rejected(self):
        self.response["done"] = False
        with self.assertRaises(OllamaError):
            self.parse()

    def test_wrong_model_is_rejected(self):
        self.response["model"] = "another-model"
        with self.assertRaises(OllamaError) as caught:
            self.parse()
        self.assertEqual(caught.exception.kind, "model_mismatch")

    def test_invalid_json_and_non_object_outputs_are_rejected(self):
        for content in ['{"unfinished":', '[]', 'null', '{"value":NaN}']:
            with self.subTest(content=content):
                self.response["message"]["content"] = content
                with self.assertRaises(OllamaError):
                    self.parse()

    def test_unrequested_tool_calls_are_rejected(self):
        self.response["message"]["tool_calls"] = [
            {"function": {"name": "delete_cluster"}}
        ]
        with self.assertRaises(OllamaError) as caught:
            self.parse()
        self.assertEqual(caught.exception.kind, "unexpected_tool_calls")

    def test_http_error_preserves_error_body_and_request(self):
        error = HTTPError(
            "http://127.0.0.1:11434/api/chat", 404, "Not Found",
            {}, io.BytesIO(b'{"error":"model missing"}'),
        )
        with patch.object(OPENER, "open", side_effect=error) as opened:
            with self.assertRaises(OllamaError) as caught:
                chat_json(MODEL, [], {"type": "object"})
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(caught.exception.response["http_status"], 404)
        self.assertIn("model missing", caught.exception.response["body"])
        self.assertEqual(caught.exception.request["model"], MODEL)

    def test_connection_and_timeout_errors_do_not_retry(self):
        for error in [URLError("refused"), TimeoutError("timed out")]:
            with self.subTest(error=type(error).__name__):
                with patch.object(OPENER, "open", side_effect=error) as opened:
                    with self.assertRaises(OllamaError) as caught:
                        chat_json(MODEL, [], {"type": "object"})
                self.assertEqual(opened.call_count, 1)
                self.assertEqual(caught.exception.kind, "connection_error")

    def test_invalid_server_json_is_preserved(self):
        with patch.object(OPENER, "open", return_value=io.BytesIO(b"not json")):
            with self.assertRaises(OllamaError) as caught:
                chat_json(MODEL, [], {"type": "object"})
        self.assertEqual(caught.exception.kind, "invalid_response_json")
        self.assertEqual(caught.exception.response["body"], "not json")

    def test_oversized_server_response_is_rejected(self):
        body = io.BytesIO(b"x" * (1024 * 1024 + 1))
        with patch.object(OPENER, "open", return_value=body):
            with self.assertRaises(OllamaError) as caught:
                chat_json(MODEL, [], {"type": "object"})
        self.assertEqual(caught.exception.kind, "oversized_response")


if __name__ == "__main__":
    unittest.main()
