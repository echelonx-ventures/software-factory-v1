"""The builder's checks must accept a working app and reject broken ones."""

import json

import pytest

from platform_config.ai import Reply
from workers import project_builder as pb

SPEC = {
    "title": "Tasks", "summary": "Track tasks.", "features": ["Add tasks"],
    "entities": [{"name": "task", "fields": ["title"]}],
    "endpoints": [
        {"method": "GET", "path": "/api/tasks", "purpose": "list"},
        {"method": "DELETE", "path": "/api/tasks/{task_id}", "purpose": "delete"},
    ],
    "screens": ["List"], "not_included": [],
}
MAIN = '''
import sqlite3
from fastapi import FastAPI
from fastapi.responses import FileResponse
app = FastAPI()

@app.get("/")
def index():
    return FileResponse("static/index.html")

@app.get("/api/tasks")
def tasks():
    return []

@app.delete("/api/tasks/{id}")
def delete(id: int):
    return {}
'''
PAGE = """<!doctype html><html><body><script>
fetch('/api/tasks'); fetch(`/api/tasks/${id}`, {method: 'DELETE'});
fetch('/api/tasks/' + id); fetch(`/api/tasks?done=${x}`); fetch(`/api/tasks${query}`);
</script></body></html>"""


@pytest.fixture
def files():
    return {
        "spec.json": json.dumps(SPEC),
        "schema.sql": "CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, title TEXT);",
        "main.py": MAIN,
        "static/index.html": PAGE,
    }


def failures(files):
    return [error for check in pb.run_checks(files) for error in check.errors]


def test_working_app_passes(files):
    assert failures(files) == []


@pytest.mark.parametrize(("call", "ok"), [
    ("fetch(`${API}/tasks`)", True), ("fetch(API + '/tasks')", True), ("fetch(`${API}/nope`)", False),
])
def test_api_calls_through_a_base_constant(files, call, ok):
    files["static/index.html"] = (
        f"<!doctype html><html><body><script>const API = '/api'; {call}</script></body></html>"
    )
    assert (failures(files) == []) is ok


@pytest.mark.parametrize(
    ("path", "old", "new", "expected"),
    [
        ("schema.sql", "CREATE TABLE", "CREATE TABEL", "rejected the schema"),
        ("schema.sql", "CREATE TABLE", "ATTACH 'x.db' AS x; CREATE TABLE", "rejected the schema"),
        ("main.py", "def tasks():", "def tasks(:", "cannot compile"),
        ("main.py", "import sqlite3", "import requests", "'requests'"),
        ("main.py", '@app.delete("/api/tasks/{id}")', "", "DELETE /api/tasks/{task_id} is missing"),
        ("static/index.html", "'/api/tasks'", "'/api/todos'", "calls /api/todos"),
        ("static/index.html", "</body></html>", "", "not a complete HTML"),
        ("static/index.html", "<body>", "<body><script src='https://cdn.x/a.js'></script>", "external resource"),
    ],
)
def test_broken_app_is_reported(files, path, old, new, expected):
    assert old in files[path]
    files[path] = files[path].replace(old, new)
    assert any(expected in error for error in failures(files)), failures(files)


@pytest.mark.parametrize(
    "reply", ["```python\nx = 1\n```", "Here you go:\n```\nx = 1\n```\nEnjoy!", "x = 1"]
)
def test_extract_code(reply):
    assert pb.extract_code(reply) == "x = 1\n"


def test_release_is_packaged(files):
    released = pb.release_files(files)
    assert {"main.py", "Dockerfile", "requirements.txt", "README.md"} <= released.keys()
    assert "Track tasks." in released["README.md"]


def test_a_repair_that_changes_nothing_is_followed_by_a_rewrite(files, monkeypatch):
    broken = MAIN.replace("import sqlite3", "import requests")
    replies = iter([broken, MAIN])
    prompts = []

    class LLM:
        model = "m"

        def chat(self, system, prompt, schema=None):
            prompts.append(prompt)
            return Reply(next(replies), 1, 1)

    class Store:
        project_id = "p"

        def __getattr__(self, _):
            return lambda *args, **kwargs: None

    monkeypatch.setattr(pb, "SANDBOX_URL", "")
    build = pb.ProjectBuild({}, LLM(), Store(), {"max_repair_rounds": 3, "build_instructions": None})
    build.files = {**files, "main.py": broken}
    build._verify("Tasks", "Track tasks")

    assert build.files["main.py"] == MAIN.strip() + "\n"
    first, second = prompts
    assert "import requests" in first  # shown the broken file and asked to fix it
    assert "import requests" not in second and "'requests'" in second  # only told what was wrong
