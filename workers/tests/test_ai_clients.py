"""Each AI client, against a local server that speaks the provider's protocol."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from platform_config import ai
from workers.project_builder import parse_spec

LIMITS = {"max_output_tokens": 5000, "timeout_seconds": 10, "input_price": 3, "output_price": 15}


class Server:
    """Answers each request with ``respond(path, body, headers) -> (status, text)``."""

    def __init__(self):
        self.requests = []
        self.respond = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = json.loads(raw) if raw else None
                outer.requests.append((self.path, body, dict(self.headers)))
                status, text = outer.respond(self.path, body)
                self.send_response(status)
                self.end_headers()
                self.wfile.write(text.encode())

            do_GET = do_POST = _handle

            def log_message(self, *_):
                pass

        self._http = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._http.server_port}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def close(self):
        self._http.shutdown()
        self._http.server_close()


@pytest.fixture
def server():
    instance = Server()
    yield instance
    instance.close()


def sse(*events):
    return "".join(f"event: x\ndata: {json.dumps(e)}\n\n" for e in events)


def client(type_, server, **config):
    return ai.create_client(
        type_, type_, {"base_url": server.url, "model": "m", **LIMITS, **config}, {"api_key": "KEY"}
    )


OPENAI_REPLY = sse(
    {"choices": [{"delta": {"content": "Hel"}}]},
    {"choices": [{"delta": {"content": "lo"}, "finish_reason": "stop"}]},
    {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 2000}},
) + "data: [DONE]\n\n"


def test_openai_compatible(server):
    server.respond = lambda path, body: (200, OPENAI_REPLY)
    reply = client("openai_compatible", server).chat("sys", "hi")
    assert (reply.text, reply.prompt_tokens, reply.completion_tokens) == ("Hello", 1000, 2000)
    assert reply.cost == pytest.approx(0.033)
    path, body, headers = server.requests[0]
    assert path == "/chat/completions" and body["max_tokens"] == 5000 and headers["Authorization"] == "Bearer KEY"


def test_openai_compatible_adapts_to_rejected_parameters(server):
    def respond(path, body):
        for rejected, hint in (("max_tokens", "use max_completion_tokens"), ("stream_options", "stream_options unknown")):
            if rejected in body:
                return 400, json.dumps({"error": {"message": hint}})
        return 200, OPENAI_REPLY

    server.respond = respond
    assert client("openai_compatible", server).chat("sys", "hi").text == "Hello"
    assert server.requests[-1][1]["max_completion_tokens"] == 5000


def test_anthropic(server):
    server.respond = lambda path, body: (200, sse(
        {"type": "message_start", "message": {"usage": {"input_tokens": 1000, "output_tokens": 1}}},
        {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hmm"}},
        {"type": "ping"},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hello"}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2000}},
        {"type": "message_stop"},
    ))
    reply = client("anthropic", server, api_version="2026-10-21").chat("sys", "hi")
    assert (reply.text, reply.prompt_tokens, reply.completion_tokens) == ("Hello", 1000, 2000)
    path, body, headers = server.requests[0]
    headers = {k.lower(): v for k, v in headers.items()}
    assert path == "/v1/messages" and headers["x-api-key"] == "KEY" and headers["anthropic-version"] == "2026-10-21"
    assert "temperature" not in body  # removed from the API in this version


def test_ollama(server):
    server.respond = lambda path, body: (200, json.dumps(
        {"message": {"content": "Hello"}, "done_reason": "stop", "prompt_eval_count": 7, "eval_count": 3}
    ))
    assert client("ollama", server, context_tokens=9000).chat("sys", "hi", {"type": "object"}).text == "Hello"
    assert server.requests[0][1]["options"]["num_ctx"] == 9000


@pytest.mark.parametrize(("type_", "body", "message"), [
    ("openai_compatible", sse({"choices": [{"delta": {"content": "x"}, "finish_reason": "length"}]}), "cut off"),
    ("openai_compatible", sse({"choices": [{"delta": {"content": "x"}}]}), "interrupted"),
    ("openai_compatible", sse({"error": {"message": "overloaded"}}), "overloaded"),
    ("anthropic", sse({"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}), "Overloaded"),
    ("anthropic", sse({"type": "message_delta", "delta": {"stop_reason": "max_tokens"}}), "cut off"),
    ("anthropic", sse({"type": "message_delta", "delta": {"stop_reason": "refusal"}}), "declined"),
])
def test_unusable_replies_are_errors(server, type_, body, message):
    server.respond = lambda path, _: (200, body)
    with pytest.raises(ai.LLMError, match=message):
        client(type_, server, api_version="x").chat("sys", "hi")


def test_wrong_key_is_explained_without_revealing_it(server):
    server.respond = lambda path, body: (401, json.dumps({"error": {"message": "invalid key"}}))
    with pytest.raises(ai.LLMError, match="401: invalid key") as error:
        client("openai_compatible", server).chat("sys", "hi")
    assert "KEY" not in str(error.value)


def test_failover_stays_on_the_provider_that_works(server):
    server.respond = lambda path, body: (500, "down") if path == "/api/chat" else (200, OPENAI_REPLY)
    failed = []
    chain = ai.FailoverAI(
        [client("ollama", server, context_tokens=9000), client("openai_compatible", server)],
        on_failure=lambda c, e: failed.append(c.name),
    )
    assert chain.chat("s", "p").text == chain.chat("s", "p").text == "Hello"
    assert failed == ["ollama"]
    assert [r[0] for r in server.requests] == ["/api/chat", "/chat/completions", "/chat/completions"]


SPEC = {
    "title": "T", "summary": "S", "features": [], "entities": [{"name": "a", "fields": ["b"]}],
    "endpoints": [{"method": "GET", "path": "/api/a", "purpose": "x"}], "screens": [], "not_included": [],
}


def test_plan_is_read_from_a_chatty_reply():
    assert parse_spec(f"Sure!\n```json\n{json.dumps(SPEC)}\n```") == SPEC


@pytest.mark.parametrize("broken", [
    {**SPEC, "endpoints": [{"method": "FETCH", "path": "/", "purpose": ""}]},
    {k: v for k, v in SPEC.items() if k != "entities"},
    {**SPEC, "features": "many"},
])
def test_invalid_plan_is_rejected(broken):
    with pytest.raises(ValueError):
        parse_spec(json.dumps(broken))
