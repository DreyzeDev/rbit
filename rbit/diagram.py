"""Mermaid helpers: an import-graph generator and a syntax sanity check.

The generator draws what the code *does* import (from `repomap.import_graph`), so an architecture
diagram in a chat or a README is derived from the repository instead of from the model's memory."""

from __future__ import annotations

import posixpath
import re

_KINDS = (
    "flowchart", "graph", "sequenceDiagram", "classDiagram", "stateDiagram", "stateDiagram-v2", "erDiagram",
    "journey", "gantt", "pie", "mindmap", "timeline", "gitGraph", "quadrantChart", "requirementDiagram", "C4Context",
)
_ID_RE = re.compile(r"[^A-Za-z0-9_]")


def _label(text: str) -> str:
    return text.replace('"', "'")


def _node_id(path: str) -> str:
    return "n_" + _ID_RE.sub("_", path)


def imports_to_mermaid(edges: set[tuple[str, str]], *, prefix: str = "", max_nodes: int = 40, group_dirs: bool = True) -> str:
    """A `flowchart LR` of file-level imports under `prefix`; the busiest files are kept when there are more
    than `max_nodes`, and files are grouped into one subgraph per directory."""
    inside = {(a, b) for a, b in edges if a.startswith(prefix) and b.startswith(prefix)}
    degree: dict[str, int] = {}
    for a, b in inside:
        degree[a] = degree.get(a, 0) + 1
        degree[b] = degree.get(b, 0) + 1
    keep = sorted(degree, key=lambda n: (-degree[n], n))[: max(2, max_nodes)]
    keep_set = set(keep)
    shown = sorted((a, b) for a, b in inside if a in keep_set and b in keep_set)
    if not shown:
        return "flowchart LR\n  empty[\"no imports between source files found\"]"
    lines = ["flowchart LR"]
    nodes = sorted({n for edge in shown for n in edge})
    if group_dirs:
        by_dir: dict[str, list[str]] = {}
        for n in nodes:
            by_dir.setdefault(posixpath.dirname(n), []).append(n)
        for d, members in sorted(by_dir.items()):
            if d:
                lines.append(f'  subgraph {_node_id(d)}["{_label(d)}/"]')
            for n in members:
                lines.append(f'    {_node_id(n)}["{_label(posixpath.basename(n))}"]')
            if d:
                lines.append("  end")
    else:
        lines.extend(f'  {_node_id(n)}["{_label(n)}"]' for n in nodes)
    lines.extend(f"  {_node_id(a)} --> {_node_id(b)}" for a, b in shown)
    omitted = len(degree) - len(keep)
    if omitted > 0:
        lines.append(f"  %% {omitted} less connected file(s) omitted")
    return "\n".join(lines)


def check_mermaid(source: str) -> list[str]:
    """Cheap problems a renderer would reject: no/unknown diagram type, unbalanced brackets or quotes.
    An empty list does not prove the diagram renders; it catches the common model slips."""
    text = source.strip()
    if text.startswith("```"):
        return ["remove the code fence: pass the bare Mermaid source"]
    body = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("%%")]
    if not body:
        return ["empty diagram"]
    first = body[0].strip().split()[0].rstrip(";")
    if first not in _KINDS and not first.startswith("---"):
        return [f"unknown diagram type {first!r}; start with one of: flowchart, sequenceDiagram, classDiagram, erDiagram, ..."]
    problems: list[str] = []
    for i, ln in enumerate(body, 1):
        if ln.count('"') % 2:
            problems.append(f"line {i}: unbalanced double quote: {ln.strip()[:60]}")
        for open_, close in (("[", "]"), ("(", ")"), ("{", "}")):
            if ln.count(open_) != ln.count(close) and first in ("flowchart", "graph"):
                problems.append(f"line {i}: unbalanced {open_}{close}: {ln.strip()[:60]}")
                break
    if first in ("flowchart", "graph"):
        subgraphs = sum(1 for ln in body if ln.strip().startswith("subgraph"))
        ends = sum(1 for ln in body if ln.strip() == "end")
        if subgraphs != ends:
            problems.append(f"{subgraphs} `subgraph` but {ends} `end`")
    return problems[:8]
