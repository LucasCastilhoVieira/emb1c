from __future__ import annotations

from pathlib import Path

START_MARKER = "<!-- emb1c:start -->"
END_MARKER = "<!-- emb1c:end -->"

def build_protocol_block(language: str = "en", token_saver: bool = False) -> str:
    is_pt = language.strip().lower().startswith("pt")
    lang_line = (
        "3. Memory & Finish: run `emb1c done 01 --summary \"...\"` and `emb1c check`; persist bugfixes/conventions with `emb1c context add`/`append` or `emb1c rule add` (if STALE, run `emb1c context refresh <topic>`). "
        "LANGUAGE=pt-BR: write plans, tasks, criteria, `--summary`, contexts, and rules in pt-BR; use English/identifiers ONLY in `emb1c brief`."
        if is_pt
        else "3. Memory & Finish: run `emb1c done 01 --summary \"...\"` and `emb1c check`; persist non-obvious bugfixes/conventions with `emb1c context add`/`append` or `emb1c rule add` (if STALE, run `emb1c context refresh <topic>`)."
    )
    if token_saver:
        lang_line += " TOKEN_SAVER=on: read line ranges (@start-end) or `emb1c scan --skeleton` instead of full files; keep replies concise."
    return "\n".join(
        [
            START_MARKER,
            "# emb1c",
            "1. Brief: if `PreInvocation` had `confidence != high` or relevant `not_found_in_code` (or no auto-brief), run `emb1c brief \"<english/identifier keywords>\" --plain` before reading/grepping files.",
            "2. Plan: if editing 3+ files or refactoring, run `emb1c plan create \"<title>\" --quick --file <paths>` first; if `require_approval: true`, STOP after `plan create` and verify `emb1c plan next --claim <agent>` (`emb1c plan approve` ran) before editing.",
            lang_line,
            END_MARKER,
        ]
    )


PROTOCOL_BLOCK = build_protocol_block("en")


class AgentsMdSyncWriter:
    def sync(self, root: Path, language: str = "en", token_saver: bool = False) -> tuple[Path, str]:
        target = root / "AGENTS.md"
        block = build_protocol_block(language, token_saver=token_saver)

        if not target.exists():
            target.write_text(block + "\n", encoding="utf-8")
            return target, "created"

        existing = target.read_text(encoding="utf-8")
        if START_MARKER in existing and END_MARKER in existing:
            before = existing.split(START_MARKER, 1)[0]
            after = existing.split(END_MARKER, 1)[1]
            target.write_text(f"{before}{block}{after}", encoding="utf-8")
            return target, "updated"

        separator = "\n\n" if existing.strip() else ""
        target.write_text(f"{existing.rstrip()}{separator}{block}\n", encoding="utf-8")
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
