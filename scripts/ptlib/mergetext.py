"""The commit text `pr merge` lands. The script writes it, so what a branch's CI and history see never depends on how a
pull request or its commits are worded."""
from __future__ import annotations

import re
import unicodedata

MAX_TITLE = 200
MESSAGE = "Merged with pr merge."
_FALLBACK_TITLE = "Pull request"
# GitHub's workflow directives (docs: "Skipping workflow runs"), in any case and spacing.
_DIRECTIVE = re.compile(r"\[\s*(?:skip\s+ci|ci\s+skip|no\s+ci|skip\s+actions|actions\s+skip)\s*\]", re.IGNORECASE)
# Whitespace within one line only: `\s*` would span blank lines and backtrack across a message of newlines.
_TRAILER = re.compile(r"^[ \t]*skip-checks[ \t]*:[ \t]*true[ \t\r]*$", re.IGNORECASE | re.MULTILINE)


def _plain(text: str) -> str:
    """One line: control characters and separators become spaces, invisible format characters are dropped."""
    out = []
    for char in text:
        category = unicodedata.category(char)
        if category in ("Cc", "Zl", "Zp"):
            out.append(" ")
        elif category not in ("Cf", "Cs"):
            out.append(char)
    return " ".join("".join(out).split())


def title(raw: str, number: int) -> str:
    """`<clean title> (#N)`."""
    clean = _plain(raw)
    # Again after each pass: removing one directive can join the halves of another.
    while _DIRECTIVE.search(clean):
        clean = " ".join(_DIRECTIVE.sub("", clean).split())
    return f"{clean[:MAX_TITLE].rstrip() or _FALLBACK_TITLE} (#{number})"


def has_directive(message: str) -> bool:
    return bool(_DIRECTIVE.search(message) or _TRAILER.search(message))
