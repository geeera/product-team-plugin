"""The commands the team console's runner lets each kind of job run (team-console#1567, the architect's lists; `chat`:
apps/runner/src/claude/prompts.ts `CHAT_COMMANDS`), and how the commands a job skill names are read out of its text.

A list maps each entry to whether it takes further arguments (`…:*` in the runner's rules). The skills are read as the
runner's job sees them, in the vendored copy, where `${CLAUDE_PLUGIN_ROOT}` is `.claude/product-team`.
"""
import re
import sys
from pathlib import Path
from typing import Dict, Iterator, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from ptlib import vendoring  # noqa: E402

SCRIPTS = f"{vendoring.HOME}/scripts"
PR, B, DS, CH, F = (f"{SCRIPTS}/{name}" for name in ("pr", "backlog", "design", "chat", "files"))


def entries(script: str, exact=(), any_arguments=()) -> Dict[str, bool]:
    out = {f"{script} {name}": False for name in exact}
    out.update({f"{script} {name}": True for name in any_arguments})
    return out


CHAT = {**entries(CH, exact=("unanswered", "progress", "reply --body-file -"), any_arguments=("thread",)),
        **entries(B, any_arguments=("show", "list"))}
# `chat act` is this plugin's addition, which the runner's list must carry before a runner can use it.
CHAT_SKILL = {**CHAT, f"{CH} act --body-file -": False}

ORCHESTRATE = {
    **entries(PR, any_arguments=("view", "checks", "gate", "list", "reviews", "follow-ups", "merge",
                                 "request-reviews")),
    **entries(B, exact=("job", "next", "marker"), any_arguments=("children", "list", "show", "move", "label", "link", "create",
                                                      "dispatch")),
}

# Reads at the pull request's head that the Claude CLI allows without a rule.
GIT_READS = {"git show": True, "git grep": True, "git log": True}

REVIEW = {
    **entries(PR, any_arguments=("view", "diff", "files", "checks", "review-context", "security-check", "review")),
    **entries(B, exact=("job", "marker"), any_arguments=("show",)),
}

TASK = {
    "npm ci": False,
    **{f"npx --no-install nx {name}": True for name in ("run-many -t", "affected -t", "lint", "typecheck", "test", "build",
                                                        "e2e")},
    **{f"git {name}": True for name in ("switch -c", "merge --no-edit --", "add --", "rm --", "mv --")},
    **entries(PR, any_arguments=("commit", "push", "create", "link-pr", "view", "checks", "reviews")),
    **entries(B, exact=("job", "next", "marker"), any_arguments=("show", "move", "comment")),
}

DESIGN_REVISION = {
    **entries(DS, any_arguments=("job", "pr", "guard", "apply", "revision", "locate", "check", "shoot", "outcome")),
    "git add": True,
    "git rev-parse HEAD": False,
    **entries(PR, any_arguments=("commit", "push", "view")),
}

# This plugin's addition (team-console#1555), which the runner's `review` and `task` lists must carry before such a job
# can open an attached file.
FILES = entries(F, any_arguments=("list", "get"))

# Each job skill: its list, and the commands it may name beside the list (the CLI's own reads).
KINDS = {
    "orchestrate": (ORCHESTRATE, {}),
    "review": ({**REVIEW, **FILES}, GIT_READS),
    "task": ({**TASK, **FILES}, {}),
}

# A span or a fenced line that starts with one of these is a command; anything else is prose.
PROGRAMS = {"git", "npm", "npx", "node", "gh", "curl", "cd", "mkdir", "rm", "python3", "python", "bash", "sh", "env",
            "export"}
FENCE = re.compile(r"^ *```[a-z]*\n(.*?)^ *```", re.S | re.M)
SPAN = re.compile(r"`([^`\n]+(?:\n[^`\n]+)?)`")
ALIAS = re.compile(r"`([A-Z]{1,2})`\s*=\s*`(" + re.escape(SCRIPTS) + r"/[a-z-]+)`")
HEREDOC = re.compile(r" <<'([A-Za-z0-9_]+)'$")
PLACEHOLDER = re.compile(r"<[^<>]+>")
# Shell beyond one plain command: chaining, pipes, redirects, substitution, an environment prefix.
SHELL = re.compile(r"[;|&`]|\$\(|\$\{|>|<|^[A-Za-z_][A-Za-z0-9_]*=")
REFUSED = "**Refused in this job**"


def vendored(skill: str) -> str:
    """The skill's text as the vendored copy in a product repository carries it."""
    rel = f".claude/skills/{skill}/SKILL.md"
    return vendoring.rewrite((ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8"), rel)


def _paragraphs(text: str) -> List[str]:
    """Bullets and paragraphs outside fences, each with its continuation lines."""
    out: List[str] = []
    for line in FENCE.sub("", text).splitlines():
        if not line.strip() or re.match(r" {0,3}(?:[-*] |\d+\. |#)", line) or not out:
            out.append(line)
        else:
            out[-1] += "\n" + line
    return out


def refused_spans(text: str) -> List[str]:
    """The spans of the skill's *Refused in this job* paragraph: named only to be left alone."""
    return [" ".join(s.split()) for p in _paragraphs(text) if REFUSED in p for s in SPAN.findall(p)]


def _expand(line: str, aliases: Dict[str, str]) -> Optional[str]:
    """`line` as the command the job runs, or None when it is not a command."""
    line = " ".join(line.split())
    head, _, rest = line.partition(" ")
    if head in aliases:
        return f"{aliases[head]} {rest}".strip() if rest else None  # a bare `PR` names the alias, not a command
    if head.startswith(SCRIPTS + "/"):
        return line if rest else None  # a bare path defines an alias
    if head in PROGRAMS:
        return line
    return None


def commands(text: str, fenced_only: bool = False) -> Iterator[str]:
    """Every command the skill's fences and inline spans name (here-document bodies and the refused paragraph
    excepted), aliases written out and a here-document's opening cut off; only the fences' with `fenced_only`."""
    aliases = dict(ALIAS.findall(text))
    for block in FENCE.findall(text):
        marker = None
        lines = block.splitlines()
        for at, line in enumerate(lines):
            if marker is not None:
                marker = None if line.strip() == marker else marker
                continue
            opening = HEREDOC.search(line.rstrip())
            command = _expand(HEREDOC.sub("", line.rstrip()), aliases)
            if command:
                yield command
            # An opening without its closing line is one entry of a command list: the next line is a command again.
            if opening and any(later.strip() == opening.group(1) for later in lines[at + 1:]):
                marker = opening.group(1)
    if fenced_only:
        return
    for paragraph in _paragraphs(text):
        if REFUSED in paragraph:
            continue
        for span in SPAN.findall(paragraph):
            command = _expand(span, aliases)
            if command:
                yield command


def allowed_as(command: str, allowed: Dict[str, bool]) -> Optional[str]:
    """The entry of `allowed` that `command` runs under, or None: exact, or the entry plus arguments where it takes
    them. A command that holds shell syntax beyond its placeholders is never allowed."""
    if SHELL.search(PLACEHOLDER.sub("x", command)):
        return None
    for entry, any_arguments in allowed.items():
        if command == entry or (any_arguments and command.startswith(entry + " ")):
            return entry
    return None
