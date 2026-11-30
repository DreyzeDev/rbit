"""Turns `python -m cProfile -s <sort> script.py` output into a short hot-spot report."""

from __future__ import annotations

import re

_HEADER_RE = re.compile(r"^\s*ncalls\s+tottime\s+percall\s+cumtime\s+percall\s+filename:lineno\(function\)", re.M)
_TOTAL_RE = re.compile(r"(\d+) function calls(?: \((\d+) primitive calls\))? in ([\d.]+) seconds")
_ROW_RE = re.compile(r"^\s*(\S+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+(.+?)\s*$")


def parse_cprofile(output: str, top: int = 15) -> dict[str, object]:
    """{program_output, total_seconds, calls, rows:[{ncalls,tottime,cumtime,where}]}; empty rows when the
    output holds no profile table (the script crashed before the report)."""
    header = _HEADER_RE.search(output)
    if header is None:
        return {"program_output": output, "total_seconds": None, "calls": None, "rows": []}
    program_output = output[: header.start()]
    total = None
    calls = None
    found = list(_TOTAL_RE.finditer(program_output))
    if found:
        last = found[-1]
        total, calls = float(last.group(3)), int(last.group(1))
        program_output = program_output[: last.start()]
    rows = []
    for line in output[header.end():].splitlines():
        m = _ROW_RE.match(line)
        if not m:
            continue
        rows.append({"ncalls": m.group(1), "tottime": float(m.group(2)), "cumtime": float(m.group(4)), "where": m.group(6)})
        if len(rows) >= max(1, top):
            break
    return {"program_output": program_output.strip(), "total_seconds": total, "calls": calls, "rows": rows}


def format_profile(parsed: dict[str, object], sort: str) -> str:
    rows = parsed["rows"]
    assert isinstance(rows, list)
    if not rows:
        return "No profile table in the output (the script may have crashed or exited before the report)."
    head = f"{parsed['calls']} calls in {parsed['total_seconds']}s, sorted by {sort}"
    lines = [head, f"{'cumtime':>9} {'tottime':>9} {'ncalls':>10}  where"]
    for r in rows:
        lines.append(f"{r['cumtime']:>9.3f} {r['tottime']:>9.3f} {r['ncalls']:>10}  {r['where']}")
    return "\n".join(lines)
