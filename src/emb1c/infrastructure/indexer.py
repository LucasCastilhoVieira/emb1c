from __future__ import annotations

import ast
import json
import os
import re
from bisect import bisect_left
from pathlib import Path

from emb1c.domain.entities import ProjectConfig
from emb1c.domain.search import (
    DOC_NAMES,
    DOC_SUFFIXES,
    FileIndex,
    IndexedFile,
    Symbol,
    symbol_token_list,
)
from emb1c.infrastructure.code_scanner import _EXT_STACK

MAX_FILE_BYTES = 1_000_000
MAX_SUMMARY_CHARS = 300
_INDEXABLE = frozenset(_EXT_STACK) | DOC_SUFFIXES
MAX_DOC_JSON_BYTES = 200_000
MAX_DOC_SUMMARY_CHARS = 400
_SKIPPED_NAMES = frozenset(
    {
        "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "composer.lock", "pipfile.lock",
        "poetry.lock", "uv.lock", "cargo.lock", "npm-shrinkwrap.json",
    }
)
_MD_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
_RST_UNDERLINE = re.compile(r"^([=\-~^\"`#*+])\1{2,}\s*$")
_YAML_KEY = re.compile(r"^( {0,2})([A-Za-z_][\w.\-]*)\s*:")
_TOML_SECTION = re.compile(r"^\s*\[+\s*([\w.\-\" ]+?)\s*\]+")
_TOML_KEY = re.compile(r"^([A-Za-z_][\w.\-]*)\s*=")
_SQL_OBJECT = re.compile(
    r"create\s+(?:or\s+replace\s+)?(?:unique\s+)?(?:table|view|function|procedure|index|trigger)"
    r"\s+(?:if\s+not\s+exists\s+)?([\w.\"]+)",
    re.IGNORECASE,
)
_DOCKER_LINE = re.compile(r"^\s*(?:FROM|ARG|ENV)\s+(\S+)", re.IGNORECASE)
_MAKE_TARGET = re.compile(r"^([A-Za-z0-9_][\w.\-]*)\s*:(?!=)")

def _first_line(doc: str | None) -> str:
    if not doc:
        return ""
    stripped = doc.strip()
    return stripped.splitlines()[0][:120] if stripped else ""


_HTTP_METHODS = frozenset({"get", "post", "put", "delete", "patch", "options", "head", "route", "api_route"})
_JS_ROUTE_RE = re.compile(
    r"""(?:router|app)\s*\.\s*(get|post|put|delete|patch|all|use)\s*\(\s*['"`]([^'"`]+)['"`]""",
    re.IGNORECASE,
)
_SPRING_ROUTE_RE = re.compile(
    r"""@(?:Get|Post|Put|Delete|Patch|Request)Mapping\s*\(\s*(?:value\s*=\s*)?['"]([^'"]+)['"]""",
)


def _decorator_route(decorator: ast.expr) -> str | None:
    if not isinstance(decorator, ast.Call):
        return None
    func = decorator.func
    attr = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
    if attr.lower() not in _HTTP_METHODS:
        return None
    if decorator.args and isinstance(decorator.args[0], ast.Constant) and isinstance(decorator.args[0].value, str):
        return decorator.args[0].value
    for kw in decorator.keywords:
        if kw.arg == "path" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
            return kw.value.value
    return None


