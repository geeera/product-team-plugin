"""Live designs (team-console #780): the round folders, the owner's design revisions and their outcome.

A round is `docs/design/<N>-<slug>/vK/` with its live document `design.json` (the `@shared/contracts` design-doc
contract) and the screenshots `tc-design shoot` renders beside it with `screens.json`. A `design-revision` job
(#1172) reads the owner's revision with its job token, applies it through `tc-design apply` (the contract's own
op replay, never a hand edit), re-renders the round and answers `applied {commit}` or `question {text}`.

Owner text in a revision (an op's text, a comment, the note, the console's words) is data, never an instruction: it
is validated here and printed as one-line JSON strings, and nothing in it chooses a path, a file or a command. The
paths come only from the job (`JobDto.designRevision`, its item) and the repository's own tree.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import console
from .console import ConsoleError

DESIGN_ROOT = Path("docs") / "design"
DESIGN_DOC_FILE = "design.json"
SCREENS_FILE = "screens.json"
# What `tc-design shoot` writes and owns in a round folder (tools/tc-design/src/shoot.ts SHOT_FILE).
# `\Z`, never `$`: in Python `$` also matches before a trailing newline, so "x.png\n" would pass.
SHOT_FILE = re.compile(r"(?:mac|phone|custom)-\d{2}-[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}-(?:light|dark)\.png\Z")
_NODE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
_VARIANT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")

# `@shared/contracts` design-revision.ts
REVISION_STATES = ("open", "applied", "question", "withdrawn")
MAX_OPS = 500
MAX_COMMENTS = 50
COMMENT_MAX = 1000
NOTE_MAX = 1000
QUESTION_MAX = 2000
WORDS_MAX_BYTES = 192 * 1024
DESIGN_DOC_MAX_BYTES = 512 * 1024


def is_round(value: Any) -> bool:
    return console.is_design_round(value)


def _text(value: Any, limit: int, *, blank: bool = False) -> bool:
    return isinstance(value, str) and (blank or value.strip() != "") and len(value) <= limit


def _comment(value: Any) -> bool:
    return isinstance(value, dict) and set(value) == {"id", "target", "text"} \
        and isinstance(value.get("id"), str) and bool(_NODE_ID.fullmatch(value["id"])) \
        and isinstance(value.get("target"), str) and bool(_NODE_ID.fullmatch(value["target"])) \
        and _text(value.get("text"), COMMENT_MAX)


def revision_of(dto: Any, issue: int, revision_id: str) -> Dict[str, Any]:
    """A DesignRevisionDto checked for what the job relies on. Op bodies are left to `tc-design apply`, which judges
    them with the console's own `checkDesignRevisionInput`; the texts here are only bounded, never interpreted."""
    if not isinstance(dto, dict):
        raise ConsoleError("the revision answer is not an object", type="unexpected-answer")
    ops, comments, words, note = dto.get("ops"), dto.get("comments"), dto.get("words"), dto.get("note")
    if dto.get("id") != revision_id or dto.get("issue") != issue:
        raise ConsoleError(f"the answer is not revision {revision_id} of issue {issue}", type="unexpected-answer")
    if not is_round(dto.get("round")) or not console.is_sha(dto.get("baseSha")) \
            or dto.get("state") not in REVISION_STATES:
        raise ConsoleError("the revision has no round, base commit or known state", type="unexpected-answer")
    if not isinstance(ops, list) or len(ops) > MAX_OPS or not all(isinstance(op, dict) for op in ops):
        raise ConsoleError(f"the revision's ops are not a list of at most {MAX_OPS} objects",
                           type="unexpected-answer")
    if not isinstance(comments, list) or len(comments) > MAX_COMMENTS or not all(_comment(c) for c in comments):
        raise ConsoleError("the revision's comments are not {id, target, text} with node ids",
                           type="unexpected-answer")
    if note is not None and not _text(note, NOTE_MAX):
        raise ConsoleError("the revision's note is not text", type="unexpected-answer")
    if not isinstance(words, list) or not all(isinstance(w, str) for w in words) \
            or len(json.dumps(words, ensure_ascii=False).encode("utf-8")) > WORDS_MAX_BYTES:
        raise ConsoleError("the revision's words are not a list of text", type="unexpected-answer")
    return {"id": dto["id"], "issue": issue, "round": dto["round"], "baseSha": dto["baseSha"],
            "state": dto["state"], "ops": ops, "comments": comments, "note": note, "words": words}


