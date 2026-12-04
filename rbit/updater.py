"""GitHub release update checker and `/update` self-updater for rbit."""

from __future__ import annotations

import asyncio
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

from . import __version__

GITHUB_REPO = "DreyzeDev/rbit"
LATEST_RELEASE_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
TAGS_URL = f"https://api.github.com/repos/{GITHUB_REPO}/tags?per_page=5"
_VER_RE = re.compile(r"\d+")


@dataclass(frozen=True)
class UpdateInfo:
    current: str
    latest: str
    url: str = f"https://github.com/{GITHUB_REPO}/releases"
    notes: str = ""


def parse_version(raw: str) -> tuple[int, ...]:
    """Parses `v1.7.2` or `1.7.2` into `(1, 7, 2)`."""
    nums = [int(x) for x in _VER_RE.findall((raw or "").strip())]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote: str, current: str) -> bool:
    r = list(parse_version(remote))
    c = list(parse_version(current))
    width = max(len(r), len(c))
    r.extend([0] * (width - len(r)))
    c.extend([0] * (width - len(c)))
    return tuple(r) > tuple(c)


async def check_github_update(
    current_version: str | None = None,
    *,
    timeout: float = 4.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> UpdateInfo | None:
    """Checks GitHub releases (falling back to tags) for a newer version. Never raises."""
    current = (current_version or __version__).lstrip("v")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": f"rbit/{current}"}
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport, follow_redirects=True) as client:
            resp = await client.get(LATEST_RELEASE_URL, headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                tag = str(data.get("tag_name") or "").strip()
                if tag and is_newer_version(tag, current):
                    return UpdateInfo(
                        current=current,
                        latest=tag.lstrip("v"),
                        url=str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}"),
                        notes=str(data.get("body") or "").strip(),
                    )
                return None

            tags_resp = await client.get(TAGS_URL, headers=headers)
            if tags_resp.status_code == 200:
                tags = tags_resp.json()
                if isinstance(tags, list) and tags:
                    tag = str(tags[0].get("name") or "").strip()
                    if tag and is_newer_version(tag, current):
                        return UpdateInfo(
                            current=current,
                            latest=tag.lstrip("v"),
                            url=f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}",
                        )
    except Exception:
        return None
    return None


def _package_repo_root() -> Path | None:
    root = Path(__file__).resolve().parent.parent
    return root if (root / ".git").is_dir() else None


def perform_update_sync(repo_hint: Path | None = None) -> tuple[bool, str]:
    """Pulls the latest main/tags if running from git, or upgrades via pip from GitHub."""
    repo = repo_hint if (repo_hint and (repo_hint / ".git").is_dir()) else _package_repo_root()
    if repo is not None:
        fetch = subprocess.run(
            ["git", "-C", str(repo), "fetch", "origin", "--tags"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if fetch.returncode != 0:
            err = (fetch.stderr or fetch.stdout or "git fetch failed").strip()
            return False, f"Ошибка `git fetch`: {err}"

        pull = subprocess.run(
            ["git", "-C", str(repo), "pull", "--ff-only", "origin", "main"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if pull.returncode != 0:
            err = (pull.stderr or pull.stdout or "git pull failed").strip()
            return False, f"Ошибка `git pull`: {err}"

        out = (pull.stdout or "").strip()
        if "Already up to date" in out or "Already up-to-date" in out:
            return True, f"Уже установлена последняя версия (`v{__version__}`)."
        return True, f"Обновлено из GitHub (`{repo}`):\n{out}\nПерезапустите `rbit`, чтобы применить обновление."

    proc = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--upgrade", f"git+https://github.com/{GITHUB_REPO}.git"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "pip upgrade failed").strip()
        return False, f"Ошибка обновления: {err[-400:]}"
    return True, "rbit обновлён с GitHub. Перезапустите `rbit`, чтобы применить обновление."


async def perform_update(repo_hint: Path | None = None) -> tuple[bool, str]:
    return await asyncio.to_thread(perform_update_sync, repo_hint)
