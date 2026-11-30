"""Ranked code search (BM25 over ~40-line chunks, identifiers split into words, symbol-name boost).

`grep` answers "where is this exact text"; this answers "where is the code about X" without the model
having to guess the exact spelling. The index is built lazily and kept per file (path, mtime, size), so a
second query only re-reads files that changed."""

from __future__ import annotations

import math
import re
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

CHUNK_LINES = 40
CHUNK_STEP = 30  # chunks overlap by 10 lines so a function on a boundary is still found whole
MAX_FILE_BYTES = 300_000
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*|\d+")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_DEF_RE = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:def|class|function|fn|func|interface|struct|enum|type)\s+([A-Za-z_][\w]*)", re.M)
_STOP = frozenset("the a an of to in is and or for with this that it as be on at by".split())


def tokenize(text: str) -> list[str]:
    """Lower-case words; `parseToolArgs` and `parse_tool_args` both give parse, tool, args."""
    words: list[str] = []
    for chunk in _WORD_RE.findall(text):
        parts = _CAMEL_RE.findall(chunk) or [chunk]
        for p in parts:
            w = p.lower()
            if len(w) > 1 and w not in _STOP:
                words.append(w)
    return words


@dataclass
class Chunk:
    path: str
    start: int
    end: int
    tf: Counter[str]
    length: int
    symbols: frozenset[str]
    preview: str


@dataclass
class _FileEntry:
    stamp: tuple[float, int]
    chunks: list[Chunk] = field(default_factory=list)


class SearchIndex:
    def __init__(self) -> None:
        self._files: dict[str, _FileEntry] = {}
        # read-only tools run in parallel threads: one refresh must not mutate the dict a search iterates
        self.lock = threading.RLock()

    def refresh(self, files: list[tuple[str, tuple[float, int]]], read: Callable[[str], str | None]) -> int:
        """Re-reads only files whose (mtime, size) changed and forgets deleted ones; returns files re-read."""
        with self.lock:
            return self._refresh(files, read)

    def _refresh(self, files: list[tuple[str, tuple[float, int]]], read: Callable[[str], str | None]) -> int:
        current = {path for path, _ in files}
        for gone in [p for p in self._files if p not in current]:
            del self._files[gone]
        reread = 0
        for path, stamp in files:
            entry = self._files.get(path)
            if entry is not None and entry.stamp == stamp:
                continue
            text = read(path)
            reread += 1
            self._files[path] = _FileEntry(stamp, _chunk_file(path, text) if text else [])
        return reread

    def search(self, query: str, limit: int = 8, prefix: str = "") -> list[tuple[float, Chunk]]:
        terms = [t for t in tokenize(query) if t]
        if not terms:
            return []
        with self.lock:
            chunks = [c for e in self._files.values() for c in e.chunks if c.path.startswith(prefix)]
        if not chunks:
            return []
        n = len(chunks)
        avg = sum(c.length for c in chunks) / n or 1.0
        df: Counter[str] = Counter()
        for c in chunks:
            for t in set(terms):
                if t in c.tf:
                    df[t] += 1
        k1, b = 1.4, 0.75
        scored: list[tuple[float, Chunk]] = []
        for c in chunks:
            score = 0.0
            for t in terms:
                f = c.tf.get(t, 0)
                if not f:
                    continue
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * c.length / avg))
                if t in c.symbols:
                    score += idf * 1.5  # the chunk *defines* something with this word in its name
            if score > 0:
                scored.append((score, c))
        scored.sort(key=lambda sc: (-sc[0], sc[1].path, sc[1].start))
        # one hit per file region: drop overlapping neighbours of an already chosen chunk
        picked: list[tuple[float, Chunk]] = []
        for score, c in scored:
            if any(p.path == c.path and c.start <= p.end and p.start <= c.end for _, p in picked):
                continue
            picked.append((score, c))
            if len(picked) >= limit:
                break
        return picked


def _chunk_file(path: str, text: str) -> list[Chunk]:
    lines = text.splitlines()
    out: list[Chunk] = []
    for start in range(0, max(1, len(lines)), CHUNK_STEP):
        window = lines[start : start + CHUNK_LINES]
        if not window:
            break
        body = "\n".join(window)
        words = tokenize(body) + tokenize(path.replace("/", " ").replace(".", " "))
        if not words:
            continue
        symbols = frozenset(w for name in _DEF_RE.findall(body) for w in tokenize(name))
        preview = next((ln.strip() for ln in window if ln.strip()), "")
        out.append(Chunk(path, start + 1, start + len(window), Counter(words), len(words), symbols, preview[:140]))
        if start + CHUNK_LINES >= len(lines):
            break
    return out
