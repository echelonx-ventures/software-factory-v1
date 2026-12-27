"""
Shared pytest fixtures for workers module tests.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ai-production-os"))


class MockRedis:
    """In-memory mock of redis.Redis for testing without a real Redis."""

    def __init__(self) -> None:
        self._data: dict = {}
        self._lists: dict[str, list] = {}
        self._hashes: dict[str, dict] = {}
        self._ttls: dict[str, float] = {}

    def lpush(self, key: str, *values: str) -> int:
        if key not in self._lists:
            self._lists[key] = []
        for v in values:
            self._lists[key].insert(0, v)
        return len(self._lists[key])

    def rpush(self, key: str, *values: str) -> int:
        if key not in self._lists:
            self._lists[key] = []
        for v in values:
            self._lists[key].append(v)
        return len(self._lists[key])

    def lpop(self, key: str) -> str | None:
        if key in self._lists and self._lists[key]:
            return self._lists[key].pop(0)
        return None

    def rpop(self, key: str) -> str | None:
        if key in self._lists and self._lists[key]:
            return self._lists[key].pop()
        return None

    def brpop(self, key: str, timeout: int = 5) -> tuple | None:
        result = self.lpop(key)
        if result:
            return (key, result)
        return None

    def llen(self, key: str) -> int:
        return len(self._lists.get(key, []))

    def lrange(self, key: str, start: int, end: int) -> list:
        lst = self._lists.get(key, [])
        if end == -1:
            return lst[start:]
        return lst[start : end + 1]

    def lrem(self, key: str, count: int, value: str) -> int:
        lst = self._lists.get(key, [])
        removed = 0
        new_lst = []
        for item in lst:
            if item == value and count > 0 and removed < abs(count):
                removed += 1
            else:
                new_lst.append(item)
        self._lists[key] = new_lst
        return removed

    def delete(self, *keys: str) -> int:
        count = 0
        for key in keys:
            if key in self._lists:
                del self._lists[key]
                count += 1
            if key in self._hashes:
                del self._hashes[key]
                count += 1
            if key in self._data:
                del self._data[key]
                count += 1
        return count

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        self._data[key] = value

    def ping(self) -> bool:
        return True

    def hset(self, key: str, field: str, value: str) -> None:
        if key not in self._hashes:
            self._hashes[key] = {}
        self._hashes[key][field] = value

    def hget(self, key: str, field: str) -> str | None:
        return self._hashes.get(key, {}).get(field)

    def hgetall(self, key: str) -> dict:
        return self._hashes.get(key, {})

    def hdel(self, key: str, *fields: str) -> int:
        h = self._hashes.get(key, {})
        count = 0
        for f in fields:
            if f in h:
                del h[f]
                count += 1
        return count

    def scard(self, key: str) -> int:
        return len(self._lists.get(key, []))


@pytest.fixture
def mock_redis() -> MockRedis:
    return MockRedis()
