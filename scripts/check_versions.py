"""Fails when the package version differs between pyproject.toml, rbit/__init__.py and desktop/package.json
(and, for a tag build, the tag). Run by CI and by the release workflow."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def versions() -> dict[str, str]:
    found: dict[str, str] = {}
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M)
    found["pyproject.toml"] = match.group(1) if match else "?"
    init = (ROOT / "rbit" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', init)
    found["rbit/__init__.py"] = match.group(1) if match else "?"
    package = ROOT / "desktop" / "package.json"
    if package.exists():
        found["desktop/package.json"] = str(json.loads(package.read_text(encoding="utf-8")).get("version", "?"))
    return found


def main(argv: list[str]) -> int:
    found = versions()
    tag = argv[1].removeprefix("v") if len(argv) > 1 and argv[1] else ""
    if tag:
        found["tag"] = tag
    if len(set(found.values())) > 1:
        print("Version mismatch:", ", ".join(f"{name}={value}" for name, value in found.items()))
        return 1
    print("Versions agree:", next(iter(found.values())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
