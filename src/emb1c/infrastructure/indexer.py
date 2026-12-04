from __future__ import annotations

import ast
import os
import re
from pathlib import Path

from emb1c.domain.entities import ProjectConfig
from emb1c.domain.search import FileIndex, IndexedFile, Symbol, symbol_token_list
from emb1c.infrastructure.code_scanner import _EXT_STACK

MAX_FILE_BYTES = 1_000_000
MAX_SUMMARY_CHARS = 300
_INDEXABLE = frozenset(_EXT_STACK)

_JS_TS_NAME_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:(?:function\*?|class|interface|type|enum)\s+(?P<a>\w+)"
    r"|(?:const|let)\s+(?P<b>\w+)\s*=\s*(?:async\s*)?\([^)]*\)\s*(?::[^=]+)?=>)"
)


def _first_line(doc: str | None) -> str:
    if not doc:
        return ""
    stripped = doc.strip()
    return stripped.splitlines()[0][:120] if stripped else ""


def _python_symbols(source: str) -> tuple[str, list[Symbol]]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return "", []

    docs: list[str] = [_first_line(ast.get_docstring(tree))]
    symbols: list[Symbol] = []

    def start_of(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> int:
        decorators = [d.lineno for d in node.decorator_list]
        return min([node.lineno, *decorators])

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(Symbol(node.name, "def", start_of(node), node.end_lineno or node.lineno))
            docs.append(_first_line(ast.get_docstring(node)))
        elif isinstance(node, ast.ClassDef):
            symbols.append(
                Symbol(node.name, "class", start_of(node), node.end_lineno or node.lineno)
            )
            docs.append(_first_line(ast.get_docstring(node)))
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append(
                        Symbol(
                            f"{node.name}.{item.name}",
                            "method",
                            start_of(item),
                            item.end_lineno or item.lineno,
                        )
                    )
    return " ".join(d for d in docs if d)[:MAX_SUMMARY_CHARS], symbols


def _js_ts_symbols(source: str) -> tuple[str, list[Symbol]]:
    lines = source.splitlines()
    found: list[tuple[str, int]] = []
    for number, line in enumerate(lines, start=1):
        match = _JS_TS_NAME_RE.match(line)
        if match:
            found.append((match.group("a") or match.group("b"), number))
    symbols: list[Symbol] = []
    for position, (name, start) in enumerate(found):
        end = found[position + 1][1] - 1 if position + 1 < len(found) else len(lines)
        symbols.append(Symbol(name, "def", start, max(start, end)))
    return "", symbols


def extract_index_entry(source: str, suffix: str) -> tuple[str, list[Symbol]]:
    if suffix == ".py":
        return _python_symbols(source)
    if suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs"):
        return _js_ts_symbols(source)
    return "", []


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
                if suffix not in _INDEXABLE:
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
                summary, symbols = extract_index_entry(source, suffix)
                fresh[rel] = IndexedFile(
                    path=rel,
                    size=stat.st_size,
                    mtime_ns=stat.st_mtime_ns,
                    summary=summary,
                    symbols=symbols,
                    symbol_tokens=symbol_token_list(symbols),
                )
                changed = True

        if set(fresh) != set(old):
            changed = True
        return fresh, changed
