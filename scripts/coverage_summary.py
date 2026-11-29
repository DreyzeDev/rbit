"""Prints a Markdown table of the least-covered modules from a coverage.xml (for the CI job summary)."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET


def summarize(path: str, limit: int = 15) -> str:
    root = ET.parse(path).getroot()
    rows: list[tuple[float, str, int]] = []
    for cls in root.iter("class"):
        lines = cls.findall("./lines/line")
        if not lines:
            continue
        covered = sum(1 for line in lines if int(line.get("hits", "0")) > 0)
        rows.append((covered / len(lines), cls.get("filename", "?"), len(lines)))
    total = float(root.get("line-rate", "0"))
    out = [f"### Coverage: {total:.1%} of lines", "", "| Module | Coverage | Lines |", "|---|---|---|"]
    for rate, name, count in sorted(rows)[:limit]:
        out.append(f"| `{name}` | {rate:.0%} | {count} |")
    return "\n".join(out)


if __name__ == "__main__":
    print(summarize(sys.argv[1] if len(sys.argv) > 1 else "coverage.xml"))
