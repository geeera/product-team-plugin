"""What the scripts accept inside a console job (team-console#1567).

The runner lets a job call these scripts by prefix, with any arguments, so the arguments are held here: long text comes
on standard input, files stay where the job's own files are, and `pr commit`, `pr merge`, `pr push` and `pr create`
take what the job skills use. Outside a job nothing here refuses anything.
"""
from __future__ import annotations

import errno
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import console, gh, markers, picker, review, teamconfig

STDIN = "-"
MERGE_METHOD = "squash"


class JobLimit(ValueError):
    """A call the scripts refuse in a console job; the text says what to use instead."""


def in_job() -> bool:
    return teamconfig.in_job() or bool(os.environ.get("TC_JOB_ID", "").strip())


# Text

def read_text(path: str, option: str) -> str:
    """The text `option` names: `-` is standard input; a path is read outside a console job only. OSError as open()."""
    if path == STDIN:
        data = sys.stdin.buffer.read()
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise JobLimit(f"{option} -: the text on standard input is not UTF-8") from None
    if in_job():
        raise JobLimit(f"{option} takes `-` in a console job: pass the text on standard input")
    with open(path, encoding="utf-8") as f:
        return f.read()


def read_body(path: str, option: str) -> str:
    """`read_text`, for text a job sends on: one holding an end marker is refused. A here-document that did not end
    where it should carries its marker, so a half-sent or overlong text never leaves the job."""
    text = read_text(path, option)
    if in_job():
        try:
            markers.refuse_marker(text, option)
        except console.ConsoleError as exc:
            raise JobLimit(f"{option}: {exc.detail}") from None
    return text


def body_of(body: Optional[str], body_file: Optional[str]) -> Optional[str]:
    """The text of `--body` or `--body-file`, None without either; a console job gives it on standard input only."""
    if in_job() and body is not None:
        raise JobLimit("--body is not taken in a console job: pass the text on standard input with `--body-file -`")
    return read_body(body_file, "--body-file") if body_file else body


def check_arguments(args: List[str]) -> None:
    """A title, a reason or a commit message of a console job is held to the rule of its text: no end marker."""
    if not in_job():
        return
    for arg in args:
        try:
            markers.refuse_marker(arg, "argument")
        except console.ConsoleError as exc:
            raise JobLimit(f"an argument: {exc.detail}") from None


def shown(value: Any) -> Any:
    """What a script prints from GitHub: in a console job with marker-shaped text masked, as the console's rows are."""
    return markers.mask_markers(value) if in_job() else value


# Files

def _inside(path: Path, root: Path) -> bool:
    return root in path.parents


def temp_folder() -> Path:
    """The folder for temporary files; in a console job the one TMPDIR names, never the machine's shared one, with its
    links resolved (on macOS the usual TMPDIR is reached through one)."""
    if not in_job():
        return Path(tempfile.gettempdir())
    folder = Path(os.environ.get("TMPDIR", ""))
    if not folder.is_absolute() or not folder.is_dir():
        raise JobLimit("TMPDIR does not name this console job's temp folder: no file is read or written there")
    return folder.resolve()


def temp_file(path: str, option: str) -> Path:
    """`path` with every link resolved; in a console job it must then lie in the job's temp folder."""
    resolved = Path(path).resolve()
    if in_job() and not _inside(resolved, temp_folder()):
        raise JobLimit(f"{option} names a file outside the temp folder: in a console job leave it out, or name one "
                       "there")
    return resolved


def write_temp_file(path: Path, option: str, text: str) -> None:
    """Write `text` to a path `temp_file` returned. In a console job a link put there since then is refused, in the
    folders by resolving again and in the last component by the open itself, and so is anything but a plain file of one
    name; an existing file is emptied only after that."""
    if not in_job():
        path.write_text(text, encoding="utf-8")
        return
    # Checked here, not through temp_file: its advice names an option, and `option` may be a default file.
    resolved = path.resolve()
    if resolved != path or not _inside(resolved, temp_folder()):
        raise JobLimit(f"{option}: {path} became a link: nothing is written")
    try:
        # O_NONBLOCK: a FIFO or a socket fails here (ENXIO) instead of waiting for a reader.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError as exc:
        if exc.errno == errno.ENXIO:
            raise JobLimit(f"{option}: {path} is not a plain file of its own: nothing is written") from None
        raise JobLimit(f"{option}: {path} cannot be written ({exc.strerror})") from None
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise JobLimit(f"{option}: {path} is not a plain file of its own: nothing is written")
        os.ftruncate(fd, 0)
        f.write(text)


def clone_file(path: str, root: Path) -> None:
    """Refuse, in a console job, a file that is not in this clone once every link is resolved."""
    if in_job() and not _inside(Path(path).resolve(), root.resolve()):
        raise JobLimit(f"{path} is not a file of this clone: in a console job only the clone's own files are taken")


# `pr commit` and `pr merge`

_COMMIT_FLAGS = {"-a", "--all", "-q", "--quiet", "--amend", "--no-edit", "--allow-empty"}
_SHORT_MESSAGE = re.compile(r"-[aq]*m(.*)", re.DOTALL)


