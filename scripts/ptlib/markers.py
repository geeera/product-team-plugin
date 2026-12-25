"""The end marker of a job's here-document (team-console#1600, team-console#1567).

A script makes it, so no text the job read can hold it: every `chat` command prints the one for the PM's next `act` or
`reply`, `backlog marker` prints one for any other job. Not a secret, but never part of what is sent: a text holding
one is refused."""
from __future__ import annotations

import re
import secrets
import string
from typing import Any

from .console import ConsoleError

MARKER_PREFIX = "TC_END_"
MARKER_LENGTH = 20  # letters and digits after the prefix: about 119 bits, short enough to copy without a slip
_MARKER_ALPHABET = string.ascii_letters + string.digits
# What a read prints in place of marker-shaped text (SECURITY on #103): the only marker the PM sees is the real
# `marker` member. Not letters or digits after the prefix, so it can never end a here-document itself.
MASKED_MARKER = MARKER_PREFIX + "[hidden]"
_MARKER_RUN = re.compile(re.escape(MARKER_PREFIX) + r"[A-Za-z0-9]+")
MARKER_IN_TEXT = re.compile(re.escape(MARKER_PREFIX) + r"(?:[A-Za-z0-9]|" + re.escape("[hidden]") + ")")


def new_marker() -> str:
    return MARKER_PREFIX + "".join(secrets.choice(_MARKER_ALPHABET) for _ in range(MARKER_LENGTH))


def mask_markers(value: Any) -> Any:
    """`value` with every TC_END_ followed by letters or digits, in any string inside it, replaced by MASKED_MARKER.
    For what a read prints, before the real `marker` is added; keys, numbers and the stored data are left as they are."""
    if isinstance(value, str):
        return _MARKER_RUN.sub(MASKED_MARKER, value)
    if isinstance(value, list):
        return [mask_markers(v) for v in value]
    if isinstance(value, dict):
        return {k: mask_markers(v) for k, v in value.items()}
    return value


def refuse_marker(text: str, field: str) -> None:
    """A here-document's end marker never goes into a reply, a task or a log, whatever text carried it there; nor
    does the mask a read printed in place of one, which would replace the text it hid."""
    if MARKER_IN_TEXT.search(text):
        raise ConsoleError(f"the text holds an end marker ({MARKER_PREFIX}…) or the {MASKED_MARKER} a read "
                           "printed in place of one: a marker only ends the here-document, and what was hidden is "
                           "not known here; leave it out of the text", type="input-invalid", field=field)
