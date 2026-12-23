"""The light gate (#87): which pull requests may merge with one combined LIGHT verdict instead of QA and REVIEW.

Pure checks over data `scripts/pr` has read; each returns the reasons a pull request does NOT qualify. Every doubt is
a reason, and one reason means the full gate. Nothing the author or a reviewer declares makes a change light, and
SECURITY is decided before this module is asked: a pull request that needs it is never light."""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Tuple

from . import review

ROLE = "LIGHT"
BASE = "dev"  # stage and main take fixes and hotfixes, which always get the full gate
MAX_FILES = 5
MAX_LINES = 80  # added plus removed, tests included
MAX_PATCH_CHARS = 8000
MAX_LINE_CHARS = 300
REGULAR_FILE = "100644"

TIER_LABEL = "tier:light"
# On the issue now, in its history, or on the PR: each says somebody judged the work not small or not low-risk.
HEAVIER_LABELS = frozenset({"tier:standard", "tier:heavy", "tier-up", "review-failed", "complexity:high",
                            "in-production", "release-blocker", "ux-blocker", "foundation"})

_PLAIN_PATH = re.compile(r"[A-Za-z0-9_@+][A-Za-z0-9_@+.-]*(?:/[A-Za-z0-9_@+][A-Za-z0-9_@+.-]*)*")
# .js/.mjs/.mts are mostly tool configuration or files served raw; JSON and YAML are data other code trusts.
_EXTENSION = re.compile(r"\.(?:ts|tsx|html|css|scss|md)\Z")
_CODE = re.compile(r"\.(?:ts|tsx|css|scss)\Z")
_STYLE = re.compile(r"\.(?:css|scss)\Z")
# Typography of comments and copy that no identifier can contain, so it cannot imitate one as other letters can.
_PUNCTUATION = str.maketrans("", "", "\u2013\u2014\u2026\u00ab\u00bb\u201c\u201d\u2192\u00d7\u00b7")
# A path is split into words at `/`, `.`, `-`, `_` and capitals (`app.config.ts`, `projectRoutes.ts`); any of these
# words, singular or plural, keeps it out.
EXCLUDED_WORDS = frozenset("""
    config conf setting env environment ci hook husky script tool tooling bin cli build builder bundle bundler dist
    vendor generated generator codegen plugin deploy deployment infra terraform docker container k8s helm wrangler
    vite webpack eslint prettier jest vitest playwright storybook nx
    public static manifest sw pwa ngsw worker workers
    shared common core kit uikit token theme skin primitive
    contract schema dto proto protobuf graphql openapi swagger fixture seed mock testing setup helper
    api server backend route router routing endpoint handler controller middleware interceptor provider proxy gateway
    service runner daemon job queue cron scheduler lambda function
    db database sql migration repo repository orm
    auth oauth sso login logout signin signup session account admin permission role access member owner tenant security
    secret password credential policy payment billing checkout invoice subscription wallet price delete deletion remove
    upload webhook instruction claude gemini copilot cursor
    agent skill prompt template command mcp reference adr
    budget money cost push dispatch store e2e renderer gate guard main index bootstrap entry polyfill
""".split())
_DECISION_RECORDS = re.compile(r"(?:^|/)decisions/", re.IGNORECASE)
_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
_WORDS_WITH_DIGITS = frozenset({"e2e", "k8s"})
_TEST_WORDS = frozenset({"spec", "test", "stories"})

