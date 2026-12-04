from __future__ import annotations

import ast
import os
import re
from collections import Counter
from pathlib import Path

from emb1c.domain.entities import ProjectConfig, ScanReport

_STACK_MANIFESTS = {
    "pyproject.toml": "Python",
    "requirements.txt": "Python",
    "package.json": "Node/JS-TS",
    "tsconfig.json": "TypeScript",
    "Cargo.toml": "Rust",
    "go.mod": "Go",
    "Dockerfile": "Docker",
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

    def scan(self, root: Path, config: ProjectConfig, max_files: int = 200) -> ScanReport:
        ignore_set = set(config.ignore)
        detected_stack: list[str] = []
        for manifest, label in _STACK_MANIFESTS.items():
            if (root / manifest).exists() and label not in detected_stack:
                detected_stack.append(label)

        files: list[str] = []
        ext_counter: Counter[str] = Counter()
        truncated = False

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                d for d in dirnames if d not in ignore_set and not d.startswith(".")
            )
            rel_dir = Path(dirpath).relative_to(root)

            for fname in sorted(filenames):
                if fname in ignore_set:
                    continue
                rel_path = (rel_dir / fname).as_posix() if str(rel_dir) != "." else fname
                ext = Path(fname).suffix.lower() or "(no-ext)"
                ext_counter[ext] += 1
                if len(files) < max_files:
                    files.append(rel_path)
                else:
                    truncated = True

        return ScanReport(
            root=str(root),
            stack=detected_stack or ["Generic"],
            total_files=sum(ext_counter.values()),
            shown_files=len(files),
            truncated=truncated,
            by_extension=dict(ext_counter.most_common(10)),
            files=files,
        )
