from __future__ import annotations

from pathlib import Path

START_MARKER = "<!-- emb1c:start -->"
END_MARKER = "<!-- emb1c:end -->"

PROTOCOL_BLOCK = f"""{START_MARKER}
# emb1c
If no automatic brief was injected, or if `PreInvocation` returned `confidence != high` or relevant `not_found_in_code`, you MUST run `emb1c brief "<english/identifier keywords>" --plain` before opening or grepping files.
If a task edits 3+ files or involves refactoring/architecture, run `emb1c plan create "<title>" --quick --file <paths>` before editing and `emb1c done 01 --summary "..."` when finished; always run `emb1c check` before finishing.
If you fix a non-obvious bug or discover a project convention, persist it with `emb1c context add <topic> --summary "..." --covers <file>` (or `emb1c context append`) or `emb1c rule add --scope "<glob>" "..."` before finishing; if a context is STALE, verify and run `emb1c context refresh <topic>`.
{END_MARKER}"""


class AgentsMdSyncWriter:
    def sync(self, root: Path) -> tuple[Path, str]:
        target = root / "AGENTS.md"

        if not target.exists():
            target.write_text(PROTOCOL_BLOCK + "\n", encoding="utf-8")
            return target, "created"

        existing = target.read_text(encoding="utf-8")
        if START_MARKER in existing and END_MARKER in existing:
            before = existing.split(START_MARKER, 1)[0]
            after = existing.split(END_MARKER, 1)[1]
            target.write_text(f"{before}{PROTOCOL_BLOCK}{after}", encoding="utf-8")
            return target, "updated"

        separator = "\n\n" if existing.strip() else ""
        target.write_text(f"{existing.rstrip()}{separator}{PROTOCOL_BLOCK}\n", encoding="utf-8")
        return target, "appended"

    def unsync(self, root: Path) -> tuple[Path, str]:
        target = root / "AGENTS.md"
        if not target.is_file():
            return target, "absent"

        existing = target.read_text(encoding="utf-8")
        start = existing.find(START_MARKER)
        end = existing.find(END_MARKER, start + len(START_MARKER)) if start != -1 else -1
        if start == -1 or end == -1:
            return target, "unchanged"

        before = existing[:start].rstrip()
        after = existing[end + len(END_MARKER):].strip()
        remaining = "\n\n".join(part for part in (before, after) if part)
        if not remaining:
            target.unlink()
            return target, "deleted"
        target.write_text(remaining + "\n", encoding="utf-8")
        return target, "updated"