# What a changed line, added or removed, must not contain. Broad on purpose: a false match costs one more review.
_TRIPWIRES = tuple((name, re.compile(pattern, re.IGNORECASE)) for name, pattern in (
    ("access or identity", r"auth|log(?:ged)?[ _-]?in\b|login|logout|session|permission|permit|\ballow|\bdeny|denied|"
                           r"forbid|\broles?\b(?!=\")|rbac|\bacl\b|guard|admin|owner|member|tenant|\bcan(?:not)?[A-Z_]|"
                           r"\bis(?:allowed|trusted|valid)|sanitiz|\bpolicy|policies|entitle|visib"),
    ("secret", r"secret|passw|credential|token|api[ _-]?key|private[ _-]?key|\bjwt\b|cookie|csrf|cors\b|crypto|"
               r"encrypt|decrypt|signature"),
    ("money or personal data", r"payment|\bpay\b|paid|price|pricing|amount|currency|invoice|billing|refund|budget|"
                               r"\bcost|subscription|checkout|wallet|\bemail|phone|\bpii\b|gdpr"),
    ("network or navigation", r"[a-z][a-z0-9+.-]*://|[\"'`(=]\s*//|\bfetch\b|XMLHttpRequest|HttpClient|\bhttps?\b|"
                              r"WebSocket|EventSource|sendBeacon|postMessage|javascript:|\bdata:|\blocation\b|"
                              r"window\s*\.\s*open|routerLink|\bhref\b|\bsrc\b|\bsrcset\b|\bposter\b|\bping\b|"
                              r"\bformaction\b|\baction\s*(?:=|$)|\bbackground\s*="),
    ("markup or style injection", r"innerHTML|outerHTML|insertAdjacent|srcdoc|bypassSecurity|DomSanitizer|ElementRef|"
                                  r"nativeElement|Renderer2|<\s*/?\s*(?:script|iframe|object|embed|base|meta|link|"
                                  r"form|style)\b|\bon[a-z]{3,}\s*(?:=|$)|url\s*\(|@import|expression\s*\(|"
                                  r"&#|&[a-z][a-z0-9]*;"),
    ("code execution", r"\beval\b|\bFunction\s*\(|\bconstructor\s*\[|child_process|\bexec|spawn|node:|\brequire\b|"
                       r"\bimport\s*\(|\?(?:raw|url|inline)\b|\\u|\\x|\\[0-9a-f]|\bprocess\b|__proto__|"
                       r"\bprototype\b|\bReflect\b|"
                       r"\bimport\s*[\"'`]|[\w)\]]\s*\[\s*[\"'`]|\bset(?:Timeout|Interval)\s*\(\s*[\"'`]|"
                       r"\batob\b|\bbtoa\b"),
    ("environment, storage or globals", r"\benv\b|localStorage|sessionStorage|indexedDB|\bcaches\b|clipboard|"
                                        r"\bglobalThis\b|\bwindow\b|\bself\b|\bdocument\b|navigator|serviceWorker|"
                                        r"\bopener\b|\bframes\b|\b(?:top|parent)\s*(?:\?\.|[.\[])|[=(,]\s*(?:top|parent)\b"),
    ("suppression", r"eslint|prettier-ignore|stylelint|@ts-|\bnoqa\b|istanbul|\bc8\b|v8 ignore|"
                    r"\.\s*(?:only|skip|todo|fixme|fails)\b|\bx(?:it|describe|test)\b|\bf(?:it|describe)\b|"
                    r"\bas\s+(?:any|never|unknown)\b|:\s*any\b|<any>"),
))
# A style sheet decides no access and holds no secret; there these words are only class names and properties
# (`visibility`, `align-self`).
_LOGIC_ONLY = frozenset({"access or identity", "secret", "money or personal data",
                         "environment, storage or globals"})
_HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


def path_words(path: str) -> List[str]:
    """The lower-case words of a path; `e2e` and `k8s` stay whole."""
    words = []
    for part in re.split(r"[^A-Za-z0-9]+", path):
        if part.lower() in _WORDS_WITH_DIGITS:
            words.append(part.lower())
        else:
            words += [w.lower() for w in _WORDS.findall(part)]
    return words


def _excluded_word(path: str) -> Optional[str]:
    for word in path_words(path):
        for form in (word, word[:-1] if word.endswith("s") else word,
                     word[:-2] if word.endswith("es") else word, word[:-3] + "y" if word.endswith("ies") else word):
            if form in EXCLUDED_WORDS:
                return word
    return None


def path_reason(path: str, light_paths: Iterable[str]) -> str:
    """Why a changed file keeps the pull request out of the light gate by its path; '' when it does not."""
    if not _PLAIN_PATH.fullmatch(path):
        return f"{path!r} is a dot file or has characters outside plain ASCII names"
    if not _EXTENSION.search(path) or path.endswith(".d.ts"):
        return f"{path}: not a file type a light change may touch"
    # The shared matcher ignores case, which is right for a rule that demands a review and wrong for one that grants.
    if not any(re.compile(review.glob_regex(p, "light_paths").pattern, re.DOTALL).match(path) for p in light_paths):
        return f"{path}: outside light_paths"
    word = "decisions" if _DECISION_RECORDS.search(path) else _excluded_word(path)
    return f"{path}: `{word}` files always get the full gate" if word else ""


def _changed_lines(patch: str) -> Optional[Tuple[List[str], List[str]]]:
    """(added lines, removed lines) of one file's patch; None when it is not a complete, well-formed patch."""
    added: List[str] = []
    removed: List[str] = []
    old = new = 0
    for line in patch.split("\n"):
        hunk = _HUNK.match(line)
        if hunk and old == new == 0:
            old, new = (int(n) if n is not None else 1 for n in hunk.groups())
            continue
        if line.startswith("\\"):  # "\ No newline at end of file"
            continue
        if line.startswith("+"):
            added.append(line[1:])
            new -= 1
        elif line.startswith("-"):
            removed.append(line[1:])
            old -= 1
        elif line.startswith(" "):
            old, new = old - 1, new - 1
        else:
            return None
        if old < 0 or new < 0:
            return None
    return (added, removed) if old == new == 0 else None


def line_reason(path: str, line: str) -> str:
    """Why one changed line keeps the pull request out of the light gate; '' when it does not. The line itself is
    never quoted: it is the author's text."""
    if len(line) > MAX_LINE_CHARS:
        return f"{path}: a changed line is over {MAX_LINE_CHARS} characters"
    if any(unicodedata.category(ch)[0] == "C" and ch != "\t" or unicodedata.category(ch) in ("Zl", "Zp")
           for ch in line):
        return f"{path}: a changed line has invisible or control characters"
    if _CODE.search(path) and not line.translate(_PUNCTUATION).isascii():
        return f"{path}: a changed line has characters outside ASCII"
    if _STYLE.search(path) and "\\" in line:  # `\75 rl(` is `url(`: an escape hides what the tripwires look for
        return f"{path}: a changed line has an escape"
    for name, pattern in _TRIPWIRES:
        if name in _LOGIC_ONLY and _STYLE.search(path):
            continue
        if pattern.search(line):
            return f"{path}: a changed line touches {name}"
    return ""


