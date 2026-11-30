"""A ranked map of the repository: which files matter most and what each one defines.

Files are ranked by how many other files import them (an import-graph in-degree, the cheap cousin of
PageRank), so the map starts with the modules a change is most likely to touch. Python is parsed with
`ast`; JS/TS with a few regular expressions. Anything unreadable is simply left out."""

from __future__ import annotations

import ast
import posixpath
import re
from collections.abc import Callable

MAX_FILE_BYTES = 200_000
_JS_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
_JS_IMPORT_RE = re.compile(r"""(?:import\s[^'"]*?from\s*|import\s*\(?\s*|require\(\s*)['"](\.{1,2}/[^'"]+)['"]""")
_JS_EXPORT_RE = re.compile(
    r"^export\s+(?:default\s+)?(?:async\s+)?(?:function\*?|class|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)", re.M
)


def _py_module_keys(path: str) -> list[str]:
    """Dotted names under which `path` can be imported: `pkg/mod.py` -> `pkg.mod`, `mod`."""
    stem = path[:-3] if path.endswith(".py") else path
    if stem.endswith("/__init__"):
        stem = stem[: -len("/__init__")]
    parts = [p for p in stem.split("/") if p]
    return [".".join(parts[i:]) for i in range(len(parts))] if parts else []


def _py_info(text: str) -> tuple[list[str], list[str]]:
    """(definitions, imported module names) of a Python source."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return [], []
    defs: list[str] = []
    imports: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_")]
            defs.append(f"class {node.name}" + (f"({', '.join(methods[:4])}{', …' if len(methods) > 4 else ''})" if methods else ""))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            defs.append(f"def {node.name}")
    for item in ast.walk(tree):
        if isinstance(item, ast.Import):
            imports.extend(alias.name for alias in item.names)
        elif isinstance(item, ast.ImportFrom):
            base = ("." * item.level) + (item.module or "")
            imports.append(base)
            imports.extend(f"{base}.{alias.name}".lstrip(".") if item.module else alias.name for alias in item.names)
    return defs, imports


def import_graph(files: list[str], read: Callable[[str], str | None]) -> tuple[dict[str, list[str]], set[tuple[str, str]]]:
    """(definitions per file, edges `(importer, imported)` between files of the repository)."""
    py_keys: dict[str, str] = {}
    for f in files:
        if f.endswith(".py"):
            for key in _py_module_keys(f):
                py_keys.setdefault(key, f)
    file_set = set(files)
    defs_by_file: dict[str, list[str]] = {}
    edges: set[tuple[str, str]] = set()

    def link(src: str, dst: str | None) -> None:
        if dst and dst != src:
            edges.add((src, dst))

    for f in files:
        if not f.endswith(".py") and not f.endswith(_JS_EXT):
            continue
        text = read(f)
        if not text:
            continue
        targets: set[str] = set()
        if f.endswith(".py"):
            defs, imports = _py_info(text)
            defs_by_file[f] = defs
            pkg_dir = posixpath.dirname(f)
            for name in imports:
                if name.startswith("."):  # relative import: resolve against the importing file's package
                    dots = len(name) - len(name.lstrip("."))
                    base = pkg_dir
                    for _ in range(dots - 1):
                        base = posixpath.dirname(base)
                    rel = name.lstrip(".").replace(".", "/")
                    for cand in (f"{base}/{rel}.py", f"{base}/{rel}/__init__.py"):
                        if cand.lstrip("/") in file_set:
                            targets.add(cand.lstrip("/"))
                            break
                else:
                    hit = py_keys.get(name)
                    # a bare `import types` must not point at some local types.py: one-word names only
                    # count for top-level files
                    if hit and ("." in name or "/" not in hit):
                        targets.add(hit)
        else:
            defs_by_file[f] = [f"export {m}" for m in _JS_EXPORT_RE.findall(text)[:8]]
            for spec in _JS_IMPORT_RE.findall(text):
                base = posixpath.normpath(posixpath.join(posixpath.dirname(f), spec))
                for ext in (".js", ".jsx", ".mjs", ".cjs"):  # TS writes `./x.js` for `x.ts`
                    if base.endswith(ext):
                        base = base[: -len(ext)]
                        break
                for cand in (base, *(base + ext for ext in _JS_EXT), *(f"{base}/index{ext}" for ext in _JS_EXT)):
                    if cand in file_set:
                        targets.add(cand)
                        break
        for dst in targets:
            link(f, dst)
    return defs_by_file, edges


def build_repo_map(
    files: list[str],
    read: Callable[[str], str | None],
    *,
    budget_chars: int = 4000,
    prefix: str = "",
) -> str:
    """Returns the map text, highest-ranked files first, within `budget_chars`."""
    defs_by_file, edges = import_graph(files, read)
    in_degree: dict[str, int] = {}
    for _src, dst in edges:
        in_degree[dst] = in_degree.get(dst, 0) + 1

    def score(f: str) -> tuple[int, int, str]:
        is_test = f.startswith("tests/") or "/tests/" in f or "/test_" in f or posixpath.basename(f).startswith("test_")
        return (-(in_degree.get(f, 0)) + (1000 if is_test else 0), -len(defs_by_file.get(f, [])), f)

    ranked = sorted((f for f in defs_by_file if f.startswith(prefix)), key=score)
    lines: list[str] = []
    used = 0
    for f in ranked:
        defs = defs_by_file[f]
        if not defs and not in_degree.get(f):
            continue
        head = f"{f} (imported by {in_degree[f]})" if in_degree.get(f) else f
        line = head + (": " + ", ".join(defs[:10]) + (", …" if len(defs) > 10 else "") if defs else "")
        line = line[:300]
        if used + len(line) + 1 > budget_chars:
            lines.append(f"... {len(ranked) - len(lines)} more file(s); narrow `path` to see them.")
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines) if lines else "(no source files with definitions found)"
