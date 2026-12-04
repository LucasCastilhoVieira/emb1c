from __future__ import annotations

import hashlib
from pathlib import Path


class Sha256FileHasher:
    def compute_hash(self, file_path: Path) -> str:
        raw = file_path.read_bytes().replace(b"\r\n", b"\n")
        return hashlib.sha256(raw).hexdigest()[:12]

    def hash_files(self, root: Path, rel_paths: list[str]) -> tuple[dict[str, str], list[str]]:
        hashes: dict[str, str] = {}
        missing: list[str] = []
        for rel_path in rel_paths:
            target = root / rel_path
            if target.is_file():
                hashes[rel_path] = self.compute_hash(target)
            else:
                missing.append(rel_path)
        return hashes, missing
