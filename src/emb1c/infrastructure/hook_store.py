from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from emb1c.infrastructure.fs_store import CACHE_DIR, EMB1C_DIR, atomic_write_text

USAGE_FILE = "usage.jsonl"
MAX_USAGE_BYTES = 256 * 1024


class FileHookStateStore:
    def _dir(self, root: Path) -> Path:
        emb1c_dir = root / EMB1C_DIR
        if not emb1c_dir.is_dir():
            return emb1c_dir / CACHE_DIR
        cache = emb1c_dir / CACHE_DIR
        cache.mkdir(parents=True, exist_ok=True)
        return cache

    def append_usage(self, root: Path, record: dict[str, object]) -> None:
        directory = self._dir(root)
        if not directory.is_dir():
            return
        path = directory / USAGE_FILE
        try:
            if path.is_file() and path.stat().st_size > MAX_USAGE_BYTES:
                path.replace(directory / f"{USAGE_FILE}.1")
            entry = {"ts": datetime.now(UTC).replace(microsecond=0).isoformat(), **record}
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            return

    def _marker(self, root: Path, name: str) -> Path:
        return self._dir(root) / f".hook_{name}"

    def load_marker(self, root: Path, name: str = "last") -> str | None:
        try:
            return self._marker(root, name).read_text(encoding="utf-8").strip() or None
        except OSError:
            return None

    def save_marker(self, root: Path, value: str, name: str = "last") -> None:
        if not self._dir(root).is_dir():
            return
        try:
            atomic_write_text(self._marker(root, name), value)
        except OSError:
            return

    def clear_marker(self, root: Path, name: str = "last") -> None:
        self._marker(root, name).unlink(missing_ok=True)
