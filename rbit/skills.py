"""Skill discovery for `/skill` and the model-callable `skill` tool.

Project skills live in `.rbit/skills/<name>.md`, `.rbit/skills/<name>/SKILL.md`
(opencode style) and global skills in `~/.config/rbit/skills`.  Markdown may start
with a simple `key: value` frontmatter block (description, mode, attach).
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

MAX_SKILL_CHARS = 60_000
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    meta: dict[str, str] = {}
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    if len(lines) < 2 or lines[0].strip() != "---":  # exactly `---`, not `----` or `---foo`
        return meta, text
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        return meta, text
    last_key = ""
    block_keys: set[str] = set()  # keys whose value is a YAML block scalar (`>` / `|`)
    for line in lines[1:end]:
        if line[:1] in (" ", "\t"):  # indented: a continuation of the previous value, never a new key
            if last_key and line.strip() and last_key in block_keys and not line.strip().startswith("- "):
                meta[last_key] = (meta[last_key] + " " + line.strip()).strip()
            continue
        if ":" not in line:
            if line.strip():
                last_key = ""  # a comment / list item ends the value an indented line could continue
            continue
        key, value = line.split(":", 1)
        value = value.strip()
        last_key = key.strip().lower()
        if value in (">", "|", ">-", "|-", ">+", "|+"):  # YAML block scalar: the text follows, indented
            value = ""
            block_keys.add(last_key)
        meta[last_key] = value.strip("\"'")
    body = "\n".join(lines[end + 1 :]).strip("\n")
    return meta, body


def _read_skill(path: Path, *, source: str = "project") -> dict[str, str] | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if len(text) > MAX_SKILL_CHARS:
        text = text[:MAX_SKILL_CHARS] + "\n... (truncated)"
    meta, body = _parse_frontmatter(text)
    name = meta.get("name") or (path.parent.name if path.name.lower() == "skill.md" else path.stem)
    return {
        "description": meta.get("description", ""),
        "mode": meta.get("mode", ""),
        "attach": meta.get("attach", ""),
        "category": meta.get("category", "general").lower() or "general",
        "tags": meta.get("tags", ""),
        "source": source,
        "body": body if body else text,
        "path": str(path),
        "name": name,
    }


def _collect(
    directory: Path,
    skills: dict[str, dict[str, str]],
    *,
    override: bool = False,
    source: str = "project",
) -> None:
    """Reads skills from `directory`. Later layers pass `override=True` so that
    project skills replace global ones; within one directory the first wins."""
    try:
        if not directory.is_dir():
            return
    except OSError:
        return
    seen: set[str] = set()
    try:
        entries = sorted(directory.iterdir())
    except OSError:
        return
    for entry in entries:
        skill: dict[str, str] | None = None
        try:
            is_file, is_dir = entry.is_file(), entry.is_dir()
        except OSError:
            continue
        if is_file and entry.suffix.lower() == ".md":
            if entry.name.lower() == "readme.md":
                continue
            skill = _read_skill(entry, source=source)
        elif is_dir:
            try:
                nested = next(
                    (c for c in sorted(entry.iterdir()) if c.is_file() and c.name.lower() == "skill.md"),
                    None,
                )
            except OSError:
                continue
            if nested is not None:
                skill = _read_skill(nested, source=source)
        if skill is None:
            continue
        name = skill["name"]
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        _store(skills, name, skill, override=override)


def _store(skills: dict[str, dict[str, str]], name: str, skill: dict[str, str], *, override: bool) -> None:
    """Skill names match case-insensitively: `Deploy` and `deploy` are one skill."""
    existing = next((key for key in skills if key.lower() == name.lower()), None)
    if existing is not None:
        if not override:
            return
        del skills[existing]
    skills[name] = skill


def personal_skill_dir() -> Path:
    """Returns the user's primary personal skill library directory (`~/.rbit/skills`)."""
    return Path.home() / ".rbit" / "skills"


def builtin_skill_dir() -> Path:
    """Returns the bundled built-in skill library directory."""
    return Path(__file__).resolve().parent / "builtin_skills"


def global_skill_dirs() -> list[Path]:
    home = Path.home()
    dirs = [home / ".config" / "rbit" / "skills", personal_skill_dir()]
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        dirs.insert(0, Path(xdg) / "rbit" / "skills")
    return dirs


def load_skills(workspace: Path, *, include_global: bool = True) -> dict[str, dict[str, str]]:
    """Returns `{name: {description, mode, attach, category, tags, source, body, path, name}}`; project wins."""
    skills: dict[str, dict[str, str]] = {}
    if include_global:
        for directory in global_skill_dirs():
            _collect(directory, skills, source="personal")
    _collect(workspace / ".rbit" / "skills", skills, override=True, source="project")
    b_dir = builtin_skill_dir()
    if b_dir.is_dir():
        builtin: dict[str, dict[str, str]] = {}
        _collect(b_dir, builtin, source="builtin")
        for name, skill in builtin.items():
            _store(skills, name, skill, override=False)
    return skills


