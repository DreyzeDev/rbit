"""Generates docs/site/tools.md from the tool schemas, so the reference cannot drift from the code.

Run `python scripts/gen_tool_docs.py` after changing a tool; a test fails when the file is stale."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TARGET = ROOT / "docs" / "site" / "tools.md"


def render() -> str:
    from rbit.tools import OPENAI_TOOLS_SCHEMA

    lines = [
        "# Инструменты агента",
        "",
        "Страница создаётся скриптом `scripts/gen_tool_docs.py` из схем инструментов; не правьте её вручную.",
        "",
        f"Всего встроенных инструментов: **{len(OPENAI_TOOLS_SCHEMA)}**. Инструменты MCP и навыки добавляются поверх них.",
        "",
    ]
    for entry in sorted(OPENAI_TOOLS_SCHEMA, key=lambda item: item["function"]["name"]):
        function = entry["function"]
        name = function["name"]
        description = " ".join(str(function.get("description", "")).split())
        lines += [f"## `{name}`", "", description, ""]
        params = (function.get("parameters") or {}).get("properties") or {}
        required = set((function.get("parameters") or {}).get("required") or [])
        if params:
            lines += ["| Параметр | Тип | Обязателен | Описание |", "|---|---|---|---|"]
            for key, spec in params.items():
                kind = spec.get("type", "")
                if "enum" in spec:
                    kind = " \\| ".join(f"`{v}`" for v in spec["enum"])
                else:
                    kind = f"`{kind}`" if kind else ""
                text = " ".join(str(spec.get("description", "")).split()).replace("|", "\\|")
                lines.append(f"| `{key}` | {kind} | {'да' if key in required else ''} | {text} |")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    TARGET.write_text(render(), encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")
