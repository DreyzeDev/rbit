"""Turns the output of a test runner into a small structure (pytest, jest/vitest, go test, cargo test).

The agent used to get a wall of text and had to find the failures itself; `parse_test_output` gives
counts plus one entry per failing test so the model (and the TUI) can act on them directly.
"""

from __future__ import annotations

import json
import re
from typing import Any

MAX_FAILURES = 50
MAX_MESSAGE = 400

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def detect_runner(command: str, output: str = "") -> str:
    """Names the runner from the command line, falling back to the shape of the output."""
    cmd = f" {command.lower()} "
    for key, name in (
        ("pytest", "pytest"), ("py.test", "pytest"), ("vitest", "jest"), ("jest", "jest"),
        (" cargo test", "cargo"), (" cargo nextest", "cargo"), (" go test", "go"), ("npm test", "jest"),
    ):
        if key in cmd:
            return name
    if "=== test session starts" in output or re.search(r"\d+ (passed|failed)", output) and " in " in output:
        return "pytest"
    if "test result:" in output and "running " in output:
        return "cargo"
    if re.search(r"^(--- FAIL|--- PASS|ok\s|FAIL\s)", output, re.M):
        return "go"
    if "Tests:" in output and "Test Suites:" in output:
        return "jest"
    return "unknown"


def _clip(text: str) -> str:
    text = text.strip()
    return text if len(text) <= MAX_MESSAGE else text[: MAX_MESSAGE - 1] + "…"


def _parse_pytest(out: str) -> dict[str, Any]:
    res: dict[str, Any] = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "failures": []}
    summary = ""
    for line in out.splitlines():
        if re.search(r"\b(passed|failed|error|errors|skipped|deselected|xfailed|xpassed)\b", line) and re.search(r"\d+ \w+", line) \
                and (line.startswith("=") or " in " in line):
            summary = line
    for count, word in re.findall(r"(\d+) (passed|failed|errors?|skipped)", summary):
        key = "errors" if word.startswith("error") else word
        res[key] = int(count)
    failures: list[dict[str, Any]] = []
    for m in re.finditer(r"^(FAILED|ERROR) (\S+?)(?: - (.*))?$", out, re.M):
        node = m.group(2)
        file_, _, name = node.partition("::")
        failures.append({"name": name or node, "file": file_, "line": None, "message": _clip(m.group(3) or "")})
    # "path.py:42: AssertionError" lines locate the failing line for the matching test.
    locs = re.findall(r"^(\S+\.py):(\d+): (?:\w+)", out, re.M)
    for f in failures:
        for path, line in locs:
            if f["file"] and path.endswith(f["file"].split("/")[-1]):
                f["line"] = int(line)
                break
    res["failures"] = failures
    return res


def _parse_jest(out: str) -> dict[str, Any]:
    res: dict[str, Any] = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "failures": []}
    m = re.search(r"^Tests:\s+(.*)$", out, re.M)
    if m:
        for count, word in re.findall(r"(\d+) (passed|failed|skipped|todo)", m.group(1)):
            res["skipped" if word == "todo" else word] += int(count)
    for fm in re.finditer(r"^\s*●\s+(.+?)\s*$", out, re.M):
        name = fm.group(1)
        if "Console" in name:
            continue
        tail = out[fm.end(): fm.end() + 600]
        loc = re.search(r"\(?([\w./-]+\.[jt]sx?):(\d+):\d+\)?", tail)
        msg = re.search(r"(expect\(.*|Error:.*|TypeError:.*)", tail)
        res["failures"].append({
            "name": name, "file": loc.group(1) if loc else "", "line": int(loc.group(2)) if loc else None,
            "message": _clip(msg.group(1) if msg else ""),
        })
    return res


