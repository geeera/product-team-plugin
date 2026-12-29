"""What a console `orchestrate` job reads of pull requests (team-console#1567): the console's rows and the console's
gate, never GitHub. Such a job has no GitHub credential and merges nothing: the owner does.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import console, joblimits

KIND = "orchestrate"
# The `pr` commands a step has here; the console holds everything they print.
COMMANDS = ("list", "view", "gate")
# Refused in a step before any request to GitHub. `create` and `push` are not here: `joblimits.task_job` refuses them.
REFUSED = ("checks", "diff", "files", "security-check", "review", "reviews", "follow-ups", "merge", "update-branch",
           "link-pr", "git-identity")


def is_step(dto: Dict[str, Any]) -> bool:
    return dto.get("kind") == KIND


def answer(command: str, number: Optional[int], base: Optional[str], state: str) -> Any:
    """What the command prints. JobLimit for one a step does not have; ConsoleError when the console does not answer."""
    if command == "list":
        return listed(base, state)
    if command == "view":
        return console.pull_request(number)
    if command == "gate":
        return console.pr_gate(number)
    raise joblimits.JobLimit("an `orchestrate` job does not have this command: it reads pull requests with `pr list`, "
                             "`pr view` and `pr gate`, and the owner merges")


def listed(base: Optional[str], state: str) -> List[Dict[str, Any]]:
    rows = console.pull_requests(state)
    return [row for row in rows if base is None or row["base"] == base]
