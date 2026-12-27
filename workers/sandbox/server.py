"""
Runs one generated app and reports what breaks. Used only inside the sandbox
container, which has no secrets and no route to other services or the internet.

    POST /run {"files": {"main.py": "...", ...}}
      -> {"errors": [{"file": "main.py", "message": "..."}]}

The process exits after a single run. Docker restarts the container with a new
process namespace and an empty /tmp, so nothing one customer's code leaves
behind can affect the next build.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List

PORT = 8080
APP_PORT = 8000
START_TIMEOUT = 20
REQUEST_TIMEOUT = 5
RUN_TIMEOUT = 60
MAX_BODY = 5_000_000
MAX_ERRORS = 8

Error = Dict[str, str]


def write_files(root: Path, files: Dict[str, str]) -> None:
    for name, content in files.items():
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"Invalid path: {name}")
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)


def check_javascript(html: str) -> List[Error]:
    errors = []
    for attributes, script in re.findall(r"<script([^>]*)>(.*?)</script>", html, re.S | re.I):
        if "json" in attributes.lower() or not script.strip():
            continue
        suffix = ".mjs" if "module" in attributes.lower() else ".js"
        with tempfile.NamedTemporaryFile("w", suffix=suffix) as file:
            file.write(script)
            file.flush()
            result = subprocess.run(
                ["node", "--check", file.name], capture_output=True, text=True, timeout=10
            )
            if result.returncode:
                detail = result.stderr.replace(file.name, "script").strip()[:600]
                errors.append({
                    "file": "static/index.html",
                    "message": f"The page's JavaScript has a syntax error: {detail}",
                })
    return errors


def sample(schema: Dict[str, Any], components: Dict[str, Any], name: str = "", depth: int = 0) -> Any:
    """A plausible valid value for a JSON schema produced by FastAPI."""
    if depth > 6:
        return None
    if "$ref" in schema:
        return sample(components[schema["$ref"].rsplit("/", 1)[-1]], components, name, depth + 1)
    for key in ("default", "const"):
        if schema.get(key) is not None:
            return schema[key]
    if schema.get("enum"):
        return schema["enum"][0]
    for key in ("anyOf", "oneOf", "allOf"):
        options = [s for s in schema.get(key, []) if s.get("type") != "null"]
        if options:
            return sample(options[0], components, name, depth + 1)
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        required = schema.get("required", [])
        return {
            k: sample(v, components, k, depth + 1)
            for k, v in schema.get("properties", {}).items() if k in required
        }
    if kind == "array":
        return [sample(schema.get("items", {}), components, name, depth + 1)] * schema.get("minItems", 0)
    if kind in ("integer", "number"):
        return max(1, schema.get("minimum", 1), schema.get("exclusiveMinimum", 0) + 1)
    if kind == "boolean":
        return True
    formats = {"date": "2030-01-15", "date-time": "2030-01-15T10:00:00", "time": "10:00",
               "email": "test@example.com", "uuid": "00000000-0000-4000-8000-000000000001"}
    if schema.get("format") in formats:
        return formats[schema["format"]]
    if "date" in name:
        return "2030-01-15"
    if "time" in name:
        return "10:00"
    if "email" in name:
        return "test@example.com"
    return "Test value".ljust(schema.get("minLength", 0), "x")[: schema.get("maxLength", 200)]


def call(method: str, path: str, body: Any = None) -> tuple[int, str, str]:
    """Return (status, content type, body); status 0 means no response."""
    request = urllib.request.Request(
        f"http://127.0.0.1:{APP_PORT}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read(MAX_BODY).decode(errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, "", exc.read(2000).decode(errors="replace")
    except OSError as exc:
        return 0, "", str(exc)


def last_exception(log: Path, since: int) -> tuple[str, int]:
    """The last traceback written to the app's log after offset ``since``."""
    data = log.read_bytes()
    text = data[since:].decode(errors="replace")
    start = text.rfind("Traceback (most recent call last)")
    if start == -1:
        lines = [line for line in text.splitlines() if not line.startswith("INFO:")]
        return "\n".join(lines).strip()[-600:], len(data)
    lines = [line for line in text[start:].splitlines() if line and not line.startswith("INFO:")]
    # Frames in the app's own file, plus the exception itself
    own = [line.strip() for line in lines if "main.py" in line]
    return "; ".join([*own[-3:], lines[-1].strip()])[:800], len(data)


