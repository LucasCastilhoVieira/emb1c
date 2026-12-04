from __future__ import annotations

import ast
import heapq
import os
import re
from collections import Counter
from pathlib import Path

from emb1c.domain.entities import DirSummary, ProjectConfig, ScanReport

_STACK_MANIFESTS = {
    "pyproject.toml": "Python",
    "requirements.txt": "Python",
    "package.json": "Node/JS-TS",
    "tsconfig.json": "TypeScript",
    "Cargo.toml": "Rust",
    "go.mod": "Go",
    "Dockerfile": "Docker",
}

_EXT_STACK = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".rs": "Rust",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
    ".cs": "C#",
    ".rb": "Ruby",
    ".php": "PHP",
    ".swift": "Swift",
    ".c": "C/C++",
    ".cpp": "C/C++",
    ".h": "C/C++",
    ".cc": "C/C++",
    ".cxx": "C/C++",
    ".hpp": "C/C++",
    ".hh": "C/C++",
}

_JS_TS_SIG_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:(?:function|class|interface|type|enum)\s+\w+.*|(?:const|let)\s+\w+\s*=\s*(?:async\s*)?\([^)]*\)\s*(?::[^=]+)?=>)"
)


def _format_func_signature(node: ast.FunctionDef | ast.AsyncFunctionDef, indent: str = "") -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    args_str = ast.unparse(node.args)
    ret = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    sig = f"{indent}{prefix} {node.name}({args_str}){ret}:"

    doc = ast.get_docstring(node)
    if doc:
        first_line = doc.strip().splitlines()[0][:100]
        return f"{sig}  # {first_line}"
    return sig


def extract_python_skeleton(source: str) -> str:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return "\n".join(source.splitlines()[:20])

    lines: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lines.append(_format_func_signature(node))
        elif isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            header = f"class {node.name}({bases}):" if bases else f"class {node.name}:"
            doc = ast.get_docstring(node)
            if doc:
                header += f"  # {doc.strip().splitlines()[0][:100]}"
            lines.append(header)
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    lines.append(_format_func_signature(item, indent="  "))
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    lines.append(f"  {item.target.id}: {ast.unparse(item.annotation)}")

    return "\n".join(lines) if lines else "\n".join(source.splitlines()[:15])


def extract_js_ts_skeleton(source: str) -> str:
    lines: list[str] = []
    for raw_line in source.splitlines():
        if _JS_TS_SIG_RE.match(raw_line):
            lines.append(raw_line.strip().rstrip("{").strip())
    return "\n".join(lines) if lines else "\n".join(source.splitlines()[:15])


class LocalCodeScanner:
    def extract_skeleton(self, file_path: Path) -> str:
        if not file_path.is_file():
            return f"# file does not exist yet: {file_path.name}"

        source = file_path.read_text(encoding="utf-8", errors="replace")
        suffix = file_path.suffix.lower()

        if suffix == ".py":
            return extract_python_skeleton(source)
        if suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs"):
            return extract_js_ts_skeleton(source)
        if suffix == ".md":
            headings = [ln.strip() for ln in source.splitlines() if ln.strip().startswith("#")]
            return "\n".join(headings[:25]) if headings else "\n".join(source.splitlines()[:15])

        return "\n".join(source.splitlines()[:20])

    def scan(self, root: Path, config: ProjectConfig, max_files: int = 60) -> ScanReport:
        ignore_set = set(config.ignore)
        nodes = _walk_tree(root, ignore_set)
        top = nodes[""]

        detected_stack: list[str] = []
        for manifest, label in _STACK_MANIFESTS.items():
            if (root / manifest).exists() and label not in detected_stack:
                detected_stack.append(label)
        for label in _stack_from_extensions(top.ext, top.total):
            if label not in detected_stack:
                detected_stack.append(label)

        files, directories = _select_entries(nodes, max(1, max_files))

        return ScanReport(
            root=str(root),
            stack=detected_stack or ["Generic"],
            total_files=top.total,
            shown_files=len(files),
            truncated=bool(directories),
            by_extension=dict(top.ext.most_common(10)),
            files=files,
            directories=directories,
        )


