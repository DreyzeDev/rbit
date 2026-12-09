#!/usr/bin/env python3
"""Reproducible measurements of the desktop-facing Core operations on large inputs.

    python scripts/perf_check.py [--files 20000] [--json]

Prints one line per workload (wall time, peak Python memory growth) plus the machine it ran on. It measures; it
asserts nothing, so a slow machine never fails it. The numbers belong to the machine printed in the header.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rbit.ptyterm import TerminalManager  # noqa: E402
from rbit.workapi import WorkspaceApi  # noqa: E402


def rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 if sys.platform != "darwin" else 1024 * 1024)


def build_tree(root: Path, files: int) -> None:
    per_dir = 25
    for i in range(files):
        d = root / f"pkg{i // per_dir // 10}" / f"mod{i // per_dir}"
        if i % per_dir == 0:
            d.mkdir(parents=True, exist_ok=True)
        (d / f"file_{i}.py").write_text(f"x = {i}\n")


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=p", "-c", "user.email=p@p", *args], cwd=root, check=True, capture_output=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", type=int, default=20000)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    results: list[dict[str, object]] = []

    def measure(name: str, fn):  # type: ignore[no-untyped-def]
        """Wall time (tracemalloc off: it slows Python several times over) and the growth of the process's peak RSS."""
        before = rss_mb()
        t0 = time.perf_counter()
        out = fn()
        dt = time.perf_counter() - t0
        results.append({"workload": name, "seconds": round(dt, 3), "peak_rss_growth_mb": round(rss_mb() - before, 1)})
        return out

    root = Path(tempfile.mkdtemp(prefix="rbit-perf-"))
    try:
        measure(f"create {args.files} files", lambda: build_tree(root, args.files))
        git(root, "init", "-q")
        measure("git add + commit", lambda: (git(root, "add", "-A"), git(root, "commit", "-q", "-m", "init")))
        api = WorkspaceApi(root, lambda: {})
        measure("tree: root", lambda: api.dispatch("GET", "/v1/workspace/tree", "path=", None))
        measure("tree: one directory", lambda: api.dispatch("GET", "/v1/workspace/tree", "path=pkg0", None))
        measure("search (name fragment, 20k files)", lambda: api.dispatch("GET", "/v1/workspace/search", "q=file_1999", None))
        measure("git status clean", lambda: api.dispatch("GET", "/v1/git/status", "", None))
        for i in range(0, args.files, 4):  # 25% of the files modified
            p = root / f"pkg{i // 25 // 10}" / f"mod{i // 25}" / f"file_{i}.py"
            p.write_text(f"x = {i + 1}\n")
        st = measure("git status, 25% modified", lambda: api.dispatch("GET", "/v1/git/status", "", None))
        files = st[1]["files"]
        results.append({"workload": "git status returned", "files": len(files), "truncated": st[1].get("truncated")})
        big = root / "big.txt"
        big.write_text("".join(f"line {i} of a large file\n" for i in range(200000)))
        git(root, "add", "big.txt")
        git(root, "commit", "-q", "-m", "big")
        big.write_text("".join(f"line {i} of a changed large file\n" for i in range(200000)))
        d = measure("git diff sides, 200k-line file", lambda: api.dispatch("GET", "/v1/git/diff", "path=big.txt", None))
        results.append({"workload": "git diff sides returned", "status": d[0], "unsupported": (d[1].get("modified") or {}).get("unsupported") if isinstance(d[1], dict) else None})
        mgr = TerminalManager(root)
        if os.name == "posix":
            term = mgr.create({"shell_sandbox": "off"})
            t0 = time.perf_counter()
            term.write(b"yes 0123456789abcdef | head -c 50000000; echo DONE-$((1+1))\n")
            offset, got, seen = 0, 0, False
            while time.perf_counter() - t0 < 120 and not seen:
                data, offset, _code = term.read(offset, 1.0)
                got += len(data)
                seen = b"DONE-2" in data
            results.append({"workload": "terminal: 50 MB of output", "seconds": round(time.perf_counter() - t0, 2),
                            "client_bytes_read": got, "kept_scrollback_bytes": term._size, "finished": seen})
            mgr.close_all()
        results.append({"workload": "process peak RSS (MB)", "value": round(rss_mb(), 1)})
    finally:
        shutil.rmtree(root, ignore_errors=True)
    header = {"os": platform.platform(), "arch": platform.machine(), "python": platform.python_version(), "cpus": os.cpu_count()}
    if args.json:
        print(json.dumps({"machine": header, "results": results}, indent=2))
    else:
        print("machine:", header)
        for r in results:
            print(r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
