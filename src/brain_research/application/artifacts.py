"""Content-addressed evidence artifacts with secret-safe serialization."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any


class ArtifactPolicyError(Exception):
    """Raised when an artifact looks like it contains credential material."""


class FileArtifactStore:
    """Store immutable artifacts by SHA-256 under a private local root."""

    _sensitive = re.compile(
        r"(?:password|passwd|cookie|authorization|api[_-]?key|access[_-]?token|secret)",
        flags=re.IGNORECASE,
    )

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def put_bytes(self, content: bytes, *, media_type: str) -> str:
        if len(content) > 50_000_000:
            raise ArtifactPolicyError("artifact exceeds 50 MB bound")
        digest = hashlib.sha256(content).hexdigest()
        directory = self.root / digest[:2]
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / digest
        if not target.exists():
            target.write_bytes(content)
        metadata = directory / f"{digest}.json"
        if not metadata.exists():
            metadata.write_text(
                json.dumps(
                    {
                        "sha256": digest,
                        "byte_size": len(content),
                        "media_type": media_type,
                    },
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
        return f"artifact://sha256/{digest}"

    def put_text(self, text: str, *, media_type: str = "text/plain") -> str:
        return self.put_bytes(text.encode("utf-8"), media_type=media_type)

    def put_json(
        self, value: dict[str, Any], *, media_type: str = "application/json"
    ) -> str:
        self._assert_safe(value)
        content = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        return self.put_bytes(content, media_type=media_type)

    def read(self, reference: str) -> bytes:
        prefix = "artifact://sha256/"
        if not reference.startswith(prefix):
            raise ArtifactPolicyError("unsupported artifact reference")
        digest = reference.removeprefix(prefix)
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ArtifactPolicyError("invalid artifact digest")
        target = self.root / digest[:2] / digest
        return target.read_bytes()

    def _assert_safe(self, value: object, *, path: str = "payload") -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if self._sensitive.search(str(key)):
                    raise ArtifactPolicyError(
                        f"sensitive field is not storable: {path}.{key}"
                    )
                self._assert_safe(child, path=f"{path}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                self._assert_safe(child, path=f"{path}[{index}]")
