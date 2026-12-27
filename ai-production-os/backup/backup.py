"""
Makes, checks, copies and restores backups.

    python3 backup.py                 run forever: daily backups, and those requested in the admin panel
    python3 backup.py now             make one backup
    python3 backup.py restore FILE    replace the database and build files with a backup

A backup holds the whole database and the files customers can download. It does
not hold .env, whose PII_ENCRYPTION_KEY is needed to open it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, List

import psycopg2

from archive import ArchiveError, DecryptedReader, EncryptedWriter
from platform_config import mail
from platform_config.catalog import SETTING_DEFAULTS
from platform_config.crypto import decrypt_pii
from platform_config.storage import S3Storage, StorageError

BACKUPS = Path("/backups")
DATA = Path("/data")  # shared with the API and worker; build files are in outputs/
NAME = re.compile(r"backup-(\d{8}T\d{6}Z)\.sfb")
DUMP = "database.dump"


def log(message: str) -> None:
    print(datetime.now(timezone.utc).isoformat(timespec="seconds"), message, flush=True)


@contextmanager
def database(name: str = "") -> Iterator[Any]:
    conn = psycopg2.connect(connect_timeout=10, dbname=name or os.environ["PGDATABASE"])
    try:
        with conn, conn.cursor() as cur:
            yield cur
    finally:
        conn.close()


def run(*command: str) -> None:
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"{command[0]} failed: {result.stderr.strip()[-1000:]}")


def settings() -> dict:
    with database() as cur:
        cur.execute("SELECT key, value FROM platform_settings")
        return {**SETTING_DEFAULTS, **{k: v for k, v in cur.fetchall() if v is not None}}


def providers(kind: str) -> List[tuple]:
    with database() as cur:
        cur.execute(
            "SELECT name, config, secrets FROM providers WHERE kind = %s AND enabled ORDER BY position", (kind,)
        )
        return [(name, config, json.loads(decrypt_pii(secrets))) for name, config, secrets in cur.fetchall()]


# -- Making -------------------------------------------------------------------


def create() -> Path:
    """Write a backup and prove that it can be read back."""
    BACKUPS.mkdir(exist_ok=True)
    target = BACKUPS / f"backup-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.sfb"
    partial = target.with_suffix(".partial")
    try:
        with tempfile.TemporaryDirectory(dir=BACKUPS) as folder:
            dump = Path(folder) / DUMP
            run("pg_dump", "--format=custom", "--no-owner", "--file", str(dump))
            with open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
                writer = EncryptedWriter(file)
                with tarfile.open(fileobj=writer, mode="w|gz") as tar:
                    tar.add(dump, DUMP)
                    outputs = DATA / "outputs"
                    for path in sorted(outputs.rglob("*")) if outputs.is_dir() else []:
                        try:
                            if path.is_file() and not path.is_symlink():
                                tar.add(path, f"outputs/{path.relative_to(outputs)}")
                        except FileNotFoundError:
                            pass  # replaced by a newer build in this moment
                writer.finish()
                file.flush()
                os.fsync(file.fileno())
        verify(partial)
        partial.rename(target)
        return target
    finally:
        partial.unlink(missing_ok=True)


@contextmanager
def opened(path: Path) -> Iterator[Path]:
    """The backup's contents in a temporary folder, once all of it has proven intact."""
    with tempfile.TemporaryDirectory(dir=BACKUPS) as folder, open(path, "rb") as file:
        reader = DecryptedReader(file)
        with tarfile.open(fileobj=reader, mode="r|gz") as tar:
            tar.extractall(folder, filter="data")
        while reader.read(1 << 20):  # up to the block that marks the end
            pass
        run("pg_restore", "--list", str(Path(folder) / DUMP))
        yield Path(folder)


def verify(path: Path) -> None:
    with opened(path):
        pass


def expired(names: List[str], keep_days: int) -> List[str]:
    """Backups past their time, never including the newest one."""
    ours = sorted(n for n in names if NAME.fullmatch(n))
    limit = f"{datetime.now(timezone.utc) - timedelta(days=keep_days):%Y%m%dT%H%M%SZ}"
    return [n for n in ours[:-1] if NAME.fullmatch(n)[1] < limit]


