"""Development tiers: the architect sizes each issue (`tier:*`), this module turns that into the agent — and
therefore the pinned model — that builds it, with the guard rails applied in code."""
from __future__ import annotations

from typing import AbstractSet, Iterable, Tuple

from .review import is_security_label

ORDER = ("light", "standard", "heavy")
AGENTS = {"light": "fullstack-dev-light", "standard": "fullstack-dev", "heavy": "fullstack-dev-heavy"}
MODELS = {"light": "claude-sonnet-5", "standard": "claude-opus-5-5", "heavy": "claude-fable-5-1"}
# The console's job role for each tier (team-console ADR 0009); `dev` is never switched off.
ROLES = {"light": "dev-light", "standard": "dev", "heavy": "dev-heavy"}


def is_fable(model: str) -> bool:
    """Whether an agent's pinned model is a Fable one (`claude-fable-5-1`, the `fable` alias, a later version)."""
    return "fable" in (model or "").casefold()


def fold(tier: str, disabled_roles: AbstractSet[str]) -> Tuple[str, list]:
    """(tier, reasons): a tier whose developer role the console's team config switched off folds to `standard`."""
    if tier != "standard" and ROLES[tier] in disabled_roles:
        return "standard", [f"the {ROLES[tier]} role is switched off in the console's team config: folded to dev"]
    return tier, []


def declared(labels: Iterable[str]) -> str:
    """The architect's tier; `standard` when none (or several) is set."""
    found = [l[len("tier:"):] for l in labels if l.startswith("tier:") and l[len("tier:"):] in ORDER]
    return found[0] if len(found) == 1 else "standard"


def effective(labels: Iterable[str], *, burn: bool, hotfix: bool) -> Tuple[str, list]:
    """(tier, reasons it differs from the declared one)."""
    labels = set(labels)
    tier = declared(labels)
    why = []
    rank = ORDER.index(tier)
    if "tier-up" in labels and rank < len(ORDER) - 1:
        rank += 1
        why.append("raised after two failed review rounds")
    if (burn or hotfix) and rank == 0:
        rank = 1
        why.append("burn window: quota to spare" if burn else "hotfix: no light work in production")
    tier = ORDER[rank]
    # Fable's extra cyber safeguards cause refusals on security work (SPEC decision 13).
    # Any case (#77): a label renamed to `Security` must not let security work reach Fable.
    if tier == "heavy" and any(is_security_label(label) for label in labels):
        tier = "standard"
        why.append("security work never runs on Fable")
    return tier, why
