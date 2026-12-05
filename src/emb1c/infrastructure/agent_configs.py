from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from emb1c.domain.errors import ValidationError
from emb1c.infrastructure.fs_store import atomic_write_text

SUPPORTED_AGENTS = ("kiro", "claude", "codex", "cursor", "antigravity")
COMMAND_PREFIX = "emb1c hook "
KIRO_FILE = Path(".kiro") / "agents" / "emb1c.json"
ANTIGRAVITY_FILE = Path(".agents") / "hooks.json"
CLAUDE_FILE = Path(".claude") / "settings.local.json"
CODEX_FILE = Path(".codex") / "hooks.json"
CURSOR_FILE = Path(".cursor") / "hooks.json"
ANTIGRAVITY_KEY = "emb1c"
HOOK_TIMEOUT_SECONDS = 8


def _kiro_config() -> dict[str, Any]:
    ms = HOOK_TIMEOUT_SECONDS * 1000
    return {
        "name": "emb1c",
        "description": "Default tools plus emb1c hooks: local brief on each task prompt and an optional write gate (require_approval).",
        "tools": ["*"],
        "hooks": {
            "agentSpawn": [{"command": "emb1c hook session --agent kiro", "timeout_ms": ms}],
            "userPromptSubmit": [{"command": "emb1c hook prompt --agent kiro", "timeout_ms": ms}],
            "preToolUse": [
                {
                    "matcher": "write",
                    "command": "emb1c hook pre-write --agent kiro",
                    "timeout_ms": ms,
                },
                {
                    "matcher": "execute_bash",
                    "command": "emb1c hook pre-write --agent kiro",
                    "timeout_ms": ms,
                },
            ],
            "postToolUse": [
                {"matcher": "write", "command": "emb1c hook log --agent kiro", "timeout_ms": ms}
            ],
        },
    }


def _antigravity_entry() -> dict[str, Any]:
    def handler(event: str) -> dict[str, Any]:
        return {
            "type": "command",
            "command": f"emb1c hook {event} --agent antigravity",
            "timeout": HOOK_TIMEOUT_SECONDS,
        }

    return {
        "enabled": True,
        "SessionStart": [handler("session")],
        "PreInvocation": [handler("prompt")],
        "PreToolUse": [
            {
                "matcher": "write_file|edit_file|write_to_file|run_command",
                "hooks": [handler("pre-write")],
            }
        ],
        "PostToolUse": [
            {"matcher": "write_file|edit_file|write_to_file", "hooks": [handler("log")]}
        ],
    }


