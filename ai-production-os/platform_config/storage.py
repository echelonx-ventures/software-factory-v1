"""Files in S3-compatible storage (AWS S3, Cloudflare R2, Backblaze B2, MinIO...)."""

from __future__ import annotations

import hashlib
import hmac
import io
import os
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, BinaryIO, Dict, List, Optional
from urllib.parse import quote, urlparse


class StorageError(Exception):
    """The storage refused a request or could not be reached."""


class S3Storage:
    def __init__(self, config: Dict[str, Any], secrets: Dict[str, str]) -> None:
        self.config = config
        self._secret = secrets["secret_access_key"]
        address = urlparse(config["endpoint"])
        if address.path.strip("/"):
            raise StorageError("The storage address must not contain a path. Enter the bucket in its own field")
        self._host = address.netloc

    def _key(self, name: str) -> str:
        folder = (self.config.get("folder") or "").strip("/")
        return f"{folder}/{name}" if folder else name

    def _request(
        self, method: str, key: str = "", query: Optional[Dict[str, str]] = None,
        body: Optional[BinaryIO] = None, digest: Optional[str] = None, size: int = 0,
    ) -> bytes:
        """One request signed with AWS Signature Version 4."""
        now = datetime.now(timezone.utc)
        stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
        path = "/" + quote(self.config["bucket"], safe="") + ("/" + quote(key, safe="/~") if key else "")
        query_string = "&".join(f"{quote(k, safe='~')}={quote(v, safe='~')}" for k, v in sorted((query or {}).items()))
        digest = digest or hashlib.sha256(b"").hexdigest()
        headers = {"host": self._host, "x-amz-content-sha256": digest, "x-amz-date": stamp}
        signed = ";".join(sorted(headers))
        canonical = "\n".join(
            [method, path, query_string, *(f"{k}:{headers[k]}" for k in sorted(headers)), "", signed, digest]
        )
        scope = f"{day}/{self.config['region']}/s3/aws4_request"
        to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()])
        signing_key = ("AWS4" + self._secret).encode()
        for part in scope.split("/"):
            signing_key = hmac.new(signing_key, part.encode(), hashlib.sha256).digest()
        signature = hmac.new(signing_key, to_sign.encode(), hashlib.sha256).hexdigest()
        headers["Authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.config['access_key_id']}/{scope}, "
            f"SignedHeaders={signed}, Signature={signature}"
        )
        if body is not None:
            headers["Content-Length"] = str(size)
            headers["Content-Type"] = "application/octet-stream"
        url = self.config["endpoint"] + path + (f"?{query_string}" if query_string else "")
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, data=body, method=method, headers=headers), timeout=300
            ) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            raise StorageError(f"The storage answered {exc.code}: {_reason(exc.read(100_000))}") from exc
        except (OSError, ValueError) as exc:
            raise StorageError(f"Cannot reach the storage: {getattr(exc, 'reason', exc)}") from exc

    def upload(self, name: str, path: str) -> None:
        with open(path, "rb") as file:
            digest = hashlib.sha256()
            while block := file.read(1 << 20):
                digest.update(block)
            file.seek(0)
            self._request(
                "PUT", self._key(name), body=file, digest=digest.hexdigest(), size=os.path.getsize(path)
            )

    def names(self) -> List[str]:
        """Names of the files in the configured folder."""
        prefix, found, token = self._key(""), [], None
        while True:
            query = {"list-type": "2", "prefix": prefix}
            if token:
                query["continuation-token"] = token
            try:
                root = ET.fromstring(self._request("GET", query=query))
            except ET.ParseError:
                raise StorageError("The answer is not from an S3-compatible storage") from None
            space = root.tag[: root.tag.index("}") + 1] if "}" in root.tag else ""
            found += [k.text[len(prefix):] for k in root.iter(f"{space}Key") if k.text]
            token = root.findtext(f"{space}NextContinuationToken")
            if not token:
                return found

    def delete(self, name: str) -> None:
        self._request("DELETE", self._key(name))

    def check(self) -> str:
        """Write, find and delete a small file."""
        name, content = "connection-test.txt", b"This file can be deleted.\n"
        self._request(
            "PUT", self._key(name), body=io.BytesIO(content),
            digest=hashlib.sha256(content).hexdigest(), size=len(content),
        )
        if name not in self.names():
            raise StorageError("A test file was written but is not listed")
        self.delete(name)
        return "The storage accepts, lists and deletes files."


def _reason(body: bytes) -> str:
    try:
        root = ET.fromstring(body)
        return next((e.text or "" for e in root.iter() if e.tag.endswith("Message")), "no details")
    except ET.ParseError:
        return body.decode(errors="replace").strip()[:200] or "no details"
