from __future__ import annotations

import subprocess
from pathlib import Path

from emb1c.infrastructure.fs_store import EMB1C_DIR

_IGNORED_PREFIXES = (f"{EMB1C_DIR}/", ".git/")
_IGNORED_FILES = {"AGENTS.md", ".gitignore"}


class SubprocessGitInspector:
    def changed_files(self, root: Path) -> list[str] | None:
        try:
            proc = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError:
            return None

        if proc.returncode != 0:
            return None

        changed: list[str] = []
        for line in proc.stdout.splitlines():
            if len(line) < 4:
                continue
            raw_path = line[3:].strip()
            if " -> " in raw_path:
                raw_path = raw_path.split(" -> ", 1)[1].strip()
            rel = raw_path.strip('"').replace("\\", "/")
            if rel in _IGNORED_FILES or rel.startswith(_IGNORED_PREFIXES):
                continue
            changed.append(rel)
        return sorted(set(changed))


class ShellCommandRunner:
    def run(self, command: str, cwd: Path) -> tuple[int, str]:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        output = (proc.stderr or proc.stdout or "").strip()
        return proc.returncode, output