def check_commit(args: List[str]) -> None:
    if not in_job():
        return
    options = args[:args.index("--")] if "--" in args else args  # only paths follow `--`
    has_message = False
    i = 0
    while i < len(options):
        arg = options[i]
        short = _SHORT_MESSAGE.fullmatch(arg)
        if arg == "--message" or (short and not short.group(1)):
            i += 1
            if i == len(options):
                raise JobLimit(f"pr commit: {arg} needs the message")
            has_message = True
        elif short or arg.startswith("--message="):
            has_message = True
        elif arg not in _COMMIT_FLAGS:
            raise JobLimit(f"pr commit: {arg.split('=', 1)[0]} is not taken in a console job: give the message with "
                           f"-m; besides it only {', '.join(sorted(_COMMIT_FLAGS))} and paths after `--`")
        i += 1
    # Without a message git opens an editor, which a job does not have.
    if not has_message and not {"--amend", "--no-edit"} <= set(options):
        raise JobLimit("pr commit: a commit in a console job needs the message: -m \"…\", or --amend --no-edit")


def check_merge(method: str, ci_only: bool) -> None:
    if in_job() and (ci_only or method != MERGE_METHOD):
        raise JobLimit(f"pr merge: in a console job only `--method {MERGE_METHOD}`, with or without --delete-branch, "
                       "behind the review gate")


# `pr push` and `pr create` of a `task` job

def task_job(opening: bool = False) -> Optional[Dict[str, Any]]:
    """`{number, key, issue, given}` of a `task` job's one item; None outside a job and for a `design-revision` job,
    which pushes its design branch and, `opening` a pull request, is refused. No other kind pushes or opens a pull
    request. A job or an item that cannot be read raises ConsoleError: the caller then pushes nothing."""
    if not in_job():
        return None
    dto = console.job(console.job_id())
    if dto["kind"] == "design-revision":
        if opening:
            raise JobLimit("a design-revision job opens no pull request: it pushes the branch of its design PR")
        return None
    if dto["kind"] != "task":
        raise JobLimit(f"a {dto['kind']} job pushes nothing: only `task` and `design-revision` jobs push a branch or "
                       "open a pull request")
    if len(dto["items"]) != 1:
        raise JobLimit("this task job does not name exactly one item: nothing is pushed or opened")
    number = dto["items"][0]
    item = console.get_item(number)
    key = review.item_ref(console.text_of(item, "key") or "")
    if item.get("number") != number or not key or "-" not in key:
        raise JobLimit(f"the console's item {number} has no key: nothing is pushed or opened")
    return {"number": number, "key": key, "issue": console.as_issue(item), "given": console.job_payload(dto) or {}}


def rework_of(pr_number: int) -> bool:
    """Whether this is a `task` job, which reads the verdicts on its own item's pull request only: any other number is
    a JobLimit, and so is a `review` job. False outside a job and for every other kind. An unreadable job or link raises ConsoleError."""
    if not in_job():
        return False
    dto = console.job(console.job_id())
    if dto["kind"] == "review":
        raise JobLimit("a review job does not read the pull request's reviews: `pr view` gives its role's own earlier "
                       "verdicts")
    if dto["kind"] != "task":
        return False
    linked = {row.get("number") for row in console.pr_items(pr_number)["items"]}
    if len(dto["items"]) != 1 or dto["items"][0] not in linked:
        raise JobLimit(f"PR #{pr_number} is not linked to this task job's item: its reviews are not read here")
    return True


def _linked_to(repo: str, branch: str, number: int) -> bool:
    """Whether `branch` is the head of an open pull request of `repo` that the console links to item `number`."""
    owner = repo.split("/", 1)[0]
    for pull in gh.api_list(f"repos/{repo}/pulls?state=open&head={owner}:{branch}&per_page=100"):
        head = pull.get("head") or {}
        if head.get("ref") == branch and (head.get("repo") or {}).get("full_name") == repo \
                and any(row.get("number") == number for row in console.pr_items(pull["number"])["items"]):
            return True
    return False


def check_task_branch(job: Optional[Dict[str, Any]], repo: str, branch: str) -> None:
    """A task job works on `<prefix>/<its item>-…`, or on the branch of a pull request already linked to its item."""
    if job is None:
        return
    prefix = branch.split("/", 1)[0]
    given = job["given"]
    # A rework stays on its pull request's branch, whatever prefix the step named.
    wanted = [given["branch_prefix"]] if given.get("branch_prefix") and not given.get("pr") \
        else list(console.CHILD_BRANCH_PREFIXES)
    if prefix in wanted and review.names_item(review.item_refs(branch, branch_only=True), job["key"]):
        return
    if _linked_to(repo, branch, job["number"]):
        return
    raise JobLimit(f"this task job is for {job['key']}: it works on {'|'.join(wanted)}/{job['key'].lower()}-<slug>, or "
                   f"on the branch of a pull request linked to {job['key']}, not on {branch!r}")


def check_task_base(job: Optional[Dict[str, Any]], base: str, head: str) -> None:
    """The base the console gave the task job. While the console does not send it (`console.job_payload`): `main` from
    hotfix/ for a production bug, else `dev`, or `stage` from fix/ (what `picker` plans)."""
    if job is None:
        return
    given = job["given"].get("base")
    prefix = head.split("/", 1)[0]
    if given:
        allowed = base == given
    elif picker.is_hotfix(job["issue"]):
        allowed = (base, prefix) == ("main", "hotfix")
    else:
        allowed = base == "dev" or (base, prefix) == ("stage", "fix")
    if not allowed:
        raise JobLimit(f"this task job may not open a pull request from {head!r} into {base!r}: the base is "
                       f"{given or 'the one `backlog next` plans for ' + job['key']}")
