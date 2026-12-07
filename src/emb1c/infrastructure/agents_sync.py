from __future__ import annotations

from pathlib import Path

START_MARKER = "<!-- emb1c:start -->"
END_MARKER = "<!-- emb1c:end -->"

def build_protocol_block(language: str = "en", token_saver: bool = False) -> str:
    is_pt = language.strip().lower().startswith("pt")
    lang_line = (
        "3. Finish: run `emb1c done 01 --summary \"...\"` & `emb1c check`; save notes/rules with `emb1c context add`/`append` or `emb1c rule add` (`emb1c context refresh <topic>` if STALE). "
        "LANGUAGE=pt-BR: write plans, tasks, criteria, `--summary`, contexts, and rules in pt-BR; English/identifiers ONLY in `emb1c brief`."
        if is_pt
        else "3. Finish: run `emb1c done 01 --summary \"...\"` & `emb1c check`; save bugfixes/conventions with `emb1c context add`/`append` or `emb1c rule add` (`emb1c context refresh <topic>` if STALE)."
    )
    if token_saver:
        lang_line += " TOKEN_SAVER=on: read line ranges (@start-end) or `emb1c scan --skeleton` instead of full files; be concise."
    return "\n".join(
        [
            START_MARKER,
            "# emb1c",
            "1. Config & Brief: prefer `emb1c_*` MCP tools (or CLI); check `.emb1c/config.yaml`/`emb1c config:` first, and if `PreInvocation` had `confidence != high` or `not_found_in_code` (or no auto-brief), run `emb1c brief \"<en keywords>\" --plain` before reading.",
            "2. Plan & Approval: if `require_approval: true`, ALWAYS stop and ask the user's explicit approval before ANY edit, even 1 file (and wait for `emb1c plan approve` when a plan exists); if editing 3+ files or refactoring, run `emb1c plan create \"<title>\" --quick --file <paths>` first.",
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
