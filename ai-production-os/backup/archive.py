"""
Encrypted backup files: a compressed tar in authenticated blocks.

Each block is encrypted with AES-256-GCM under a key derived from
PII_ENCRYPTION_KEY. The block number is part of the nonce and the last block is
marked, so a file that was changed, reordered or cut short cannot be opened.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import os
import struct
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"SFBACKUP1"
BLOCK = 1 << 20


class ArchiveError(Exception):
    """The file is damaged, incomplete, or was made with another key."""


def _cipher() -> AESGCM:
    key = base64.b64decode(os.environ["PII_ENCRYPTION_KEY"])
    return AESGCM(hmac.new(key, b"software-factory backup", hashlib.sha256).digest())


class EncryptedWriter(io.RawIOBase):
    def __init__(self, target: BinaryIO) -> None:
        self._target, self._cipher, self._salt = target, _cipher(), os.urandom(8)
        self._pending, self._number = bytearray(), 0
        target.write(MAGIC + self._salt)

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self._pending += data
        while len(self._pending) > BLOCK:
            self._flush_block(bytes(self._pending[:BLOCK]), b"\0")
            del self._pending[:BLOCK]
        return len(data)

    def _flush_block(self, data: bytes, last: bytes) -> None:
        nonce = self._salt + struct.pack(">I", self._number)
        self._number += 1
        sealed = self._cipher.encrypt(nonce, data, last)
        self._target.write(last + struct.pack(">I", len(sealed)) + sealed)

    def finish(self) -> None:
        self._flush_block(bytes(self._pending), b"\1")


class DecryptedReader(io.RawIOBase):
    def __init__(self, source: BinaryIO) -> None:
        if source.read(len(MAGIC)) != MAGIC:
            raise ArchiveError("This is not a backup file")
        self._source, self._cipher, self._salt = source, _cipher(), source.read(8)
        self._pending, self._number, self._done = b"", 0, False

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        parts, wanted = [], size
        while size < 0 or wanted > 0:
            if not self._pending:
                if self._done:
                    break
                self._pending = self._next_block()
                continue
            part = self._pending if size < 0 else self._pending[:wanted]
            self._pending = self._pending[len(part):]
            parts.append(part)
            wanted -= len(part)
        return b"".join(parts)

    def _next_block(self) -> bytes:
        header = self._source.read(5)
        if len(header) < 5:
            raise ArchiveError("The backup file is incomplete")
        last, (length,) = header[:1], struct.unpack(">I", header[1:])
        if length > BLOCK + 16:
            raise ArchiveError("The backup file is damaged")
        nonce = self._salt + struct.pack(">I", self._number)
        self._number += 1
        try:
            data = self._cipher.decrypt(nonce, self._source.read(length), last)
        except InvalidTag:
            raise ArchiveError("The backup file is damaged, or PII_ENCRYPTION_KEY is not the one it was made with") from None
        self._done = last == b"\1"
        return data