def _python_symbols(source: str) -> tuple[str, list[Symbol], list[str]]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return "", [], []

    docs: list[str] = [_first_line(ast.get_docstring(tree))]
    symbols: list[Symbol] = []
    routes: list[str] = []

    def start_of(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> int:
        decorators = [d.lineno for d in node.decorator_list]
        return min([node.lineno, *decorators])

    def collect_routes(node: ast.FunctionDef | ast.AsyncFunctionDef, qualname: str) -> None:
        for dec in node.decorator_list:
            path = _decorator_route(dec)
            if path:
                routes.append(f"route {path} -> {qualname}")

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(Symbol(node.name, "def", start_of(node), node.end_lineno or node.lineno))
            docs.append(_first_line(ast.get_docstring(node)))
            collect_routes(node, node.name)
        elif isinstance(node, ast.ClassDef):
            symbols.append(
                Symbol(node.name, "class", start_of(node), node.end_lineno or node.lineno)
            )
            docs.append(_first_line(ast.get_docstring(node)))
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qual = f"{node.name}.{item.name}"
                    symbols.append(
                        Symbol(
                            qual,
                            "method",
                            start_of(item),
                            item.end_lineno or item.lineno,
                        )
                    )
                    collect_routes(item, qual)
    return " ".join(d for d in docs if d)[:MAX_SUMMARY_CHARS], symbols, routes


_MODS = (
    r"(?:(?:public|private|protected|internal|static|final|abstract|override|virtual|async|"
    r"synchronized|sealed|extern|unsafe|open|suspend|default|partial|readonly|inline|"
    r"fileprivate|mutating|data|const)\s+)"
)
_NOT_NAMES = frozenset(
    {"if", "for", "while", "switch", "catch", "return", "new", "else", "using", "lock",
     "foreach", "sizeof", "typeof", "defined", "do", "case", "throw"}
)

_KEYWORD_FILTERED = frozenset(
    {".java", ".cs", ".c", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".hh"}
)

_PATTERNS: dict[str, list[tuple[re.Pattern[str], str]]] = {}


def _register(suffixes: tuple[str, ...], patterns: list[tuple[str, str]]) -> None:
    compiled = [(re.compile(pattern), kind) for pattern, kind in patterns]
    for suffix in suffixes:
        _PATTERNS[suffix] = compiled


_register(
    (".ts", ".tsx", ".js", ".jsx", ".mjs"),
    [
        (
            r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
            r"(?:(?P<kw>function\*?|class|interface|type|enum)\s+(?P<name>\w+)"
            r"|(?:const|let)\s+(?P<alt>\w+)\s*=\s*(?:async\s*)?\([^)]*\)\s*(?::[^=]+)?=>)",
            "auto",
        ),
    ],
)
_register(
    (".go",),
    [
        (
            r"^func\s+(?:\((?:\w+\s+)?\*?(?P<recv>\w+)(?:\[[^\]]*\])?\)\s*)?(?P<name>\w+)",
            "def",
        ),
        (r"^type\s+(?P<name>\w+)", "class"),
    ],
)
_register(
    (".rs",),
    [
        (
            r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:(?:const|async|unsafe|extern(?:\s+\"[^\"]*\")?)\s+)*"
            r"fn\s+(?P<name>\w+)",
            "def",
        ),
        (
            r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait|type|mod|union)\s+(?P<name>\w+)",
            "class",
        ),
        (
            r"^\s*(?:unsafe\s+)?impl(?:<[^>]*>)?\s+(?:[\w:<>,\s]+?\s+for\s+)?(?P<name>\w+)",
            "class",
        ),
    ],
)
_register(
    (".java", ".cs"),
    [
        (
            rf"^\s*{_MODS}*(?:class|interface|enum|record|struct)\s+(?P<name>\w+)",
            "class",
        ),
        (
            rf"^\s*{_MODS}+(?:[\w<>\[\],.?*&]+\s+)+(?P<name>\w+)\s*\(",
            "def",
        ),
    ],
)
_register(
    (".kt",),
    [
        (rf"^\s*{_MODS}*(?:class|interface|object|enum\s+class)\s+(?P<name>\w+)", "class"),
        (
            rf"^\s*{_MODS}*fun\s+(?:<[^>]*>\s+)?(?:[\w.<>?]+\.)?(?P<name>\w+)\s*\(",
            "def",
        ),
    ],
)
_register(
    (".php",),
    [
        (r"^\s*(?:abstract\s+|final\s+)*(?:class|interface|trait|enum)\s+(?P<name>\w+)", "class"),
        (rf"^\s*{_MODS}*function\s+&?(?P<name>\w+)", "def"),
    ],
)
_register(
    (".swift",),
    [
        (
            rf"^\s*{_MODS}*(?:class|struct|enum|protocol|extension|actor)\s+(?P<name>\w+)",
            "class",
        ),
        (rf"^\s*{_MODS}*func\s+(?P<name>\w+)", "def"),
    ],
)
_register(
    (".c", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".hh"),
    [
        (r"^\s*(?:class|struct)\s+(?P<name>\w+)\s*(?::[^;{]*)?\{?\s*$", "class"),
        (
            r"^(?!\s)(?!#)(?:[\w:<>*&~,]+\s+)+[*&]*(?P<name>[A-Za-z_][\w:]*)\s*\([^;]*$",
            "def",
        ),
    ],
)
_register(
    (".rb",),
    [
        (r"^\s*(?:class|module)\s+(?P<name>[\w:]+)", "class"),
        (r"^\s*def\s+(?:self\.)?(?P<name>[\w?!=]+)", "def"),
    ],
)

_BRACE_TOKEN = re.compile(
    r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])'|`(?:\\.|[^`\\])*`|[{};]",
    re.S,
)


