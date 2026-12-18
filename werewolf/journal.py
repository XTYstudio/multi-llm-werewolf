import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Self, TextIO
from urllib.parse import quote
from uuid import uuid4


class GameJournal:
    def __init__(self, folder: Path, secrets: tuple[str, ...] = ()) -> None:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = folder / f"game-{uuid4().hex}.jsonl"
        self._secrets = sorted(
            {variant for secret in secrets if secret for variant in (secret, quote(secret, safe=""))},
            key=len, reverse=True,
        )
        self._file: TextIO

    def __enter__(self) -> Self:
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        self._file = os.fdopen(fd, "w", encoding="utf-8", errors="backslashreplace")
        return self

    def __exit__(self, *exc) -> None:
        self._file.close()

    def redact_text(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "[REDACTED]")
        return text

    def redact(self, value):
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            return {self.redact_text(key): self.redact(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.redact(item) for item in value]
        return value

    def write(self, kind: str, **record) -> None:
        entry = {"type": kind, "time": datetime.now(timezone.utc).isoformat(), **record}
        self._file.write(json.dumps(self.redact(entry), ensure_ascii=False) + "\n")
        self._file.flush()
