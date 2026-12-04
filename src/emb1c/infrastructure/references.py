from __future__ import annotations

import re
from pathlib import Path

from emb1c.domain.search import FileIndex, Reference, is_doc_path

MAX_SCAN_BYTES = 40_000_000
MAX_FILE_BYTES = 300_000


class LocalReferenceFinder:
    def find(
        self,
        root: Path,
        index: FileIndex,
        names: list[str],
        exclude: set[str],
        max_files_per_name: int = 12,
    ) -> list[Reference]:
        if not names:
            return []
        pattern = re.compile(r"\b(" + "|".join(re.escape(n) for n in names) + r")\b")
        per_file: dict[str, dict[str, int]] = {}
        scanned = 0
        for rel, entry in index.items():
            if rel in exclude or entry.size > MAX_FILE_BYTES or is_doc_path(rel):
                continue
            scanned += entry.size
            if scanned > MAX_SCAN_BYTES:
                break
            try:
                text = (root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in pattern.finditer(text):
                counts = per_file.setdefault(rel, {})
                counts[match.group(1)] = counts.get(match.group(1), 0) + 1

        files_per_name: dict[str, int] = {}
        for counts in per_file.values():
            for name in counts:
                files_per_name[name] = files_per_name.get(name, 0) + 1
        too_common = {n for n, c in files_per_name.items() if c > max_files_per_name}

        references: list[Reference] = []
        for rel, counts in per_file.items():
            kept = {n: c for n, c in counts.items() if n not in too_common}
            if kept:
                references.append(Reference(path=rel, names=sorted(kept), count=sum(kept.values())))
        references.sort(key=lambda r: (-len(r.names), -r.count, r.path))
        return references
