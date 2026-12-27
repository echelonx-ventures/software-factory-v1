"""Clients for the supported AI APIs, created from a provider's saved configuration."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional


class LLMError(Exception):
    """The model could not be reached or gave an unusable reply."""


@dataclass
class Reply:
    text: str
    prompt_tokens: int
    completion_tokens: int
    duration_ms: int = 0
    cost: float = 0.0


class _HTTPFailure(LLMError):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


class AIClient:
    """One provider and model. Subclasses speak a particular API."""

    def __init__(self, name: str, config: Dict[str, Any], secrets: Dict[str, str]) -> None:
        self.name = name
        self.config = config
        self.secrets = secrets
        self.model: str = config.get("model") or ""

    def chat(self, system: str, prompt: str, schema: Optional[Dict[str, Any]] = None) -> Reply:
        """Get a complete reply. ``schema`` hints at the JSON wanted; callers must still validate."""
        started = time.monotonic()
        reply = self._chat(system, prompt, schema)
        if not reply.text.strip():
            raise LLMError("The model returned an empty reply")
        reply.duration_ms = int((time.monotonic() - started) * 1000)
        reply.cost = (
            reply.prompt_tokens * self.config["input_price"]
            + reply.completion_tokens * self.config["output_price"]
        ) / 1_000_000
        return reply

    def models(self) -> List[str]:
        """Names of the models this account can use."""
        raise NotImplementedError

    def _chat(self, system: str, prompt: str, schema: Optional[Dict[str, Any]]) -> Reply:
        raise NotImplementedError

    def _headers(self) -> Dict[str, str]:
        return {}

    def _open(self, path: str, payload: Optional[Dict[str, Any]] = None, timeout: Optional[int] = None):
        request = urllib.request.Request(
            self.config["base_url"] + path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "software-factory", **self._headers()},
        )
        try:
            return urllib.request.urlopen(request, timeout=timeout or self.config["timeout_seconds"])
        except urllib.error.HTTPError as exc:
            raise _HTTPFailure(exc.code, _error_detail(exc.read(4000))) from exc
        except (OSError, ValueError) as exc:
            raise LLMError(f"Cannot connect to {self.config['base_url']}: {exc}") from exc

    def _json(self, path: str, payload: Optional[Dict[str, Any]] = None, timeout: Optional[int] = None) -> Any:
        try:
            with self._open(path, payload, timeout) as response:
                return json.load(response)
        except (OSError, ValueError) as exc:
            raise LLMError(f"Unreadable reply from {self.config['base_url']}: {exc}") from exc

    def _events(self, path: str, payload: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
        """
        Server-sent events of a streamed reply. Streaming keeps the connection
        busy, so long replies aren't dropped by idle timeouts along the way.
        """
        deadline = time.monotonic() + self.config["timeout_seconds"]
        try:
            with self._open(path, payload) as response:
                for line in response:
                    if time.monotonic() > deadline:
                        raise LLMError(f"No complete reply within {self.config['timeout_seconds']} seconds")
                    data = line.strip()
                    if data.startswith(b"data:") and data[5:].strip() != b"[DONE]":
                        event = json.loads(data[5:])
                        if isinstance(event, dict):
                            if event.get("error"):
                                raise LLMError(f"The provider reported: {_message(event['error'])}")
                            yield event
        except (OSError, ValueError) as exc:
            raise LLMError(f"The reply was interrupted: {exc}") from exc


def _message(error: Any) -> str:
    return str(error.get("message") or error) if isinstance(error, dict) else str(error)


def _error_detail(body: bytes) -> str:
    try:
        data = json.loads(body)
        if isinstance(data, list) and data:
            data = data[0]
        return _message(data.get("error") or data)[:500]
    except (ValueError, AttributeError):
        return body.decode(errors="replace").strip()[:200] or "no details"


def _cut_off() -> LLMError:
    return LLMError("The reply was cut off. Raise the provider's longest reply setting")


class OllamaAI(AIClient):
    def models(self) -> List[str]:
        return sorted(m["name"] for m in self._json("/api/tags", timeout=15).get("models") or [])

    def _chat(self, system: str, prompt: str, schema: Optional[Dict[str, Any]]) -> Reply:
        payload: Dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "think": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "options": {
                "num_ctx": self.config["context_tokens"],
                "num_predict": self.config["max_output_tokens"],
                "temperature": 0.2,
            },
        }
        if schema is not None:
            payload["format"] = schema
        data = self._json("/api/chat", payload)
        if data.get("done_reason") == "length":
            raise _cut_off()
        return Reply(
            (data.get("message") or {}).get("content", ""),
            data.get("prompt_eval_count", 0), data.get("eval_count", 0),
        )


class OpenAICompatibleAI(AIClient):
    def _headers(self) -> Dict[str, str]:
        key = self.secrets.get("api_key")
        return {"Authorization": f"Bearer {key}"} if key else {}

    def models(self) -> List[str]:
        data = self._json("/models", timeout=15)
        entries = data.get("data") if isinstance(data, dict) else data
        return sorted(str(m["id"]).removeprefix("models/") for m in entries or [])

    def _chat(self, system: str, prompt: str, schema: Optional[Dict[str, Any]]) -> Reply:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "max_tokens": self.config["max_output_tokens"],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        while True:
            try:
                return self._read(payload, system + prompt)
            except _HTTPFailure as exc:
                # Services differ in the details; adapt to what this one rejects
                if exc.status in (400, 422) and "max_tokens" in payload and "max_completion_tokens" in exc.detail:
                    payload["max_completion_tokens"] = payload.pop("max_tokens")
                elif exc.status in (400, 422) and "stream_options" in payload and "stream_options" in exc.detail:
                    del payload["stream_options"]
                else:
                    raise

    def _read(self, payload: Dict[str, Any], sent: str) -> Reply:
        parts: List[str] = []
        finish = None
        usage: Dict[str, Any] = {}
        for event in self._events("/chat/completions", payload):
            usage = event.get("usage") or usage
            for choice in event.get("choices") or []:
                parts.append((choice.get("delta") or {}).get("content") or "")
                finish = choice.get("finish_reason") or finish
        if finish == "length":
            raise _cut_off()
        if finish == "content_filter":
            raise LLMError("The provider's content filter blocked the reply")
        if finish is None:
            raise LLMError("The reply was interrupted")
        text = "".join(parts)
        # Roughly four characters per token, for services that don't report usage
        return Reply(
            text, usage.get("prompt_tokens") or len(sent) // 4, usage.get("completion_tokens") or len(text) // 4
        )


class AnthropicAI(AIClient):
    def _headers(self) -> Dict[str, str]:
        return {"x-api-key": self.secrets.get("api_key", ""), "anthropic-version": self.config["api_version"]}

    def models(self) -> List[str]:
        return [m["id"] for m in self._json("/v1/models?limit=100", timeout=15).get("data") or []]

    def _chat(self, system: str, prompt: str, schema: Optional[Dict[str, Any]]) -> Reply:
        payload = {
            "model": self.model,
            "max_tokens": self.config["max_output_tokens"],
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "stream": True,
        }
        parts: List[str] = []
        usage: Dict[str, int] = {}
        stop = None
        for event in self._events("/v1/messages", payload):
            kind = event.get("type")
            if kind == "message_start":
                usage.update((event.get("message") or {}).get("usage") or {})
            elif kind == "content_block_delta" and event["delta"].get("type") == "text_delta":
                parts.append(event["delta"]["text"])
            elif kind == "message_delta":
                usage.update(event.get("usage") or {})
                stop = event["delta"].get("stop_reason") or stop
        if stop == "max_tokens":
            raise _cut_off()
        if stop == "refusal":
            raise LLMError("The model declined this request")
        if stop is None:
            raise LLMError("The reply was interrupted")
        prompt_tokens = sum(
            usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        )
        return Reply("".join(parts), prompt_tokens, usage.get("output_tokens") or 0)


CLIENTS = {"ollama": OllamaAI, "openai_compatible": OpenAICompatibleAI, "anthropic": AnthropicAI}


def create_client(type_: str, name: str, config: Dict[str, Any], secrets: Dict[str, str]) -> AIClient:
    return CLIENTS[type_](name, config, secrets)


class FailoverAI:
    """Uses the first provider that works, staying on it for the rest of the build."""

    def __init__(self, clients: List[AIClient], on_failure=None) -> None:
        self._clients = list(clients)
        self._on_failure = on_failure or (lambda client, error: None)

    @property
    def model(self) -> str:
        return self._clients[0].model

    def chat(self, system: str, prompt: str, schema: Optional[Dict[str, Any]] = None) -> Reply:
        while True:
            try:
                return self._clients[0].chat(system, prompt, schema)
            except LLMError as exc:
                self._on_failure(self._clients[0], exc)
                if len(self._clients) == 1:
                    raise
                self._clients.pop(0)
