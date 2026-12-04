from __future__ import annotations

from pathlib import Path

START_MARKER = "<!-- emb1c:start -->"
END_MARKER = "<!-- emb1c:end -->"

PROTOCOL_BLOCK = f"""{START_MARKER}
# emb1c — Project Protocol

This repository uses the `emb1c` CLI for shared project memory (`.emb1c/`), task orchestration, and token savings.

## Required workflow
1. **Map locally at zero token cost:** run `emb1c scan --plain` and `emb1c context list --plain` before reading files.
2. **Refresh stale context (`STALE`):** if a relevant topic is marked `STALE`, inspect the `changed` files and update it via `emb1c context add <topic> ...`.
3. **Plan before coding:** use `emb1c plan create "<title>" --quick` for small changes, or create a full plan with `emb1c plan add-task`.
4. **Pack surgical context per task:** run `emb1c plan next --claim <agent-name> --plain` followed by `emb1c pack --task <id> --plain` (includes scoped rules, relevant context, and code skeletons).
5. **Finish with quality gates:** run `emb1c done <id> --summary "<short summary>"` (runs checks, validates Git scope, and updates `handoff.md`).
6. **Persist durable knowledge:** record module pitfalls with `emb1c rule add --scope "<glob>" "..."` and architecture/API notes with `emb1c context add`.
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