def back_up() -> None:
    """One complete run, recorded for the admin panel."""
    with database() as cur:
        cur.execute(
            "UPDATE backups SET status = 'running' WHERE id = (SELECT id FROM backups WHERE status = 'requested' "
            "ORDER BY created_at LIMIT 1) RETURNING id"
        )
        row = cur.fetchone()
        if row is None:
            cur.execute("INSERT INTO backups (status) VALUES ('running') RETURNING id")
            row = cur.fetchone()
    path, copies, errors = None, [], []
    try:
        path = create()
        keep_days = settings()["backup_keep_days"]
        for name in expired([p.name for p in BACKUPS.iterdir()], keep_days):
            (BACKUPS / name).unlink()
        for name, config, secrets in providers("backup"):
            try:
                storage = S3Storage(config, secrets)
                present = storage.names()  # first, because a refused upload often hides the reason
                storage.upload(path.name, str(path))
                copies.append(name)
                for old in expired([*present, path.name], keep_days):
                    storage.delete(old)
            except StorageError as exc:
                errors.append(f"{name}: {exc}")
    except Exception as exc:
        traceback.print_exc()
        errors.append(str(exc))
    with database() as cur:
        cur.execute(
            "UPDATE backups SET status = %s, file_name = %s, size = %s, copies = %s, error = %s, "
            "finished_at = NOW() WHERE id = %s",
            ("failed" if errors else "done", path and path.name, path and path.stat().st_size,
             json.dumps(copies), "\n".join(errors) or None, row[0]),
        )
    log(f"backup {path and path.name}: {'; '.join(errors) or 'done'}")
    if errors:
        warn_admins("\n".join(errors))
        raise RuntimeError("The backup had problems")


def warn_admins(problem: str) -> None:
    with database() as cur:
        cur.execute("SELECT email FROM users WHERE role = 'platform_admin' AND status = 'active'")
        admins = [r[0] for r in cur.fetchall()]
    name = settings()["site_name"]
    for to in admins:
        for _, config, secrets in providers("email"):
            try:
                mail.send(config, secrets, sender_name=name, to=to, subject=f"{name}: backup problem",
                          body=f"The latest backup had a problem:\n\n{problem}\n\nSee Admin, Backups.\n")
                break
            except mail.MailError as exc:
                log(f"could not warn {to}: {exc}")


def due() -> bool:
    with database() as cur:
        cur.execute("SELECT EXISTS (SELECT 1 FROM backups WHERE status = 'requested')")
        if cur.fetchone()[0]:
            return True
        cur.execute("SELECT MAX(created_at) FROM backups")
        last = cur.fetchone()[0]
    now = datetime.now(timezone.utc)
    scheduled = now.replace(hour=settings()["backup_hour"], minute=0, second=0, microsecond=0)
    if scheduled > now:
        scheduled -= timedelta(days=1)
    return last is None or last < scheduled


def serve() -> None:
    with database() as cur:
        cur.execute(
            "UPDATE backups SET status = 'failed', error = 'Interrupted by a restart', finished_at = NOW() "
            "WHERE status = 'running'"
        )
    for leftover in [*BACKUPS.glob("*.partial"), *BACKUPS.glob("tmp*")]:
        subprocess.run(["rm", "-rf", str(leftover)], check=False)
    log("waiting for the next backup")
    while True:
        try:
            if due():
                back_up()
        except Exception as exc:
            log(f"error: {exc}")
        time.sleep(20)


# -- Restoring ----------------------------------------------------------------


def restore(file_name: str) -> None:
    """
    The backup is loaded into a new database, which then takes the place of the
    current one. The current database is kept under another name.
    """
    path = BACKUPS / Path(file_name).name
    current = os.environ["PGDATABASE"]
    stamp = f"{datetime.now(timezone.utc):%Y%m%d%H%M%S}"
    loading, previous = f"{current}_restoring", f"{current}_before_{stamp}"
    log(f"checking {path.name}")
    with opened(path) as folder:
        run("psql", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", f'DROP DATABASE IF EXISTS "{loading}"')
        run("psql", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", f'CREATE DATABASE "{loading}"')
        log("loading the database")
        run("pg_restore", "--exit-on-error", "--no-owner", "-d", loading, str(folder / DUMP))
        with database(loading) as cur:  # a backup contains its own entry, still unfinished
            cur.execute(
                "UPDATE backups SET status = 'done', file_name = %s, size = %s, finished_at = NOW() "
                "WHERE status = 'running'", (path.name, path.stat().st_size),
            )
        owner = DATA.stat()
        source = folder / "outputs"
        for item in sorted(source.rglob("*")) if source.is_dir() else []:
            target = DATA / "outputs" / item.relative_to(source)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(item.read_bytes())
            os.chown(target, owner.st_uid, owner.st_gid)
        run(
            "psql", "-d", "postgres", "-v", "ON_ERROR_STOP=1",
            "-c", f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{current}'",
            "-c", f'ALTER DATABASE "{current}" RENAME TO "{previous}"',
            "-c", f'ALTER DATABASE "{loading}" RENAME TO "{current}"',
        )
    log(f"restored. The database from before is kept as {previous}")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["now"]:
            back_up()
        elif sys.argv[1:2] == ["restore"] and len(sys.argv) == 3:
            restore(sys.argv[2])
        elif len(sys.argv) == 1:
            serve()
        else:
            sys.exit(__doc__)
    except (ArchiveError, OSError, RuntimeError, tarfile.TarError) as exc:
        sys.exit(f"Failed: {exc}")
