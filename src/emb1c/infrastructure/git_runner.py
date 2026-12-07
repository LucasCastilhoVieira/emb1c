from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

from emb1c.infrastructure.fs_store import EMB1C_DIR

_IGNORED_PREFIXES = (
    f"{EMB1C_DIR}/",
    ".git/",
    ".kiro/",
    ".agents/",
    ".claude/",
    ".codex/",
    ".cursor/",
)
_IGNORED_FILES = {"AGENTS.md", ".gitignore", ".mcp.json"}


class SubprocessGitInspector:
    def changed_files(self, root: Path) -> list[str] | None:
        try:
            proc = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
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

    def pickaxe_log(self, root: Path, term: str, limit: int = 3) -> list[str]:
        if not term:
            return []
        try:
            proc = subprocess.run(
                ["git", "log", f"-S{term}", "--oneline", f"-n{limit}"],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except FileNotFoundError:
            return []
        if proc.returncode != 0:
            return []
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


class ShellCommandRunner:
    def run(self, command: str, cwd: Path, timeout: float | None = None) -> tuple[int, str]:
        posix = sys.platform != "win32"
        proc = subprocess.Popen(
            command,
            shell=True,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=posix,
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if posix:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    check=False,
                )
                proc.kill()
            proc.communicate()
            return 124, f"timed out after {timeout:g}s"
        output = (stderr or stdout or "").strip()
        return proc.returncode, output
