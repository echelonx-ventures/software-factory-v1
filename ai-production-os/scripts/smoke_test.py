#!/usr/bin/env python3
"""
End-to-end check of the main customer path, through the website:
sign up -> create a project -> build -> download -> another user is kept out.

    python3 scripts/smoke_test.py [http://localhost:3000]

Creates two throwaway accounts and runs one real AI build (several minutes).
"""

import http.cookiejar
import io
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
import zipfile

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3000").rstrip("/")
BUILD_TIMEOUT = 45 * 60


class Visitor:
    """A browser session: cookies only, no direct access to the API."""

    def __init__(self) -> None:
        # The site marks its cookies Secure; browsers still send those to localhost
        policy = http.cookiejar.DefaultCookiePolicy(secure_protocols=("http", "https"))
        jar = http.cookiejar.CookieJar(policy)
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(self, method: str, path: str, body=None) -> tuple[int, bytes]:
        request = urllib.request.Request(
            BASE + path, method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with self.opener.open(request, timeout=30) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def api(self, method: str, path: str, body=None):
        status, data = self.call(method, f"/api/backend{path}", body)
        assert status < 300, f"{method} {path} returned {status}: {data[:300]!r}"
        return json.loads(data)["data"]

    def sign_up(self) -> None:
        account = {
            "action": "signup", "full_name": "Smoke Test",
            "email": f"smoke-{secrets.token_hex(6)}@example.com",
            "password": f"Aa!{secrets.token_urlsafe(16)}x7",
        }
        status, data = self.call("POST", "/api/auth", account)
        assert status == 200, f"Sign-up returned {status}: {data[:300]!r}"


def main() -> None:
    owner, outsider = Visitor(), Visitor()
    owner.sign_up()
    outsider.sign_up()
    print("ok  sign up")

    project = owner.api("POST", "/projects", {
        "name": "Smoke Test Notes",
        "prompt": "A notes app: add, edit, delete and search notes with a title and text.",
    })["id"]
    owner.api("POST", f"/projects/{project}/build")
    print("ok  build started")

    deadline = time.monotonic() + BUILD_TIMEOUT
    shown = None
    while (build := owner.api("GET", f"/projects/{project}/status"))["status"] in ("queued", "building"):
        assert time.monotonic() < deadline, "The build did not finish in time"
        if build["current_module"] != shown:
            shown = build["current_module"]
            print(f"    {shown or 'waiting'}...")
        time.sleep(5)
    assert build["status"] == "done", f"The build failed: {build['error']} {build['qa']}"
    print(f"ok  build finished: {build['qa']['summary']}")

    status, data = owner.call("GET", f"/api/backend/projects/{project}/download")
    assert status == 200, f"Download returned {status}"
    names = {name.split("/", 1)[1] for name in zipfile.ZipFile(io.BytesIO(data)).namelist()}
    missing = {"main.py", "schema.sql", "static/index.html", "Dockerfile", "README.md"} - names
    assert not missing, f"The download lacks {missing}"
    print(f"ok  download: {len(names)} files, {len(data)} bytes")

    for path in ("", "/status", "/artifacts", "/download"):
        status, _ = outsider.call("GET", f"/api/backend/projects/{project}{path}")
        assert status == 403, f"Another user got {status} from {path or 'the project'}"
    print("ok  other users have no access")

    owner.api("DELETE", f"/projects/{project}")
    print("ok  delete")


if __name__ == "__main__":
    main()
