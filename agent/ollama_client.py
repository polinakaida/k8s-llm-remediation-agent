"""Local Ollama JSON transport; callers validate domain response schemas."""

import hashlib
import json
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

BASE_URL = "http://127.0.0.1:11434"
MAX_RESPONSE_BYTES = 1024 * 1024
OPENER = build_opener(ProxyHandler({}))


class OllamaError(RuntimeError):
    def __init__(self, kind, message, *, request, response=None):
        super().__init__(message)
        self.kind = kind
        self.request = request
        self.response = response


def reject_constant(value):
    raise ValueError(f"Non-JSON numeric constant: {value}")


def parse_reply(response, *, model, request):
    def fail(kind, message):
        raise OllamaError(kind, message, request=request, response=response)

    if not isinstance(response, dict):
        fail("invalid_envelope", "Expected an Ollama response object.")
    if response.get("model") != model:
        fail("model_mismatch", "Response model differs from the requested model.")
    if response.get("done") is not True or response.get("done_reason") != "stop":
        fail("incomplete_generation", "Generation did not finish normally.")
    message = response.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        fail("invalid_message", "Expected an assistant message.")
    if message.get("tool_calls"):
        fail("unexpected_tool_calls", "JSON response contained tool calls.")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        fail("missing_content", "The model returned no JSON text.")
    try:
        parsed = json.loads(content, parse_constant=reject_constant)
    except ValueError:
        fail("invalid_model_json", "Model text is not valid JSON.")
    if not isinstance(parsed, dict):
        fail("invalid_model_json", "Expected a JSON object from the model.")
    return parsed


def chat_json(model, messages, schema, *, num_ctx=4096, num_predict=512,
              seed=42, temperature=0, think=False, timeout=180):
    """Return request, raw reply, parsed object and timing; perform no actions."""
    payload = {
        "model": model, "messages": messages, "format": schema,
        "stream": False, "think": think, "keep_alive": "5m",
        "options": {
            "num_ctx": num_ctx, "num_predict": num_predict,
            "seed": seed, "temperature": temperature,
        },
    }
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    request = Request(BASE_URL + "/api/chat", data=encoded,
                      headers={"Content-Type": "application/json"}, method="POST")
    started = perf_counter()
    try:
        with OPENER.open(request, timeout=timeout) as reply:
            raw = reply.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        details = {
            "http_status": error.code,
            "body": error.read(8192).decode("utf-8", errors="replace"),
        }
        raise OllamaError("http_error", f"Ollama returned HTTP {error.code}.",
                          request=payload, response=details) from error
    except (URLError, OSError) as error:
        raise OllamaError("connection_error", str(error), request=payload) from error
    wall_seconds = perf_counter() - started
    if len(raw) > MAX_RESPONSE_BYTES:
        raise OllamaError("oversized_response", "Response exceeded the byte limit.",
                          request=payload)
    try:
        response = json.loads(raw.decode("utf-8"), parse_constant=reject_constant)
    except (ValueError, UnicodeError) as error:
        raise OllamaError(
            "invalid_response_json", "Invalid Ollama response JSON.",
            request=payload,
            response={"body": raw[:8192].decode("utf-8", errors="replace")},
        ) from error
    parsed = parse_reply(response, model=model, request=payload)
    return {
        "request": payload, "response": response, "parsed": parsed,
        "wall_seconds": wall_seconds,
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