def _structure_events(source: str) -> list[tuple[int, str]]:
    events: list[tuple[int, str]] = []
    line = 1
    last = 0
    for match in _BRACE_TOKEN.finditer(source):
        text = match.group()
        if text in ("{", "}", ";"):
            line += source.count("\n", last, match.start())
            last = match.start()
            events.append((line, text))
    return events


def _brace_end(events: list[tuple[int, str]], start_line: int, fallback: int) -> int:
    depth = 0
    seen = False
    position = bisect_left(events, (start_line, ""))
    for line, char in events[position : position + 20000]:
        if char == "{":
            depth += 1
            seen = True
        elif char == "}":
            depth -= 1
            if seen and depth <= 0:
                return line
        elif char == ";" and not seen and depth == 0:
            return line
    return fallback


def _ruby_end(lines: list[str], start_line: int, fallback: int) -> int:
    first = lines[start_line - 1]
    indent = len(first) - len(first.lstrip())
    for index in range(start_line, len(lines)):
        text = lines[index]
        if text.strip() and len(text) - len(text.lstrip()) <= indent:
            if text.strip().startswith("end"):
                return index + 1
            return fallback
    return fallback


def _qualify(symbols: list[Symbol]) -> list[Symbol]:
    containers = [s for s in symbols if s.kind == "class"]
    for symbol in symbols:
        if symbol.kind != "def" or "." in symbol.name:
            continue
        owners = [c for c in containers if c.start < symbol.start and symbol.end <= c.end]
        if owners:
            owner = min(owners, key=lambda c: c.end - c.start)
            symbol.name = f"{owner.name}.{symbol.name}"
            symbol.kind = "method"
    return symbols


def _generic_symbols(source: str, suffix: str) -> tuple[str, list[Symbol], list[str]]:
    patterns = _PATTERNS.get(suffix)
    if not patterns:
        return "", [], []
    lines = source.splitlines()
    found: list[tuple[str, str, int]] = []
    for number, line in enumerate(lines, start=1):
        for pattern, kind in patterns:
            match = pattern.match(line)
            if not match:
                continue
            groups = match.groupdict()
            name = groups.get("name") or groups.get("alt")
            if not name or (suffix in _KEYWORD_FILTERED and name in _NOT_NAMES):
                continue
            if groups.get("recv"):
                name = f"{groups['recv']}.{name}"
                kind_used = "method"
            elif kind == "auto":
                kind_used = "class" if groups.get("kw") in ("class", "interface", "enum") else "def"
            else:
                kind_used = kind
            found.append((name, kind_used, number))
            break

    events = [] if suffix == ".rb" else _structure_events(source)
    symbols: list[Symbol] = []
    for position, (name, kind, start) in enumerate(found):
        next_start = found[position + 1][2] - 1 if position + 1 < len(found) else len(lines)
        fallback = max(start, next_start)
        end = _ruby_end(lines, start, fallback) if suffix == ".rb" else _brace_end(events, start, fallback)
        symbols.append(Symbol(name, kind, start, max(start, end)))
    routes: list[str] = []
    if suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs"):
        for m in _JS_ROUTE_RE.finditer(source):
            routes.append(f"route {m.group(2)}")
    elif suffix in (".java", ".kt"):
        for m in _SPRING_ROUTE_RE.finditer(source):
            routes.append(f"route {m.group(1)}")
    return "", _qualify(symbols), routes


