"""Backup files must open only when complete, unchanged, and with the right key."""

from __future__ import annotations

import base64
import io
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backup"))

import archive  # noqa: E402

DATA = os.urandom(archive.BLOCK * 2 + 1234)
HEADER = len(archive.MAGIC) + 8
FULL_BLOCK = 5 + archive.BLOCK + 16


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("PII_ENCRYPTION_KEY", base64.b64encode(os.urandom(32)).decode())


def seal(data: bytes) -> bytes:
    target = io.BytesIO()
    writer = archive.EncryptedWriter(target)
    for start in range(0, len(data), 700_001):
        writer.write(data[start:start + 700_001])
    writer.finish()
    return target.getvalue()


def unseal(sealed: bytes) -> bytes:
    return archive.DecryptedReader(io.BytesIO(sealed)).read()


@pytest.mark.parametrize("data", [b"", b"x", DATA[:archive.BLOCK], DATA])
def test_round_trip(data):
    assert unseal(seal(data)) == data


def test_damage_is_noticed():
    sealed = seal(DATA)
    first, second = sealed[HEADER:HEADER + FULL_BLOCK], sealed[HEADER + FULL_BLOCK:HEADER + 2 * FULL_BLOCK]
    rest = sealed[HEADER + 2 * FULL_BLOCK:]
    flipped = bytearray(sealed)
    flipped[len(sealed) // 2] ^= 1
    broken = [
        bytes(flipped),
        sealed[:-1],
        sealed[:HEADER] + first + second,  # cut exactly between two blocks
        sealed[:HEADER] + second + first + rest,  # reordered
        b"PK" + sealed,
    ]
    for case in broken:
        with pytest.raises(archive.ArchiveError):
            unseal(case)


def test_another_key_cannot_open_it(monkeypatch):
    sealed = seal(DATA)
    monkeypatch.setenv("PII_ENCRYPTION_KEY", base64.b64encode(os.urandom(32)).decode())
    with pytest.raises(archive.ArchiveError):
        unseal(sealed)