def _parse_go(out: str) -> dict[str, Any]:
    res: dict[str, Any] = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "failures": []}
    events = []
    for line in out.splitlines():
        if line.startswith("{"):
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    if events:  # `go test -json`
        for ev in events:
            if ev.get("Test") and ev.get("Action") in ("pass", "fail", "skip"):
                key = {"pass": "passed", "fail": "failed", "skip": "skipped"}[ev["Action"]]
                res[key] += 1
                if key == "failed":
                    res["failures"].append({"name": ev["Test"], "file": ev.get("Package", ""), "line": None, "message": ""})
        return res
    for m in re.finditer(r"^\s*--- (PASS|FAIL|SKIP): (\S+)", out, re.M):
        key = {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped"}[m.group(1)]
        res[key] += 1
        if key == "failed":
            res["failures"].append({"name": m.group(2), "file": "", "line": None, "message": ""})
    for f in res["failures"]:
        loc = re.search(r"^\s+([\w./-]+\.go):(\d+): (.*)$", out[out.find(f["name"]):], re.M)
        if loc:
            f["file"], f["line"], f["message"] = loc.group(1), int(loc.group(2)), _clip(loc.group(3))
    if "[build failed]" in out or re.search(r"^# \S+", out, re.M) and not res["failed"] and not res["passed"]:
        res["errors"] = 1
    return res


def _parse_cargo(out: str) -> dict[str, Any]:
    res: dict[str, Any] = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "failures": []}
    for m in re.finditer(r"test result: \w+\. (\d+) passed; (\d+) failed; (\d+) ignored", out):
        res["passed"] += int(m.group(1))
        res["failed"] += int(m.group(2))
        res["skipped"] += int(m.group(3))
    for m in re.finditer(r"^test (\S+) \.\.\. FAILED$", out, re.M):
        name = m.group(1)
        pm = re.search(r"thread '%s' panicked at ([^\n:]+):(\d+):\d+:\n([^\n]*)" % re.escape(name), out)
        res["failures"].append({
            "name": name, "file": pm.group(1) if pm else "", "line": int(pm.group(2)) if pm else None,
            "message": _clip(pm.group(3)) if pm else "",
        })
    if "error: could not compile" in out or re.search(r"^error(\[E\d+\])?:", out, re.M) and not res["passed"]:
        res["errors"] = 1
    return res


_PARSERS = {"pytest": _parse_pytest, "jest": _parse_jest, "go": _parse_go, "cargo": _parse_cargo}


def parse_test_output(output: str, command: str = "", runner: str = "") -> dict[str, Any]:
    """Returns {runner, passed, failed, skipped, errors, failures:[{name,file,line,message}], truncated}.

    Never raises: an unknown runner or unparsable output gives zero counts with `runner: "unknown"`.
    """
    text = _ANSI_RE.sub("", output or "")
    name = runner or detect_runner(command, text)
    parser = _PARSERS.get(name)
    if parser is None:
        return {"runner": "unknown", "passed": 0, "failed": 0, "skipped": 0, "errors": 0, "failures": [], "truncated": False}
    try:
        res = parser(text)
    except Exception:  # noqa: BLE001 - a parser bug must not hide the raw output from the model
        res = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "failures": []}
    failures = res["failures"]
    res["truncated"] = len(failures) > MAX_FAILURES
    res["failures"] = failures[:MAX_FAILURES]
    res["runner"] = name
    return res


def format_summary(parsed: dict[str, Any]) -> str:
    """One line for the tool summary: `pytest: 12 passed, 2 failed, 1 skipped`."""
    parts = [f"{parsed[k]} {k}" for k in ("passed", "failed", "errors", "skipped") if parsed.get(k)]
    return f"{parsed['runner']}: " + (", ".join(parts) if parts else "no results parsed")


def format_report(parsed: dict[str, Any]) -> str:
    """A compact failure list the model can act on without re-reading the whole log."""
    lines = [format_summary(parsed)]
    for f in parsed["failures"]:
        where = f["file"] + (f":{f['line']}" if f.get("line") else "")
        lines.append(f"- FAIL {f['name']}" + (f" ({where})" if where else "") + (f": {f['message']}" if f["message"] else ""))
    if parsed.get("truncated"):
        lines.append(f"... more than {MAX_FAILURES} failures, the rest are in the raw output below.")
    return "\n".join(lines)