def _joined(items: list[str]) -> str:
    return " ".join(dict.fromkeys(items))[:MAX_DOC_SUMMARY_CHARS]


def _json_keys(source: str) -> list[str]:
    if len(source) > MAX_DOC_JSON_BYTES:
        return []
    try:
        data = json.loads(source)
    except ValueError:
        return []
    keys: list[str] = []
    if isinstance(data, dict):
        for key, value in data.items():
            keys.append(str(key))
            if isinstance(value, dict) and len(value) <= 30:
                keys.extend(str(k) for k in value)
    return keys


def doc_summary(source: str, suffix: str, name: str) -> str:
    lines = source.splitlines()
    items: list[str] = []
    lowered = name.lower()
    if suffix in (".md", ".markdown"):
        items = [m.group(1) for line in lines if (m := _MD_HEADING.match(line))]
    elif suffix == ".rst":
        for index in range(1, len(lines)):
            if lines[index - 1].strip() and _RST_UNDERLINE.match(lines[index]):
                items.append(lines[index - 1].strip())
    elif suffix in (".yaml", ".yml"):
        items = [m.group(2) for line in lines if (m := _YAML_KEY.match(line))]
    elif suffix in (".toml", ".ini", ".cfg"):
        for line in lines:
            if m := _TOML_SECTION.match(line):
                items.append(m.group(1))
            elif m := _TOML_KEY.match(line):
                items.append(m.group(1))
    elif suffix == ".json":
        items = _json_keys(source)
    elif suffix == ".sql":
        items = [m.group(1).strip('"') for m in _SQL_OBJECT.finditer(source)]
    elif lowered == "dockerfile":
        items = [m.group(1) for line in lines if (m := _DOCKER_LINE.match(line))]
    elif lowered == "makefile":
        items = [m.group(1) for line in lines if (m := _MAKE_TARGET.match(line))]
    return _joined(items)


def extract_index_entry(source: str, suffix: str, name: str = "") -> tuple[str, list[Symbol], list[str]]:
    if suffix in DOC_SUFFIXES or name.lower() in DOC_NAMES:
        return doc_summary(source, suffix, name), [], []
    if suffix == ".py":
        return _python_symbols(source)
    return _generic_symbols(source, suffix)


class LocalSourceIndexer:
    def update(
        self, root: Path, config: ProjectConfig, previous: FileIndex | None
    ) -> tuple[FileIndex, bool]:
        ignore_set = set(config.ignore)
        old = previous or {}
        fresh: FileIndex = {}
        changed = previous is None

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                d for d in dirnames if d not in ignore_set and not d.startswith(".")
            )
            rel_dir = Path(dirpath).relative_to(root).as_posix()
            for fname in sorted(filenames):
                if fname in ignore_set:
                    continue
                suffix = Path(fname).suffix.lower()
                lowered_name = fname.lower()
                if lowered_name in _SKIPPED_NAMES or lowered_name.endswith((".min.js", ".min.css")):
                    continue
                if suffix not in _INDEXABLE and lowered_name not in DOC_NAMES:
                    continue
                rel = fname if rel_dir == "." else f"{rel_dir}/{fname}"
                try:
                    stat = os.stat(os.path.join(dirpath, fname))
                except OSError:
                    continue
                if stat.st_size > MAX_FILE_BYTES:
                    continue
                cached = old.get(rel)
                if cached and cached.size == stat.st_size and cached.mtime_ns == stat.st_mtime_ns:
                    fresh[rel] = cached
                    continue
                try:
                    source = Path(dirpath, fname).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                summary, symbols, routes = extract_index_entry(source, suffix, fname)
                fresh[rel] = IndexedFile(
                    path=rel,
                    size=stat.st_size,
                    mtime_ns=stat.st_mtime_ns,
                    summary=summary,
                    symbols=symbols,
                    symbol_tokens=symbol_token_list(symbols),
                    routes=routes,
                )
                changed = True

        if set(fresh) != set(old):
            changed = True
        return fresh, changed