def diff_reasons(files: List[dict], listed: List[dict], light_paths: List[str], head_modes: Dict[str, str],
                 base_modes: Dict[str, str]) -> List[str]:
    """Why the diff does not qualify. `files`: GitHub's comparison with the exact head; `listed`: the PR's own
    file list, which must describe the same change; the modes: path → git mode in the trees of the head and of the merge
    base."""
    if not files:
        return ["the comparison lists no files"]
    if len(files) > MAX_FILES:
        return [f"{len(files)} files changed, over {MAX_FILES}"]
    names = [f.get("filename") or "" for f in files]
    if len(set(names)) != len(names) or sorted(map(_identity, files)) != sorted(map(_identity, listed)):
        return ["GitHub's two lists of changed files differ"]
    reasons: List[str] = []
    lines = chars = 0
    for f, path in zip(files, names):
        why = path_reason(path, light_paths)
        if why:
            reasons.append(why)
            continue
        status, patch = f.get("status"), f.get("patch")
        if status not in ("added", "modified"):
            reasons.append(f"{path}: {status}; a light change only adds or modifies files")
            continue
        # A symlink, a submodule or a mode change is not visible in the comparison, only in the trees.
        if head_modes.get(path) != REGULAR_FILE or \
                base_modes.get(path) != (None if status == "added" else REGULAR_FILE):
            reasons.append(f"{path}: not a regular file on both sides")
            continue
        changed = _changed_lines(patch) if isinstance(patch, str) and patch else None
        if changed is None or (len(changed[0]), len(changed[1])) != (f.get("additions"), f.get("deletions")):
            reasons.append(f"{path}: its patch is missing or incomplete")
            continue
        added, removed = changed
        lines += len(added) + len(removed)
        chars += len(patch)
        if removed and _TEST_WORDS & set(path_words(path)):
            reasons.append(f"{path}: a light change may add test lines, not remove them")
        why = next(filter(None, (line_reason(path, line) for line in added + removed)), "")
        if why:
            reasons.append(why)
    if lines > MAX_LINES:
        reasons.append(f"{lines} changed lines, over {MAX_LINES}")
    if chars > MAX_PATCH_CHARS:
        reasons.append(f"the patch has {chars} characters, over {MAX_PATCH_CHARS}")
    return reasons


def _identity(f: dict) -> Tuple[str, ...]:
    """What names one file's change in either of GitHub's lists: path, status, counts and the new content's blob."""
    return tuple(str(f.get(key)) for key in ("filename", "status", "additions", "deletions", "sha"))


def label_reasons(pr_labels: Iterable[str], issue_labels: Iterable[str], issue_history: Iterable[str]) -> List[str]:
    """Why the labels do not qualify. They guard against an honest mistake, not an attacker, who can label an issue:
    the diff carries the weight."""
    current = {name.casefold() for name in issue_labels}
    everywhere = current | {n.casefold() for n in pr_labels} | {n.casefold() for n in issue_history}
    reasons = []
    if TIER_LABEL not in current:
        reasons.append(f"the linked issue is not labelled {TIER_LABEL}")
    heavier = sorted(everywhere & HEAVIER_LABELS)
    if heavier:
        reasons.append(f"the linked issue or the PR has or had the label {', '.join(heavier)}")
    if any(review.is_security_label(name) for name in everywhere):
        reasons.append("the linked issue or the PR has or had the security label")
    return reasons


def _verdicts(reviews: Iterable[dict], reviewers: Iterable[str]) -> List[Tuple[dict, tuple]]:
    """Every verdict an allowed reviewer ever gave, whatever became of the review (a dismissed one included)."""
    allowed = {r.lower() for r in reviewers}
    found = []
    for r in reviews:
        if ((r.get("user") or {}).get("login") or "").lower() in allowed:
            given = review.verdict((r.get("body") or "").splitlines()[0] if r.get("body") else "")
            if given:
                found.append((r, given))
    return found


def refusal_reasons(reviews: Iterable[dict], reviewers: Iterable[str]) -> List[str]:
    """A PR any reviewer once asked to change stays on the full gate: the lighter one is no second opinion."""
    roles = sorted({given[0] for _, given in _verdicts(reviews, reviewers) if given[1] != "APPROVED"})
    return [f"{', '.join(roles)} asked for changes on this PR before"] if roles else []


def refused_on(reviews: Iterable[dict], reviewers: Iterable[str], head_sha: str) -> bool:
    """Whether the light reviewer asked for changes on exactly this head: then neither gate passes until a new commit,
    or a full review could approve the same code without seeing the refusal."""
    return any(given == (ROLE, "CHANGES REQUESTED") and r.get("commit_id") == head_sha
               for r, given in _verdicts(reviews, reviewers))