class _Node:
    def __init__(self, path: str) -> None:
        self.path = path
        self.files: list[str] = []
        self.children: list[str] = []
        self.total = 0
        self.ext: Counter[str] = Counter()


def _join(parent: str, name: str) -> str:
    return f"{parent}/{name}" if parent else name


def _walk_tree(root: Path, ignore_set: set[str]) -> dict[str, _Node]:
    nodes: dict[str, _Node] = {}
    order: list[str] = []

    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root).as_posix()
        rel = "" if rel == "." else rel
        dirnames[:] = sorted(d for d in dirnames if d not in ignore_set and not d.startswith("."))
        node = _Node(rel)
        node.children = [_join(rel, d) for d in dirnames]
        for fname in sorted(filenames):
            if fname in ignore_set:
                continue
            node.files.append(_join(rel, fname))
            node.ext[Path(fname).suffix.lower() or "(no-ext)"] += 1
        node.total = len(node.files)
        nodes[rel] = node
        order.append(rel)

    for rel in reversed(order):
        node = nodes[rel]
        for child_path in node.children:
            child = nodes[child_path]
            node.total += child.total
            node.ext.update(child.ext)
    return nodes


def _select_entries(
    nodes: dict[str, _Node], budget: int
) -> tuple[list[str], list[DirSummary]]:
    root = nodes[""]
    expanded: set[str] = {""}
    hidden: dict[str, list[str]] = {}
    count = len(root.files) + sum(1 for c in root.children if nodes[c].total)
    heap: list[tuple[int, str]] = [
        (-nodes[c].total, c) for c in root.children if nodes[c].total
    ]
    heapq.heapify(heap)

    while heap:
        _, path = heapq.heappop(heap)
        node = nodes[path]
        live = sorted(
            (c for c in node.children if nodes[c].total),
            key=lambda c: (-nodes[c].total, c),
        )
        room = budget - (count - 1)
        if len(node.files) + len(live) <= room:
            kept = live
        elif len(live) > 1 and len(node.files) + 2 <= room:
            shown = room - len(node.files) - 1
            kept = live[:shown]
            hidden[path] = live[shown:]
        else:
            continue
        count = count - 1 + len(node.files) + len(kept) + (1 if path in hidden else 0)
        expanded.add(path)
        for child_path in kept:
            heapq.heappush(heap, (-nodes[child_path].total, child_path))

    files: list[str] = []
    directories: list[DirSummary] = []
    for path in expanded:
        node = nodes[path]
        files.extend(node.files)
        skipped = set(hidden.get(path, []))
        for child_path in node.children:
            child = nodes[child_path]
            if child_path in expanded or child_path in skipped or not child.total:
                continue
            directories.append(
                DirSummary(
                    path=f"{child_path}/",
                    files=child.total,
                    by_extension=dict(child.ext.most_common(3)),
                )
            )
        if skipped:
            agg_ext: Counter[str] = Counter()
            for child_path in skipped:
                agg_ext.update(nodes[child_path].ext)
            directories.append(
                DirSummary(
                    path=f"{path}/" if path else "./",
                    files=sum(nodes[c].total for c in skipped),
                    dirs=len(skipped),
                    more=True,
                    by_extension=dict(agg_ext.most_common(3)),
                )
            )
    return sorted(files), sorted(directories, key=lambda d: (d.path, d.more))


def _stack_from_extensions(ext: Counter[str], total: int) -> list[str]:
    if total <= 0:
        return []
    by_label: Counter[str] = Counter()
    for extension, count in ext.items():
        label = _EXT_STACK.get(extension)
        if label:
            by_label[label] += count
    return [
        label
        for label, count in by_label.most_common()
        if count >= 3 and count / total >= 0.1
    ]
