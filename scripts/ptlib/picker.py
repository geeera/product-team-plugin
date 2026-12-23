"""Which issues a development run takes, in which order, with which agent (reference/schedule-and-models.md).

Pure function over the backlog so the choice is deterministic and testable; `backlog next` feeds it.
"""
from __future__ import annotations

from typing import AbstractSet, Dict, List, Optional

from . import tiers
from .review import is_security_label
from .teamconfig import AGENT_ROLES

# Roles that review, plan or design; development never goes to them even when an issue asks for it.
NON_DEVELOPERS = {"pm", "architect", "ux-designer", "ui-designer", "reviewer", "light-reviewer", "qa", "qa-runner",
                  "security", "devops", "analyst", "scribe"}
SKIP_ALWAYS = {"needs:local": "needs a local machine", "needs:owner": "waits for the owner"}
SEV_RANK = {"critical": 0, "high": 1}


def _labels(issue: dict) -> set:
    return set(issue.get("labels") or [])


def _severity(issue: dict) -> Optional[str]:
    for label in _labels(issue):
        if label.startswith("sev:"):
            return label[4:]
    return None


def is_urgent(issue: dict) -> bool:
    """P0/P1 bugs and release blockers bypass caps (SPEC decisions 5, 14); other findings wait their turn."""
    if "release-blocker" in _labels(issue):
        return True
    return issue.get("kind") == "bug" and _severity(issue) in SEV_RANK


def agent_for(issue: dict, known_agents: Optional[set] = None, disabled_roles: AbstractSet[str] = frozenset()) -> tuple:
    """(agent, problem): the developer an issue goes to, or why it cannot be routed. `disabled_roles`: the job roles
    the console's team config switched off (empty outside a job)."""
    requested = sorted(l[len("agent:"):] for l in _labels(issue) if l.startswith("agent:"))
    if not requested:
        return "fullstack-dev", ""
    if len(requested) > 1:
        return None, f"several agent labels: {', '.join(requested)}"
    name = requested[0]
    role = AGENT_ROLES.get(name, name)
    if role in disabled_roles:
        return None, f"agent:{name} — the {role} role is switched off in the console's team config"
    if name in ("fullstack-dev", "fullstack-dev-light", "fullstack-dev-heavy"):
        return None, f"agent:{name} — size the issue with a tier:* label instead"
    if name in NON_DEVELOPERS:
        return None, f"agent:{name} cannot develop"
    if known_agents is not None and name not in known_agents:
        return None, f"no .claude/agents/{name}.md in this repository"
    return name, ""


def pick(issues: List[dict], sprint: Optional[str], ctx: dict, known_agents: Optional[set] = None,
         disabled_roles: AbstractSet[str] = frozenset(),
         agent_models: Optional[Dict[str, Optional[str]]] = None) -> Dict[str, list]:
    """ctx: slot-context output (`mode`, `is_burn`, `caps`). known_agents: project agent names, when known.
    disabled_roles: the job roles the console's team config switched off (skipped, and their tiers folded).
    agent_models: each project agent's pinned `model:` (None when it pins none), when known (#80)."""
    caps = ctx["caps"]
    freeze = ctx["mode"] == "freeze"
    urgent, rework, planned, skipped, needs_note = [], [], [], [], []

    for issue in issues:
        labels = _labels(issue)
        status = issue.get("status")
        if issue.get("state", "open") != "open" or status not in ("approved", "in-progress"):
            continue
        if issue.get("kind") == "question":
            continue  # answered by the owner, never built
        blocker = next((why for label, why in SKIP_ALWAYS.items() if label in labels), None)
        blocker = blocker or agent_for(issue, known_agents, disabled_roles)[1]
        if blocker:
            skipped.append({"number": issue["number"], "reason": blocker})
            continue
        if status == "in-progress":
            if "qa:changes-requested" not in labels:
                continue  # in progress without a QA verdict: someone else's open PR
            if is_urgent(issue):
                urgent.append(issue)  # a failed urgent fix stays urgent: outside the cap, also in a freeze
            elif freeze:
                skipped.append({"number": issue["number"], "reason": "freeze: fixes only"})
            else:
                rework.append(issue)
            continue
        if is_urgent(issue):
            urgent.append(issue)
            continue
        if freeze:
            skipped.append({"number": issue["number"], "reason": "freeze: fixes only"})
            continue
        if sprint is None or issue.get("milestone") != sprint:
            continue  # no dated sprint milestone means no planned work, only urgent fixes
        if "needs-design" in labels and "design:approved" not in labels:
            skipped.append({"number": issue["number"], "reason": "design not approved"})
            continue
        if "complexity:high" in labels and "architect-note" not in labels:
            needs_note.append(issue["number"])
            skipped.append({"number": issue["number"], "reason": "architect note missing"})
            continue
        if "foundation" in labels:
            skipped.append({"number": issue["number"], "reason": "foundation: handled by the foundation skill"})
            continue
        planned.append(issue)

    urgent.sort(key=lambda i: (0 if is_hotfix(i) else 1,
                               SEV_RANK.get(_severity(i) or "", 2), queue_position(i)))
    rework.sort(key=queue_position)
    planned.sort(key=queue_position)

    budget = caps["dev_tasks"]
    dispatch = []
    for issue in urgent:
        reason = "urgent rework (outside the cap)" if issue.get("status") == "in-progress" else "urgent (outside the cap)"
        dispatch.append(_entry(issue, ctx, freeze, reason, disabled_roles, agent_models))
    for reason, group in (("QA asked for changes", rework), ("planned", planned)):
        for issue in group:
            if budget <= 0:
                skipped.append({"number": issue["number"], "reason": "over the cap for this run"})
                continue
            budget -= 1
            dispatch.append(_entry(issue, ctx, freeze, reason, disabled_roles, agent_models))

    return {"dispatch": dispatch, "skipped": skipped, "needs_architect_note": needs_note,
            "parallel": caps["parallel_devs"]}