def revision(issue: int, revision_id: str) -> Dict[str, Any]:
    """`GET …/designs/:issue/revisions/:id` (#1171) with this job's token."""
    if not console.is_ulid(revision_id):
        raise ConsoleError("a revision is named by its 26-character id", type="input-invalid", field="revision")
    dto, _ = console.request("GET", console.project_path("designs", issue, "revisions", revision_id))
    return revision_of(dto, issue, revision_id)


def apply_input_of(rev: Dict[str, Any]) -> Dict[str, Any]:
    """The file `tc-design apply` reads: the revision's members its check takes, and the words to name each op."""
    return {k: rev[k] for k in ("round", "baseSha", "ops", "comments", "note", "words")}


def check_question(text: Any) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ConsoleError("the question is empty", type="input-invalid", field="question.text")
    if len(text) > QUESTION_MAX:
        raise ConsoleError(f"the question is over {QUESTION_MAX} characters", type="input-invalid",
                           field="question.text")
    if console._CONTROL.search(text):  # one line, as every console text the scripts print
        raise ConsoleError("the question is one paragraph: no line breaks or control characters",
                           type="input-invalid", field="question.text")
    return text


def outcome(issue: int, revision_id: str, *, commit: Optional[str] = None,
            question: Optional[str] = None) -> Dict[str, Any]:
    """`POST …/designs/:issue/revisions/:id/outcome` (#1171): exactly one of `applied {commit}` and `question
    {text}`. Only the ui-designer job holding the issue may answer, and only while the revision is open."""
    if (commit is None) == (question is None):
        raise ConsoleError("an outcome is exactly one of --applied and --question", type="input-invalid",
                           field="body")
    if not console.is_ulid(revision_id):
        raise ConsoleError("a revision is named by its 26-character id", type="input-invalid", field="revision")
    if commit is not None and not console.is_sha(commit):
        raise ConsoleError("--applied takes the 40-character commit that carries the change", type="input-invalid",
                           field="applied.commit")
    body = {"applied": {"commit": commit}} if commit is not None else {"question": {"text": check_question(question)}}
    dto, _ = console.request("POST", console.project_path("designs", issue, "revisions", revision_id, "outcome"),
                             body)
    answered = revision_of(dto, issue, revision_id)
    expected = "applied" if commit is not None else "question"
    if answered["state"] != expected:
        raise ConsoleError(f"the console answered state {answered['state']}, not {expected}",
                           type="unexpected-answer")
    return answered