def _dump(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _is_ours_kiro(data: dict[str, Any]) -> bool:
    hooks = data.get("hooks")
    if data.get("name") != "emb1c" or not isinstance(hooks, dict) or not hooks:
        return False
    commands = [
        h.get("command", "") for items in hooks.values() if isinstance(items, list) for h in items
    ]
    return bool(commands) and all(str(c).startswith(COMMAND_PREFIX) for c in commands)


def _prune_empty_dirs(path: Path, stop: Path) -> None:
    current = path
    while current != stop and current.is_dir():
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


def _cmd(event: str, agent: str) -> str:
    return f"emb1c hook {event} --agent {agent}"


def _grouped_hooks(agent: str, spec: dict[str, tuple[str | None, str]]) -> dict[str, Any]:
    """Claude Code and Codex format: event -> [{matcher?, hooks: [handler]}]."""
    hooks: dict[str, Any] = {}
    for event, (matcher, hook_event) in spec.items():
        handler = {
            "type": "command",
            "command": _cmd(hook_event, agent),
            "timeout": HOOK_TIMEOUT_SECONDS,
        }
        group: dict[str, Any] = {"hooks": [handler]}
        if matcher:
            group["matcher"] = matcher
        hooks[event] = [group]
    return hooks


def _claude_hooks() -> dict[str, Any]:
    return _grouped_hooks(
        "claude",
        {
            "SessionStart": ("startup|resume", "session"),
            "UserPromptSubmit": (None, "prompt"),
            "PreToolUse": ("Edit|Write|NotebookEdit|Bash", "pre-write"),
            "PostToolUse": ("Edit|Write|NotebookEdit", "log"),
        },
    )


def _codex_hooks() -> dict[str, Any]:
    return _grouped_hooks(
        "codex",
        {
            "SessionStart": ("startup|resume", "session"),
            "UserPromptSubmit": (None, "prompt"),
            "PreToolUse": ("apply_patch", "pre-write"),
            "PostToolUse": ("apply_patch", "log"),
        },
    )


def _cursor_hooks() -> dict[str, Any]:
    def entry(event: str, matcher: str | None = None) -> dict[str, Any]:
        item: dict[str, Any] = {
            "command": _cmd(event, "cursor"),
            "timeout": HOOK_TIMEOUT_SECONDS,
        }
        if matcher:
            item["matcher"] = matcher
        return item

    return {
        "sessionStart": [entry("session")],
        "beforeSubmitPrompt": [entry("prompt")],
        "preToolUse": [entry("pre-write", "Write"), entry("pre-write", "Shell")],
        "postToolUse": [entry("after-tool")],
    }


def _is_ours(item: object) -> bool:
    """True for a flat handler or a matcher group whose commands all belong to emb1c."""
    if not isinstance(item, dict):
        return False
    nested = item.get("hooks")
    handlers = nested if isinstance(nested, list) else [item]
    commands = [h.get("command", "") for h in handlers if isinstance(h, dict)]
    return bool(commands) and all(str(c).startswith(COMMAND_PREFIX) for c in commands)


def _merge_events(existing: object, ours: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    for event, items in ours.items():
        current = merged.get(event)
        kept = [i for i in current if not _is_ours(i)] if isinstance(current, list) else []
        merged[event] = [*kept, *items]
    return merged


def _strip_events(existing: object) -> dict[str, Any]:
    stripped: dict[str, Any] = {}
    if not isinstance(existing, dict):
        return stripped
    for event, items in existing.items():
        if not isinstance(items, list):
            stripped[event] = items
            continue
        kept = [i for i in items if not _is_ours(i)]
        if kept or not items:
            stripped[event] = kept
    return stripped


class AgentHookInstaller:
    def install(self, root: Path, agent: str) -> str:
        if agent == "kiro":
            return self._install_kiro(root)
        if agent == "claude":
            return self._install_shared(root, CLAUDE_FILE, _claude_hooks(), flat=False)
        if agent == "codex":
            return self._install_shared(root, CODEX_FILE, _codex_hooks(), flat=False)
        if agent == "cursor":
            return self._install_shared(root, CURSOR_FILE, _cursor_hooks(), flat=True)
        if agent == "antigravity":
            return self._install_antigravity(root)
        raise ValidationError(
            f"Unknown agent '{agent}'. Supported: {', '.join(SUPPORTED_AGENTS)}."
        )

    def uninstall(self, root: Path) -> dict[str, str]:
        return {
            "kiro": self._uninstall_kiro(root),
            "claude": self._uninstall_shared(root, CLAUDE_FILE, flat=False),
            "codex": self._uninstall_shared(root, CODEX_FILE, flat=False),
            "cursor": self._uninstall_shared(root, CURSOR_FILE, flat=True),
            "antigravity": self._uninstall_antigravity(root),
        }

    def _install_shared(
        self, root: Path, relative: Path, ours: dict[str, Any], flat: bool
    ) -> str:
        """Merge hooks into a JSON file the user may also edit (Claude, Codex, Cursor)."""
        path = root / relative
        label = relative.as_posix()
        data: dict[str, Any] = {}
        existed = path.exists()
        if existed:
            loaded = _load_json(path)
            if loaded is None:
                return f"{label} (skipped: not valid JSON, fix it and run init again)"
            data = loaded
        before = json.dumps(data, sort_keys=True)
        if flat:
            data.setdefault("version", 1)
        data["hooks"] = _merge_events(data.get("hooks"), ours)
        if json.dumps(data, sort_keys=True) == before:
            return f"{label} (unchanged)"
        atomic_write_text(path, _dump(data))
        return f"{label} ({'updated' if existed else 'created'})"

    def _uninstall_shared(self, root: Path, relative: Path, flat: bool) -> str:
        path = root / relative
        if not path.is_file():
            return "absent"
        data = _load_json(path)
        if data is None or "hooks" not in data:
            return "unchanged"
        stripped = _strip_events(data["hooks"])
        if stripped == data["hooks"]:
            return "unchanged"
        if stripped:
            data["hooks"] = stripped
        else:
            del data["hooks"]
        leftovers = {k: v for k, v in data.items() if not (flat and k == "version")}
        if leftovers:
            atomic_write_text(path, _dump(data))
            return "updated"
        path.unlink()
        _prune_empty_dirs(path.parent, root)
        return "removed"

    def _install_kiro(self, root: Path) -> str:
        path = root / KIRO_FILE
        text = _dump(_kiro_config())
        if path.exists():
            current = _load_json(path)
            if current is None or not _is_ours_kiro(current):
                return f"{KIRO_FILE.as_posix()} (skipped: exists and is not managed by emb1c)"
            if path.read_text(encoding="utf-8") == text:
                return f"{KIRO_FILE.as_posix()} (unchanged)"
            atomic_write_text(path, text)
            return f"{KIRO_FILE.as_posix()} (updated)"
        atomic_write_text(path, text)
        return f"{KIRO_FILE.as_posix()} (created)"

    def _uninstall_kiro(self, root: Path) -> str:
        path = root / KIRO_FILE
        if not path.is_file():
            return "absent"
        data = _load_json(path)
        if data is None or not _is_ours_kiro(data):
            return "kept (not managed by emb1c)"
        path.unlink()
        _prune_empty_dirs(path.parent, root)
        return "removed"

    def _install_antigravity(self, root: Path) -> str:
        path = root / ANTIGRAVITY_FILE
        label = ANTIGRAVITY_FILE.as_posix()
        data: dict[str, Any] = {}
        existed = path.exists()
        if existed:
            loaded = _load_json(path)
            if loaded is None:
                return f"{label} (skipped: not valid JSON, fix it and run init again)"
            data = loaded
        entry = _antigravity_entry()
        if data.get(ANTIGRAVITY_KEY) == entry:
            return f"{label} (unchanged)"
        data[ANTIGRAVITY_KEY] = entry
        atomic_write_text(path, _dump(data))
        return f"{label} ({'updated' if existed else 'created'})"

    def _uninstall_antigravity(self, root: Path) -> str:
        path = root / ANTIGRAVITY_FILE
        if not path.is_file():
            return "absent"
        data = _load_json(path)
        if data is None or ANTIGRAVITY_KEY not in data:
            return "unchanged"
        del data[ANTIGRAVITY_KEY]
        if data:
            atomic_write_text(path, _dump(data))
            return "updated"
        path.unlink()
        _prune_empty_dirs(path.parent, root)
        return "removed"
