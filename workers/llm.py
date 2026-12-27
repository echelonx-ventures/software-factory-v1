"""Client for a local or remote Ollama server."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Optional

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
MODEL_TIMEOUT = int(os.getenv("MODEL_TIMEOUT", "900"))  # seconds per reply
NUM_CTX = int(os.getenv("MODEL_NUM_CTX", "32768"))
MAX_OUTPUT_TOKENS = int(os.getenv("MODEL_MAX_OUTPUT_TOKENS", "16000"))


class LLMError(Exception):
    """The model could not be reached or gave an unusable reply."""


@dataclass
class Reply:
    text: str
    prompt_tokens: int
    completion_tokens: int
    duration_ms: int


class OllamaClient:
    """Chats with one model: ``BUILD_MODEL``, or the first one installed."""

    def __init__(self, model: Optional[str] = None) -> None:
        self.model = model or os.getenv("BUILD_MODEL") or self._first_installed()

    def _request(self, path: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 10) -> Any:
        request = urllib.request.Request(
            OLLAMA_URL + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise LLMError(f"Ollama returned {exc.code}: {exc.read(500).decode(errors='replace')}") from exc
        except (OSError, ValueError) as exc:  # unreachable, timed out, not JSON
            raise LLMError(f"Cannot use Ollama at {OLLAMA_URL}: {exc}") from exc

    def _first_installed(self) -> str:
        models = self._request("/api/tags").get("models") or []
        if not models:
            raise LLMError("Ollama has no models installed")
        return models[0]["name"]

    def chat(self, system: str, prompt: str, schema: Optional[Dict[str, Any]] = None) -> Reply:
        payload: Dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "think": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "options": {
                "num_ctx": NUM_CTX,
                "num_predict": MAX_OUTPUT_TOKENS,
                "temperature": 0.2,
            },
        }
        if schema is not None:
            payload["format"] = schema
        started = time.monotonic()
        data = self._request("/api/chat", payload, timeout=MODEL_TIMEOUT)
        text = (data.get("message") or {}).get("content", "")
        if data.get("done_reason") == "length":
            raise LLMError("The reply was cut off at the output limit")
        if not text.strip():
            raise LLMError("The model returned an empty reply")
        return Reply(
            text=text,
            prompt_tokens=data.get("prompt_eval_count", 0),
            completion_tokens=data.get("eval_count", 0),
            duration_ms=int((time.monotonic() - started) * 1000),
        )
