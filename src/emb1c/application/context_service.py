from __future__ import annotations

from datetime import date
from pathlib import Path

from emb1c.domain.entities import ContextDoc, ContextSummary, StaleStatus
from emb1c.domain.errors import ResourceNotFoundError, ValidationError
from emb1c.domain.ports import ContextStore, FileHasher, WorkspaceStore
from emb1c.domain.rules import validate_topic

MAX_NOTE_CHARS = 500
MAX_BODY_CHARS = 4000


class ContextService:
    def __init__(
        self,
        workspace: WorkspaceStore,
        contexts: ContextStore,
        hasher: FileHasher,
    ) -> None:
        self._workspace = workspace
        self._contexts = contexts
        self._hasher = hasher

    def check_staleness(self, root: Path, doc: ContextDoc) -> StaleStatus:
        if not doc.covers:
            return StaleStatus(status="OK")

        changed: list[str] = []
        missing: list[str] = []

        for rel_path in doc.covers:
            target = root / rel_path
            if not self._workspace.file_exists(target):
                missing.append(rel_path)
                continue
            expected = doc.hashes.get(rel_path)
            if expected != self._hasher.compute_hash(target):
                changed.append(rel_path)

        if missing:
            return StaleStatus(status="MISSING", changed_files=changed, missing_files=missing)
        if changed:
            return StaleStatus(status="STALE", changed_files=changed)
        return StaleStatus(status="OK")

    def list_with_status(self, root: Path) -> list[ContextSummary]:
        docs = self._contexts.list_contexts(root)
        summaries: list[ContextSummary] = []
        for doc in docs:
            stale = self.check_staleness(root, doc)
            summaries.append(
                ContextSummary(
                    topic=doc.topic,
                    summary=doc.summary,
                    status=stale.status,
                    covers=doc.covers,
                    changed_files=stale.changed_files,
                    missing_files=stale.missing_files,
                    updated_at=doc.updated_at,
                )
            )
        return summaries

    def add(
        self,
        root: Path,
        topic: str,
        summary: str,
        covers: list[str],
        body: str = "",
        body_file: Path | None = None,
    ) -> tuple[ContextDoc, Path, list[str]]:
        slug = validate_topic(topic)

        final_body = body
        if body_file is not None:
            if not self._workspace.file_exists(body_file):
                raise ResourceNotFoundError(f"Body file not found: '{body_file}'.")
            final_body = self._workspace.read_text_file(body_file)

        normalized_covers = [self._workspace.normalize_rel_path(root, c) for c in covers]
        hashes, missing = self._hasher.hash_files(root, normalized_covers)

        doc = ContextDoc(
            topic=slug,
            summary=summary.strip(),
            covers=normalized_covers,
            hashes=hashes,
            updated_at=date.today().isoformat(),
            body=final_body,
        )
        with self._workspace.locked(root):
            saved_path = self._contexts.save_context(root, doc)
        return doc, saved_path, missing

    def append(
        self, root: Path, topic: str, note: str, covers: list[str]
    ) -> tuple[ContextDoc, list[str], list[str]]:
        """Add one note to an existing context. Hashes of files it already covers are kept."""
        slug = validate_topic(topic)
        text = " ".join(note.split())
        if not text:
            raise ValidationError("The note is empty.")
        if len(text) > MAX_NOTE_CHARS:
            raise ValidationError(f"The note has {len(text)} characters; the limit is {MAX_NOTE_CHARS}.")
        wanted = [self._workspace.normalize_rel_path(root, c) for c in covers]

        with self._workspace.locked(root):
            doc = self._contexts.load_context(root, slug)
            body = f"{doc.body.rstrip()}\n- {text}".lstrip("\n")
            if len(body) > MAX_BODY_CHARS:
                raise ValidationError(
                    f"Context '{slug}' would exceed {MAX_BODY_CHARS} characters. "
                    "Split it into another topic with 'emb1c context add'."
                )
            new = [c for c in dict.fromkeys(wanted) if c not in doc.covers]
            hashes, missing = self._hasher.hash_files(root, new)
            added = [c for c in new if c not in missing]
            doc.body = body
            doc.covers = [*doc.covers, *added]
            doc.hashes = {**doc.hashes, **hashes}
            doc.updated_at = date.today().isoformat()
            self._contexts.save_context(root, doc)
        return doc, added, missing

    def refresh(self, root: Path, topic: str) -> tuple[ContextDoc, list[str]]:
        slug = validate_topic(topic)
        doc = self._contexts.load_context(root, slug)
        if not doc.covers:
            raise ValidationError(f"Context '{slug}' covers no files, so there is nothing to refresh.")
        stale = self.check_staleness(root, doc)
        if stale.missing_files:
            raise ValidationError(
                f"Cannot refresh '{slug}': covered file(s) no longer exist: "
                f"{', '.join(stale.missing_files)}. Re-create it with 'emb1c context add'."
            )
        hashes, _ = self._hasher.hash_files(root, doc.covers)
        doc.hashes = hashes
        doc.updated_at = date.today().isoformat()
        with self._workspace.locked(root):
            self._contexts.save_context(root, doc)
        return doc, stale.changed_files

    def remove(self, root: Path, topic: str) -> str:
        slug = validate_topic(topic)
        with self._workspace.locked(root):
            self._contexts.delete_context(root, slug)
        return slug

    def show(self, root: Path, topic: str) -> tuple[ContextDoc, StaleStatus]:
        doc = self._contexts.load_context(root, topic)
        stale = self.check_staleness(root, doc)
        return doc, stale