def sanitize_skill_name(name: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("-", (name or "").strip()).strip(".-")
    return cleaned or "custom-skill"


def search_skills(
    skills: dict[str, dict[str, str]],
    query: str = "",
    *,
    category: str = "",
    source: str = "",
) -> dict[str, dict[str, str]]:
    """Filters skills by keyword (in name, description, category, tags) and optional category/source."""
    q = (query or "").strip().lower()
    cat = (category or "").strip().lower()
    src = (source or "").strip().lower()
    result: dict[str, dict[str, str]] = {}
    for name, meta in sorted(skills.items()):
        if cat and (meta.get("category") or "general").lower() != cat:
            continue
        if src and (meta.get("source") or "").lower() != src:
            continue
        if q:
            haystack = " ".join(
                [
                    name,
                    meta.get("description", ""),
                    meta.get("category", ""),
                    meta.get("tags", ""),
                ]
            ).lower()
            if q not in haystack:
                continue
        result[name] = meta
    return result


def skills_by_category(skills: dict[str, dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    """Groups skills by category (sorted)."""
    grouped: dict[str, list[dict[str, str]]] = {}
    for _name, meta in sorted(skills.items(), key=lambda kv: kv[0].lower()):
        cat = (meta.get("category") or "general").lower() or "general"
        grouped.setdefault(cat, []).append(meta)
    return dict(sorted(grouped.items()))


def create_skill(
    name: str,
    *,
    directory: Path,
    description: str = "",
    body: str = "",
    category: str = "general",
    tags: str = "",
    mode: str = "",
    attach: str = "",
    force: bool = False,
) -> Path:
    """Creates `<directory>/<safe-name>/SKILL.md` and returns its path."""
    safe = sanitize_skill_name(name)
    skill_dir = directory / safe
    target = skill_dir / "SKILL.md"
    if target.exists() and not force:
        raise FileExistsError(f"Skill `{safe}` already exists at {target}")
    skill_dir.mkdir(parents=True, exist_ok=True)
    desc = description.strip() or f"Custom skill: {safe}"
    lines = ["---", f"name: {safe}", f"description: {desc}"]
    if category.strip():
        lines.append(f"category: {category.strip().lower()}")
    if tags.strip():
        lines.append(f"tags: {tags.strip()}")
    if mode.strip() in ("build", "plan", "review", "debug", "ask"):
        lines.append(f"mode: {mode.strip()}")
    if attach.strip():
        lines.append(f"attach: {attach.strip()}")
    lines.append("---")
    lines.append("")
    if body.strip():
        lines.append(body.strip())
    else:
        lines.extend(
            [
                f"# {safe}",
                "",
                "## Goal",
                desc,
                "",
                "## Instructions",
                "1. Inspect the relevant files before making changes.",
                "2. Apply clean, minimal, well-tested changes.",
                "3. Verify results with tests or checks.",
            ]
        )
    lines.append("")
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def fork_skill_to_personal(name: str, workspace: Path, *, force: bool = False) -> Path:
    """Copies a skill from the library into `~/.rbit/skills/<name>/` for personal customization."""
    skills = load_skills(workspace)
    match = next((k for k in skills if k.lower() == name.strip().lower()), None)
    if match is None:
        raise KeyError(f"Skill not found: {name}")
    meta = skills[match]
    src_path = Path(meta["path"])
    safe = sanitize_skill_name(meta["name"])
    dest_dir = personal_skill_dir() / safe
    if dest_dir.exists() and not force:
        raise FileExistsError(f"Personal skill `{safe}` already exists at {dest_dir}")
    personal_skill_dir().mkdir(parents=True, exist_ok=True)
    if src_path.name.lower() == "skill.md":
        if dest_dir.exists():
            shutil.rmtree(dest_dir)
        shutil.copytree(src_path.parent, dest_dir)
        return dest_dir / src_path.name
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_file = dest_dir / "SKILL.md"
    shutil.copy2(src_path, dest_file)
    return dest_file


def remove_personal_skill(name: str) -> bool:
    """Removes a skill from `~/.rbit/skills/`. Returns True if removed."""
    p_dir = personal_skill_dir()
    if not p_dir.is_dir():
        return False
    safe = sanitize_skill_name(name)
    for candidate in (p_dir / safe, p_dir / f"{safe}.md"):
        if candidate.is_dir():
            shutil.rmtree(candidate)
            return True
        if candidate.is_file():
            candidate.unlink()
            return True
    return False


def skill_names(skills: dict[str, dict[str, str]]) -> list[str]:
    return sorted(skills)


def skills_prompt(skills: dict[str, dict[str, str]]) -> str:
    if not skills:
        return ""
    lines = ["Available skills (call the `skill` tool with a name to load full instructions):"]
    for name, meta in sorted(skills.items()):
        description = meta.get("description") or "(no description)"
        lines.append(f"- {name}: {description}")
    return "\n".join(lines)


def skill_tool_schema(skills: dict[str, dict[str, str]]) -> dict[str, Any] | None:
    if not skills:
        return None
    return {
        "type": "function",
        "function": {
            "name": "skill",
            "description": (
                "Load a reusable skill's full instructions by name. "
                f"Available: {', '.join(sorted(skills))}."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Skill name"},
                    "args": {"type": "string", "description": "Optional arguments substituted for {args}"},
                },
                "required": ["name"],
            },
        },
    }
