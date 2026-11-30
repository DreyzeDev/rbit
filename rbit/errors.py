"""One place that reads provider failures out of reply text.

The engine reports a failed model call as text (the three protocol loops share the chat UI, the saved session and
the failover logic). This module turns that text back into a structured `ProviderError`, so failover, the
"model unavailable" fallback and ACP stop reasons all ask the same question instead of each matching its own prefix.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: HTTP statuses that mean "try another model" (the model, the quota or the host is the problem, not the request).
#: Transient statuses (what the retry loop retries) plus 404: once retries are exhausted, another model may work.
RETRYABLE_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504, 529})  # 529: Anthropic "overloaded"
FAILOVER_STATUSES = RETRYABLE_STATUSES | {404}
#: Statuses after which the built-in Smart agent takes over (the key or the model is wrong).
UNAVAILABLE_STATUSES = frozenset({401, 404})

_RU_RE = re.compile(r"^Ошибка API \((?P<status>\d{3})")
_NATIVE_RE = re.compile(
    r"^(?P<provider>Gemini|Anthropic) (?:API error \((?P<status>\d{3})\)|(?P<network>network error)|turn stopped|error:)"
)


@dataclass(frozen=True)
class ProviderError:
    status: int | None  #: HTTP status, when the text carries one
    kind: str  #: "auth" | "not_found" | "rate_limit" | "server" | "client" | "network" | "stopped"
    provider: str = ""  #: "Gemini" / "Anthropic" for the native loops, "" for the OpenAI-compatible one

    @property
    def failover(self) -> bool:
        return self.status in FAILOVER_STATUSES

    @property
    def model_unavailable(self) -> bool:
        return self.status in UNAVAILABLE_STATUSES


def _kind(status: int | None) -> str:
    if status in (401, 403):
        return "auth"
    if status == 404:
        return "not_found"
    if status == 429:
        return "rate_limit"
    if status is not None and status >= 500:
        return "server"
    return "client" if status is not None else "stopped"


def parse_provider_error(content: str) -> ProviderError | None:
    """The provider error a reply reports, or None when it is a normal answer.

    A native notice is the reply's final paragraph (the loops collapse blank lines in the provider body); the
    OpenAI-path error is the whole reply. A reply that merely quotes an error is not matched."""
    text = (content or "").lstrip()
    ru = _RU_RE.match(text)
    if ru:
        ru_status = int(ru.group("status"))
        return ProviderError(ru_status, _kind(ru_status))
    tail = (content or "").rstrip().rsplit("\n\n", 1)[-1].lstrip()
    match = _NATIVE_RE.match(tail)
    if not match:
        return None
    status = int(match.group("status")) if match.group("status") else None
    kind = "network" if match.group("network") else _kind(status)
    return ProviderError(status, kind, match.group("provider"))
