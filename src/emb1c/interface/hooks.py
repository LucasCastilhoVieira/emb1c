from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from emb1c.infrastructure.fs_store import EMB1C_DIR, find_project_root
from emb1c.interface.container import AppContainer

MAX_STDIN_CHARS = 1_000_000
TEXT_AGENTS = ("kiro", "claude", "codex")
AGENTS = (*TEXT_AGENTS, "antigravity", "cursor")
EVENTS = ("prompt", "session", "pre-write", "log", "after-tool")
PATH_KEYS = ("path", "file_path", "filePath", "notebook_path", "TargetFile", "AbsolutePath")
PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+?)\s*$", re.MULTILINE)
PATCH_MOVE = re.compile(r"^\*\*\* Move to: (.+?)\s*$", re.MULTILINE)


@dataclass(frozen=True)
class HookOutcome:
    code: int = 0
    stdout: str = ""
    stderr: str = ""


def run_hook(event: str, agent: str, raw: str, container: AppContainer) -> HookOutcome:
    """Run one hook event. Any failure means 'do nothing': a broken hook must not block the agent."""
    try:
        return _dispatch(event, agent, raw[:MAX_STDIN_CHARS], container)
    except Exception:
        return _neutral(event, agent)


def _neutral(event: str, agent: str) -> HookOutcome:
    """The answer that changes nothing, in the format each agent expects."""
    if agent == "cursor":
        if event == "pre-write":
            return HookOutcome(stdout=json.dumps({"permission": "allow"}))
        if event == "prompt":
            return HookOutcome(stdout=json.dumps({"continue": True}))
        return HookOutcome(stdout="{}")
    return HookOutcome(stdout="{}" if agent == "antigravity" else "")


def _dispatch(event: str, agent: str, raw: str, container: AppContainer) -> HookOutcome:
    payload = _parse(raw)
    root = _resolve_root(payload)
    if root is None:
        return _neutral(event, agent)
    hooks = container.hook

    if event == "prompt":
        if agent == "cursor":
            prompt = payload.get("prompt")
            hooks.stash_prompt(root, prompt if isinstance(prompt, str) else "")
            return HookOutcome(stdout=json.dumps({"continue": True}))
        key = "lastUserInput" if agent == "antigravity" else "prompt"
        prompt = payload.get(key)
        text = hooks.prompt_context(
            root, prompt if isinstance(prompt, str) else "", dedupe=agent == "antigravity"
        )
        return _inject(agent, text)
    if event == "session":
        return _inject(agent, hooks.session_context(root))
    if event == "after-tool":
        text = hooks.pending_context(root) if agent == "cursor" else ""
        tool, args = _tool_call(payload, agent)
        if tool == "Write":
            hooks.record(root, "tool", tool=tool, path=_first(_extract_paths(args, tool)))
        return _inject(agent, text)
    if event == "pre-write":
        return _pre_write(agent, payload, root, container)
    if event == "log":
        tool, args = _tool_call(payload, agent)
        path = _first(_extract_paths(args, tool))
        hooks.record(root, "tool", tool=tool, path=path)
        warning = hooks.track_write(root, path)
        if warning:
            return _inject(agent, warning)
        return _neutral(event, agent)
    return _neutral(event, agent)


def _pre_write(
    agent: str, payload: dict[str, object], root: Path, container: AppContainer
) -> HookOutcome:
    tool, args = _tool_call(payload, agent)
    paths = _extract_paths(args, tool)
    reason = None
    for path in paths:
        reason = container.hook.check_write(root, path)
        if reason:
            break
    if reason is None and not paths:
        shell_cmd = _extract_shell_command(args, tool)
        if shell_cmd:
            reason = container.hook.check_shell_write(root, shell_cmd)
    if agent == "antigravity":
        if reason:
            return HookOutcome(stdout=json.dumps({"decision": "deny", "reason": reason}))
        if paths and not container.hook._workspace.load_config(root).require_approval:
            container.hook.record(root, "pre-write", path=paths[0], blocked=False)
        warning = container.hook.track_write(root, _first(paths))
        if warning:
            step = {"systemMessage": {"systemMessage": warning}}
            return HookOutcome(stdout=json.dumps({"decision": "allow", "injectSteps": [step]}))
        return HookOutcome(stdout=json.dumps({"decision": "allow"}))
    if agent == "cursor":
        if reason:
            deny = {"permission": "deny", "user_message": reason, "agent_message": reason}
            return HookOutcome(stdout=json.dumps(deny))
        return HookOutcome(stdout=json.dumps({"permission": "allow"}))
    return HookOutcome(code=2, stderr=reason) if reason else HookOutcome()


def _inject(agent: str, text: str) -> HookOutcome:
    if agent == "antigravity":
        if not text:
            return HookOutcome(stdout="{}")
        step = {"systemMessage": {"systemMessage": text}}
        return HookOutcome(stdout=json.dumps({"injectSteps": [step]}))
    if agent == "cursor":
        return HookOutcome(stdout=json.dumps({"additional_context": text} if text else {}))
    return HookOutcome(stdout=text + "\n" if text else "")


def _parse(raw: str) -> dict[str, object]:
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _resolve_root(payload: dict[str, object]) -> Path | None:
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        for key in ("workspacePaths", "workspace_roots"):
            roots = payload.get(key)
            if isinstance(roots, list) and roots and isinstance(roots[0], str):
                cwd = roots[0]
                break
        else:
            cwd = str(Path.cwd())
    root = find_project_root(Path(cwd))
    return root if (root / EMB1C_DIR).is_dir() else None


def _tool_call(payload: dict[str, object], agent: str) -> tuple[str, object]:
    if agent == "antigravity":
        call = payload.get("toolCall")
        if isinstance(call, dict):
            return str(call.get("name", "")), call.get("args")
        return "", None
    return str(payload.get("tool_name", "")), payload.get("tool_input")


def _first(paths: list[str]) -> str | None:
    return paths[0] if paths else None


def _extract_shell_command(tool_input: object, tool: str = "") -> str | None:
    if tool == "apply_patch" or not isinstance(tool_input, dict):
        return None
    for key in ("CommandLine", "command", "cmd"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _extract_paths(tool_input: object, tool: str = "") -> list[str]:
    """Paths a write-type tool call will touch. Empty when they cannot be determined."""
    if not isinstance(tool_input, dict):
        return []
    if tool == "apply_patch":
        command = tool_input.get("command")
        if isinstance(command, str):
            return PATCH_FILE.findall(command) + PATCH_MOVE.findall(command)
        return []
    for key in PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return [value]
    operations = tool_input.get("operations")
    if isinstance(operations, list):
        found = [p for op in operations for p in _extract_paths(op, tool)]
        if found:
            return found
    return []