def queue_position(issue: dict) -> int:
    """The console's queue order (`queue`, the item's index in `GET …/items`, #456); the issue number without it."""
    return issue.get("queue", issue["number"])


def is_hotfix(issue: dict) -> bool:
    """Only P0/P1 bugs live in production take the hotfix path (skills/hotfix)."""
    return "in-production" in _labels(issue) and issue.get("kind") == "bug" and _severity(issue) in SEV_RANK


def specialist_on_fable(specialist: str, labels: set, agent_models: Optional[Dict[str, Optional[str]]]) -> str:
    """Why security work must not go to this project specialist, or '' (#80). Security work never runs on Fable
    (SPEC decision 13), and a specialist keeps its own pinned model, so the tier guard does not cover it. A model the
    picker cannot see counts as possibly Fable: an agent without `model:` inherits the session's."""
    if specialist == "fullstack-dev" or not any(is_security_label(label) for label in labels):
        return ""
    model = (agent_models or {}).get(specialist)
    # `inherit` is the session's model, which may be Fable: same as no `model:` line.
    inherits = not model or model.casefold() == "inherit"
    if not inherits and not tiers.is_fable(model):
        return ""
    pinned = "has no model the picker can see (it may inherit Fable)" if inherits else f"is pinned to {model}"
    return f"security work never runs on Fable: agent:{specialist} {pinned}"


def _entry(issue: dict, ctx: dict, freeze: bool, reason: str, disabled_roles: AbstractSet[str],
           agent_models: Optional[Dict[str, Optional[str]]] = None) -> dict:
    hotfix = is_hotfix(issue)
    specialist = agent_for(issue)[0]
    tier, tier_notes = tiers.effective(_labels(issue), burn=bool(ctx.get("is_burn")), hotfix=hotfix)
    tier, folded = tiers.fold(tier, disabled_roles)
    tier_notes += folded
    rerouted = specialist_on_fable(specialist, _labels(issue), agent_models)
    if rerouted:
        # The tier's developer instead: tiers.effective already keeps security work off the Fable tier.
        tier_notes.append(f"{rerouted}; routed to {tiers.AGENTS[tier]}")
        specialist = "fullstack-dev"
    if issue.get("status") == "in-progress":
        # Rework continues on the open PR: its branch and base come from the PR, not from today's mode.
        base, prefix = None, None
    elif hotfix:
        base, prefix = "main", "hotfix"
    elif freeze:
        base, prefix = "stage", "fix"
    else:
        base, prefix = "dev", "feature"
    return {
        "number": issue["number"],
        "title": issue["title"],
        # A product specialist keeps its own pinned model; everyone else gets the tier's developer.
        "agent": specialist if specialist != "fullstack-dev" else tiers.AGENTS[tier],
        "tier": None if specialist != "fullstack-dev" else tier,
        "tier_notes": tier_notes if specialist == "fullstack-dev" else [],
        "base": base,
        "branch_prefix": prefix,
        "reason": reason,
    }
