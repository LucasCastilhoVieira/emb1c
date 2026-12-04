from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal

from emb1c.domain.rules import estimate_tokens, slugify
from emb1c.domain.search import FileIndex, IndexedFile, is_doc_path, is_test_path

BodyMode = Literal["summary", "symbols"]

AUTO_PREFIX = "auto-"
MIN_FILES = 2
MAX_COVERS = 25
BODY_CHARS = 600


@dataclass(slots=True)
class AutoContext:
    topic: str
    summary: str
    body: str
    covers: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return f"{self.topic} {self.summary} {self.body}"

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.summary + self.body)


def build_auto_contexts(
    index: FileIndex,
    mode: BodyMode = "summary",
    min_files: int = MIN_FILES,
    max_covers: int = MAX_COVERS,
    body_chars: int = BODY_CHARS,
) -> list[AutoContext]:
    """One context per directory, derived only from the index (no LLM, size-capped)."""
    groups: dict[str, list[IndexedFile]] = {}
    for path, entry in index.items():
        if is_test_path(path) or is_doc_path(path):
            continue
        parent = str(PurePosixPath(path).parent)
        groups.setdefault(parent, []).append(entry)

    contexts: list[AutoContext] = []
    for directory, entries in sorted(groups.items()):
        if len(entries) < min_files:
            continue
        ranked = sorted(entries, key=lambda e: (-len(e.symbols), e.path))[:max_covers]
        label = "the project root" if directory == "." else directory
        contexts.append(
            AutoContext(
                topic=AUTO_PREFIX + (slugify(directory) if directory != "." else "root"),
                summary=f"{len(entries)} files in {label}",
                body=_body(ranked, mode, body_chars),
                covers=sorted(e.path for e in ranked),
            )
        )
    return contexts


def _body(entries: list[IndexedFile], mode: BodyMode, limit: int) -> str:
    parts: list[str] = []
    used = 0
    for entry in entries:
        name = PurePosixPath(entry.path).name
        if mode == "symbols":
            names = ", ".join(s.name for s in entry.symbols[:6])
            line = f"{name}: {names}" if names else name
        else:
            line = f"{name}: {entry.summary}" if entry.summary else name
        if used + len(line) > limit:
            break
        parts.append(line)
        used += len(line) + 1
    return "\n".join(parts)