def exercise(log: Path) -> List[Error]:
    errors: List[Error] = []
    offset = log.stat().st_size

    def fail(message: str) -> None:
        nonlocal offset
        time.sleep(0.3)  # the traceback is logged just after the response
        detail, offset = last_exception(log, offset)
        errors.append({"file": "main.py", "message": f"{message} {detail}".strip()})

    status, content_type, body = call("GET", "/")
    if status != 200 or "text/html" not in content_type or "<html" not in body.lower():
        fail(f"GET / should return the page static/index.html but returned status {status}.")

    status, _, body = call("GET", "/openapi.json")
    if status != 200:
        fail(f"GET /openapi.json returned status {status}.")
        return errors
    spec = json.loads(body)
    components = spec.get("components", {}).get("schemas", {})

    # Creating records first gives later requests something to work with
    order = {"post": 0, "get": 1, "put": 2, "patch": 3, "delete": 4}
    operations = sorted(
        ((method, path, op) for path, ops in spec["paths"].items() for method, op in ops.items()
         if method in order),
        key=lambda item: (order[item[0]], item[1].count("{"), item[1]),
    )
    successes = 0
    for method, path, operation in operations:
        if path == "/":
            continue
        url = re.sub(r"\{[^}]+\}", "1", path)
        query = [
            f"{p['name']}={urllib.request.quote(str(sample(p['schema'], components, p['name'])))}"
            for p in operation.get("parameters", []) if p["in"] == "query" and p.get("required")
        ]
        content = operation.get("requestBody", {}).get("content", {}).get("application/json")
        payload = sample(content["schema"], components) if content else None
        status, _, reply = call(method.upper(), url + ("?" + "&".join(query) if query else ""), payload)
        successes += 200 <= status < 300
        if status == 0:
            fail(f"{method.upper()} {path} did not respond within {REQUEST_TIMEOUT} seconds.")
        elif status >= 500:
            sent = f" with body {json.dumps(payload)}" if payload is not None else ""
            # An app that catches its own exceptions logs nothing; the reply is the only clue
            fail(f"{method.upper()} {path}{sent} returned status {status} and replied {reply[:300]!r}.")
        if len(errors) >= MAX_ERRORS:
            break
    if not errors and not successes:
        fail("Every API endpoint rejected a normal request.")
    return errors


def run(files: Dict[str, str]) -> List[Error]:
    errors = check_javascript(files["static/index.html"])
    root = Path(tempfile.mkdtemp())
    write_files(root, files)
    log = root.parent / f"{root.name}.log"
    with log.open("wb") as output:
        app = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(APP_PORT)],
            cwd=root,
            env={"PATH": os.environ["PATH"], "HOME": str(root), "DATABASE_PATH": str(root / "app.db")},
            stdout=output, stderr=subprocess.STDOUT,
        )
    try:
        deadline = time.monotonic() + START_TIMEOUT
        while call("GET", "/openapi.json")[0] == 0:
            if app.poll() is not None or time.monotonic() > deadline:
                detail, _ = last_exception(log, 0)
                return [*errors, {"file": "main.py", "message": f"The app does not start. {detail}"}]
            time.sleep(0.2)
        return [*errors, *exercise(log)]
    finally:
        app.kill()


class Handler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: Dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def do_GET(self) -> None:
        self._reply(200, {"status": "ready"})

    def do_POST(self) -> None:
        # Whatever happens, this process never serves a second run
        watchdog(RUN_TIMEOUT + 10)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length > MAX_BODY:
                self._reply(413, {"error": "Too large"})
                return
            self._reply(200, {"errors": run(json.loads(self.rfile.read(length))["files"])})
        finally:
            os._exit(0)

    def log_message(self, *_: Any) -> None:
        pass


def watchdog(seconds: int) -> None:
    import threading

    timer = threading.Timer(seconds, os._exit, args=(1,))
    timer.daemon = True
    timer.start()


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