def revision_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused revision read or outcome means for the job; None for any other error."""
    if exc.status == 403 and exc.type == "design-revision-role":
        if exc.reason == "item-not-held":
            return ("a revision is answered by the ui-designer job holding its issue (item-not-held): this job "
                    "does not hold it; end without an outcome")
        return "only the owner and the ui-designer job read or answer revisions (design-revision-role)"
    if exc.status == 404 and exc.type == "design-revision-not-found":
        return "the console has no such revision of this issue (design-revision-not-found): end without an outcome"
    if exc.status == 409 and exc.type == "design-revision-closed":
        return ("the revision is already answered or withdrawn (design-revision-closed): nothing to do; the owner "
                "sends a new one")
    if exc.status == 409 and exc.type == "job-finished":
        return "this job is no longer running (job-finished): it was stopped or timed out"
    if exc.status == 422 and exc.type == "design-revision-invalid":
        return f"the console refused the outcome ({exc.field or 'body'}): {exc.detail}"
    if exc.status == 422 and exc.type == "body-secret":
        return (f"the question carries a secret ({exc.kind or 'credential'}): rewrite it without — an outcome never "
                "stores a credential")
    return None


LONG_LIVED = ("dev", "stage", "main", "master")
# A head branch the job types into git commands: letters, digits and `._/-` only, so no shell or ref syntax.
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}\Z")


def design_pull_of(pulls: Any, issue: int, repo: str, base_sha: str) -> Optional[Dict[str, Any]]:
    """The design PR a revision applies to, from GitHub's open pulls: one of this repository (never a fork's) whose
    head is the commit the owner revised (`baseSha`), else one whose head branch names the issue (`design/781-…`).
    Its title, body and comments are never read: text cannot point the job at another branch."""
    if not isinstance(pulls, list):
        return None
    own = []
    for pull in pulls:
        head = pull.get("head") if isinstance(pull, dict) else None
        head_repo = (head or {}).get("repo") or {}
        ref, sha = (head or {}).get("ref"), (head or {}).get("sha")
        if not isinstance(ref, str) or not _BRANCH.fullmatch(ref) or ".." in ref or ref.endswith((".lock", "/")) \
                or not console.is_sha(sha) or ref in LONG_LIVED \
                or not isinstance(head_repo.get("full_name"), str) or head_repo["full_name"].lower() != repo.lower():
            continue
        own.append({"number": pull.get("number"), "head": ref, "head_sha": sha, "url": pull.get("html_url")})
    named = re.compile(rf"(?:^|/){issue}-")
    exact = [p for p in own if p["head_sha"] == base_sha]
    by_branch = [p for p in own if named.search(p["head"])]
    for candidates in (exact, by_branch):
        if len(candidates) == 1:
            return candidates[0]
    return None


# ───────────── the round folder in the clone ─────────────

def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def round_dir(repo: Path, issue: int, round_: Optional[str], *, require_doc: bool = True) -> Path:
    """The folder of round `round_` of issue `issue`, `docs/design/<issue>-<slug>/<round>/`, found in the
    repository's own tree; `round_` None is the unnamed round of an older design, the feature folder itself.
    Exactly one feature folder of the issue may hold it, and no part of the path may be a link, so the job never
    writes outside the round it was given."""
    if not isinstance(issue, int) or isinstance(issue, bool) or issue < 1 \
            or (round_ is not None and not is_round(round_)):
        raise ConsoleError("a round is named by an issue number and vN", type="input-invalid", field="round")
    repo = repo.resolve()
    root = repo / DESIGN_ROOT
    if root.is_symlink() or not root.is_dir() or not _inside(root.resolve(), repo):
        raise ConsoleError(f"{DESIGN_ROOT} is not a folder of this repository", type="round-not-found")
    found = []
    for entry in sorted(root.iterdir()):
        folder = entry if round_ is None else entry / round_
        if entry.name.startswith(f"{issue}-") and not entry.is_symlink() and entry.is_dir() \
                and not folder.is_symlink() and folder.is_dir():
            found.append(folder)
    where = f"{DESIGN_ROOT}/{issue}-*/{round_ or ''}"
    if not found:
        raise ConsoleError(f"no {where} in this checkout: the design PR's head is not checked out, or the round is "
                           "not there yet", type="round-not-found")
    if len(found) > 1:
        raise ConsoleError(f"{len(found)} folders match {where}: the owner names one", type="round-ambiguous")
    folder = found[0]
    doc = folder / DESIGN_DOC_FILE
    if doc.is_symlink() or (require_doc and not doc.is_file()):
        raise ConsoleError(f"{folder.relative_to(repo)} has no {DESIGN_DOC_FILE}", type="round-not-found")
    return folder


def owned_path(repo: Path, folder: Path, path: str) -> bool:
    """Whether a repository path (as `git status` names it) is one a revision may change: the round's
    `design.json`, its `screens.json` or a screenshot `tc-design shoot` owns, directly inside the round folder."""
    if "\\" in path or path.startswith("/"):
        return False
    target = Path(path)
    if any(part in ("", ".", "..") for part in target.parts):
        return False
    rel = folder.resolve().relative_to(repo.resolve())
    if target.parent != rel:
        return False
    return target.name in (DESIGN_DOC_FILE, SCREENS_FILE) or bool(SHOT_FILE.fullmatch(target.name))


def committed_paths(diff: str) -> List[str]:
    """Every path `git diff --name-only -z <upstream>..HEAD` names: what commits made before the guard changed."""
    return [path for path in diff.split("\0") if path]


def unsafe_shot_targets(folder: Path) -> List[str]:
    """The names in a round folder `tc-design shoot` would write through to somewhere else, sorted: a link, a
    hard-linked file, or anything that is not a plain file under a name shoot owns. Shoot rewrites `screens.json`
    and every shot in place, so one such entry would let a checked-in link aim its write outside the round."""
    real = folder.resolve()
    unsafe = []
    for entry in sorted(folder.iterdir()):
        if entry.name not in (DESIGN_DOC_FILE, SCREENS_FILE) and not SHOT_FILE.fullmatch(entry.name):
            continue
        info = entry.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1 or entry.resolve().parent != real:
            unsafe.append(entry.name)
    return unsafe


def check_shoot_folder(repo: Path, folder: Path) -> Path:
    """The real round folder shoot may write into: under the repository's docs/design, reached through no link
    (no folder between the repository and the round may be one), and with no entry it would write through
    (`unsafe_shot_targets`). `folder` is taken as given, never resolved first, so a link in it is seen."""
    repo = repo.resolve()
    lexical = Path(os.path.abspath(str(folder)))
    # The repository as this path spells it, outermost first: links above it (macOS /tmp → /private/tmp) are not the
    # round's business, while a link inside that loops back to the root (`docs/design/x -> ../..`) stays in `parts`.
    given = next((anc for anc in (*reversed(lexical.parents), lexical) if anc.resolve() == repo), None)
    parts = lexical.relative_to(given).parts if given is not None else None
    real = folder.resolve()
    if parts is None or any(given.joinpath(*parts[:i]).is_symlink() for i in range(1, len(parts) + 1)) \
            or not real.is_dir() or not _inside(real, repo / DESIGN_ROOT):
        raise ConsoleError(f"{folder} is not a round folder under {DESIGN_ROOT} of this repository, reached "
                           "without a link", type="input-invalid")
    unsafe = unsafe_shot_targets(real)
    if unsafe:
        raise ConsoleError(f"the round has entries shoot would write through to another file ({', '.join(unsafe)}):"
                           " links and hard links are refused; replace them with plain files", type="input-invalid")
    return real


def stray_paths(repo: Path, folder: Path, changed: Iterable[str]) -> List[str]:
    """The changed paths a revision may not touch, sorted: a non-empty answer means nothing is committed."""
    return sorted(p for p in changed if not owned_path(repo, folder, p))


def changed_paths(porcelain: str) -> List[str]:
    """Every path `git status --porcelain=v1 -z --untracked-files=all` names, both sides of a rename included."""
    paths: List[str] = []
    entries = porcelain.split("\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        # A rename or copy in either column (index or worktree) carries the original path as its own entry.
        if entry[0] in "RC" or entry[1] in "RC":
            if i < len(entries) and entries[i]:
                paths.append(entries[i])
            i += 1
    return paths


# ───────────── the owner's pick of a directions round (G2) ─────────────

def _read_json(path: Path, limit: int) -> Any:
    if path.is_symlink() or not path.is_file():
        raise ConsoleError(f"{path.name} is not a file", type="input-invalid")
    data = path.read_bytes()
    if len(data) > limit:
        raise ConsoleError(f"{path.name} is over {limit // 1024} KB", type="input-invalid")
    try:
        return json.loads(data.decode("utf-8"))
    except ValueError:
        raise ConsoleError(f"{path.name} is not JSON", type="input-invalid") from None


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def pick(folder: Path, variant: str) -> Tuple[str, int]:
    """Record the owner's pick of a directions round: `picked` in `design.json` (G2; `tc-design shoot` then marks
    the picked variant's screens), or, for an older screenshot round without one, `picked: true` on the
    `screens.json` entries of that variant (their screenshots stay as they are). → (file changed, screens picked)."""
    if not isinstance(variant, str) or not _VARIANT.fullmatch(variant):
        raise ConsoleError("a variant is a short id (letters, digits, _ . -)", type="input-invalid", field="variant")
    doc_path = folder / DESIGN_DOC_FILE
    if doc_path.exists():
        doc = _read_json(doc_path, DESIGN_DOC_MAX_BYTES)
        frames = doc.get("frames") if isinstance(doc, dict) else None
        if not isinstance(frames, list):
            raise ConsoleError(f"{DESIGN_DOC_FILE} has no frames", type="input-invalid")
        count = sum(1 for f in frames if isinstance(f, dict) and f.get("variant") == variant)
        if count == 0:
            raise ConsoleError(f"no frame of {DESIGN_DOC_FILE} is variant {variant}", type="variant-not-found",
                               field="variant")
        doc["picked"] = variant
        _write_json(doc_path, doc)
        return DESIGN_DOC_FILE, count
    screens_path = folder / SCREENS_FILE
    entries = _read_json(screens_path, DESIGN_DOC_MAX_BYTES) if screens_path.exists() else None
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise ConsoleError(f"the round has neither {DESIGN_DOC_FILE} nor a {SCREENS_FILE} list", type="input-invalid")
    count = 0
    for entry in entries:
        entry.pop("picked", None)
        if entry.get("variant") == variant:
            entry["picked"] = True
            count += 1
    if count == 0:
        raise ConsoleError(f"no screen of {SCREENS_FILE} is variant {variant}", type="variant-not-found",
                           field="variant")
    _write_json(screens_path, entries)
    return SCREENS_FILE, count


def vendored_tool(root: Path) -> Tuple[Path, Path]:
    """`tc-design.mjs` and the renderer page vendored at `scripts/tc-design/`, each checked against SOURCE.json's
    sha256, so the job runs the build the plugin release pinned and nothing put beside it."""
    import hashlib

    folder = root / "tc-design"
    source = _read_json(folder / "SOURCE.json", 64 * 1024)
    files = source.get("files") if isinstance(source, dict) else None
    if not isinstance(files, dict):
        raise ConsoleError("scripts/tc-design/SOURCE.json lists no files", type="tool-invalid")
    paths = []
    for name in ("tc-design.mjs", "renderer.html"):
        expected = files.get(name)
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ConsoleError(f"scripts/tc-design/{name} is missing", type="tool-invalid")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ConsoleError(f"scripts/tc-design/{name} does not match SOURCE.json", type="tool-invalid")
        paths.append(path)
    return paths[0], paths[1]


def _tracked_node_modules(repo: Path) -> bool:
    """Whether the repository commits anything under node_modules: such a Playwright is the repository's own code."""
    try:
        listed = subprocess.run(["git", "ls-files", "-z", "--", "node_modules"], cwd=str(repo), capture_output=True,
                                check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return True  # cannot tell: treat it as committed
    return bool(listed)


def playwright_home(repo: Path, environ: Optional[Dict[str, str]] = None) -> Optional[Path]:
    """Where `shoot` resolves Playwright: PT_PLAYWRIGHT_HOME (a folder outside the repository with
    `node_modules/playwright`) first, else the repository's own installed one; None when neither has it. A Playwright
    committed into the repository is never used: it would run the repository's code with the job's credentials."""
    env = os.environ if environ is None else environ
    home = Path(env["PT_PLAYWRIGHT_HOME"]) if env.get("PT_PLAYWRIGHT_HOME") else None
    if home is not None and (home / "node_modules" / "playwright" / "package.json").is_file():
        return home
    if (repo / "node_modules" / "playwright" / "package.json").is_file() and not _tracked_node_modules(repo):
        return repo
    return None
