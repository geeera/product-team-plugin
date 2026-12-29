"""What a console `review` job reads of its pull request (team-console#1567): the code from its own clone at the commit
the job is bound to, everything else from the console's `GET …/prs/:number/review-input`. Never GitHub: such a job has no
GitHub credential, and what the clone holds is the commit the verdict names, not the pull request's head of the moment.
"""
from __future__ import annotations

import subprocess
from typing import Any, Dict, List, Optional

from . import console, gh, joblimits, markers

# The `pr` commands that read or write differently in a review job.
COMMANDS = ("view", "diff", "files", "checks", "security-check", "review")
# Below the 30,000 characters after which the Claude CLI cuts a command's output.
DIFF_PAGE_CODE_POINTS = 25_000
# Nothing the clone or the pull request carries starts a program, changes the format or hides a change.
_DIFF = ("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-relative", "--submodule=short",
         "--ignore-submodules=none", "--src-prefix=a/", "--dst-prefix=b/")


def target(number: int) -> Optional[Dict[str, Any]]:
    """`{pr, head_sha, role}` of this console `review` job; None outside a job and for any other kind. A review job
    without a target, or asked about another pull request, is refused: what it reviews comes from its job alone, and a
    job without a GitHub credential must never fall back to GitHub. ConsoleError when the job is unreadable."""
    if not joblimits.in_job():
        return None
    dto = console.job(console.job_id())
    if dto.get("kind") != "review":
        return None
    found = console.review_payload(dto)
    if found is None:
        raise joblimits.JobLimit("this review job names no pull request, head and role of its own (JobDto.review): "
                                 "nothing is read and no verdict is given")
    if found["pr"] != number:
        raise joblimits.JobLimit(f"this job reviews PR #{found['pr']}, not #{number}")
    return found


def read_input(target_: Dict[str, Any]) -> Dict[str, Any]:
    """The console's answer for this job's pull request, at the head the job is bound to."""
    dto = console.review_input(target_["pr"])
    if dto["head_sha"] != target_["head_sha"] or dto["role"] != target_["role"]:
        raise console.ConsoleError("the console's answer is not for this job's head and role", type="unexpected-answer")
    return dto


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "--no-pager", "--no-replace-objects", *args], capture_output=True, check=False,
                          env=gh.child_env())


def _commit(rev: str) -> Optional[str]:
    proc = _git("rev-parse", "--verify", "--quiet", "--end-of-options", f"{rev}^{{commit}}")
    sha = proc.stdout.decode("ascii", "replace").strip()
    return sha if proc.returncode == 0 and console.is_sha(sha) else None


def merge_base(data: Dict[str, Any]) -> str:
    """The commit the pull request's changes start from. Refused unless the clone holds the head on the pull request's
    branch and the base branch: the verdict would otherwise be about other code."""
    head = _commit(data["head_sha"])
    if head != data["head_sha"]:
        raise joblimits.JobLimit(f"this clone does not hold the commit {data['head_sha']}")
    branch, base = (_commit(f"refs/remotes/origin/{name}") for name in (data["branch"], data["base"]))
    if branch is None or _git("merge-base", "--is-ancestor", head, branch).returncode != 0:
        raise joblimits.JobLimit(f"the commit {head} is not on this clone's origin/{data['branch']}")
    if base is None:
        raise joblimits.JobLimit(f"this clone has no origin/{data['base']}")
    proc = _git("merge-base", base, head)
    sha = proc.stdout.decode("ascii", "replace").strip()
    if proc.returncode != 0 or not console.is_sha(sha):
        raise joblimits.JobLimit(f"this clone has no commit that origin/{data['base']} and {head} share: a review job "
                                 "needs the full history")
    if sha == head:
        raise joblimits.JobLimit(f"origin/{data['base']} of this clone already holds {head}: there is no change to review")
    return sha


def _diff(start: str, head: str, *options: str) -> str:
    proc = _git(*_DIFF, *options, start, head, "--")
    if proc.returncode != 0:
        raise gh.GhError(f"git diff: {' '.join(proc.stderr.decode(errors='replace').split())[:200]}")
    return proc.stdout.decode("utf-8", "replace")


def files(data: Dict[str, Any]) -> Dict[str, Any]:
    """Every path the change touches, a renamed file under both names; `not_shown` are those whose lines git leaves out
    of the diff, because they are binary or marked so."""
    start = merge_base(data)
    names = [n for n in _diff(start, data["head_sha"], "--no-renames", "--name-only", "-z").split("\0") if n]
    stat = [row.split("\t", 2) for row in _diff(start, data["head_sha"], "--no-renames", "--numstat", "-z").split("\0")
            if row]
    return {"merge_base": start, "head_sha": data["head_sha"], "files": names,
            "not_shown": [row[2] for row in stat if row[:2] == ["-", "-"]]}


def pages(text: str) -> List[str]:
    """`text` in parts of at most DIFF_PAGE_CODE_POINTS, cut between lines where the line itself fits."""
    out, part, size = [], [], 0
    for line in text.split("\n"):
        line += "\n"
        while line:
            if size + len(line) <= DIFF_PAGE_CODE_POINTS:
                part.append(line)
                size += len(line)
                break
            if part:
                out.append("".join(part))
                part, size = [], 0
            else:
                out.append(line[:DIFF_PAGE_CODE_POINTS])
                line = line[DIFF_PAGE_CODE_POINTS:]
    return out + (["".join(part)] if part else [])


def diff_page(data: Dict[str, Any], page: int) -> str:
    """One page of the change, under a line that says which page of how many it is."""
    start = merge_base(data)
    # Masked before the cut, so a marker cannot hide across two pages.
    parts = pages(markers.mask_markers(_diff(start, data["head_sha"], "--find-renames").rstrip("\n")))
    if not 1 <= page <= len(parts):
        raise joblimits.JobLimit(f"the diff has {len(parts)} page(s), not a page {page}")
    more = f"; the next: --page {page + 1}" if page < len(parts) else ""
    return f"[page {page} of {len(parts)}, from {start} to {data['head_sha']}{more}]\n{parts[page - 1]}"
