"""The review gate: which independent verdicts a PR needs before it may merge, and whether it has them."""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

ROLES = ("QA", "REVIEW", "SECURITY")
SECURITY_LABEL = "security"  # an item carrying it needs SECURITY on every PR linked to it


def is_security_label(name: str) -> bool:
    """Whether a label in an item's history was `security` in any case (#72). `security_reasons` itself matches the
    exact name, as the gate contract with the console pins (`Security` is not it); a label renamed to `Security`
    still fails the out-of-job gate closed, because its history keeps the old name."""
    return (name or "").casefold() == SECURITY_LABEL
# The whole first line must be the verdict: "QA: APPROVED (conditional on CI)" is not an approval.
_VERDICT = re.compile(r"^\s*(QA|REVIEW|SECURITY):\s*(APPROVED|CHANGES REQUESTED)\s*$", re.IGNORECASE)

# Paths whose change makes a security review mandatory. Broad on purpose: a false positive costs one review,
# a false negative ships an unreviewed auth or payment change.
SENSITIVE = re.compile(
    r"(^|[/_.-])(auth(?![a-z])|oauth|sso|login|session|token(?!s[./])|jwt|password|passwd|credential|secret|"
    r"crypto|encrypt|permission|rbac|acl|roles?(?![a-z])|guard|policy|policies|middleware|cors|csp(?![a-z])|"
    r"security|payment|purchase|billing|checkout|refund|invoice|subscription|wallet|upload|webhook|"
    r"account|user[-_]?data|pii|gdpr|deletion|migrations?(?![a-z])|drizzle|prisma)"
    r"|(^|/)(admin|backoffice)/(?!.*\.(png|svg|ico|jpe?g|webp|css|scss)$)"
    r"|\.controller\.[jt]s$|\.rules$|(^|/)\.env(\.|$)|(^|/)\.gitleaks(ignore|\.toml)$|\.sql$",
    re.IGNORECASE,
)
# Files that steer the agents or the gate itself: a change here is a change to who may merge what.
AGENT_TOOLING = re.compile(
    r"(^|/)\.claude/|^\.product-team/project\.ya?ml$|(^|/)\.mcp\.json$|(^|/)(CLAUDE(\.local)?|AGENTS)\.md$|"
    r"(^|/)CODEOWNERS$",
    re.IGNORECASE,
)
DEPENDENCY_FILES = re.compile(
    r"(^|/)(package\.json|pnpm-lock\.yaml|package-lock\.json|yarn\.lock|bun\.lockb?|requirements[^/]*\.txt|"
    r"pyproject\.toml|uv\.lock|poetry\.lock|Pipfile(\.lock)?|go\.mod|go\.sum|Cargo\.toml|Cargo\.lock|"
    r"Gemfile(\.lock)?|pubspec\.yaml|pubspec\.lock|Podfile(\.lock)?|build\.gradle(\.kts)?|"
    r"settings\.gradle(\.kts)?|gradle\.properties|Dockerfile[^/]*|docker-compose[^/]*\.ya?ml)$"
    r"|(^|/)\.github/(workflows|actions)/",
    re.IGNORECASE,
)


# The items a PR names (ADR 0006 decision 2): a key (`TC-412`, any prefix the console uses) or a bare number, as the
# head branch's first segment after its type (`feature/tc-412-slug`, `Fix/412-slug`) or after a closing keyword in
# the title or body (`Closes TC-412`, `Fixes #412, #413 and TC-9`; there a bare number is not a reference). The gate no longer reads them (it reads the
# console's links, team-console#627); a link is refused unless the PR names its item, so the PR's text, which the
# reviewers read, and the link the gate reads agree.
_REF = r"(?:[A-Za-z]{2,5}-|#)?[1-9][0-9]{0,8}"
_BRANCH_REF = re.compile(rf"(?i)^[a-z]+/({_REF})(?:[-_/.]|$)")
_KEYWORD = re.compile(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?)\s*:?\s+")
# In the title or body a reference carries its `#` or key prefix, as GitHub reads `Closes #412` (#68): a bare number
# after a keyword is prose (`fixes 2 bugs`), and naming it would demand a link record for an unrelated issue.
_TEXT_REF = r"(?:[A-Za-z]{2,5}-|#)[1-9][0-9]{0,8}"
_FIRST_REF = re.compile(rf"({_TEXT_REF})\b")
# Every key of a list after one keyword: `TC-1, TC-2`, `TC-1 TC-2`, `TC-1 and TC-2`, `TC-1 & TC-2`.
_NEXT_REF = re.compile(rf"(?i)(?:\s*(?:,|&|\band\b)\s*|\s+)({_TEXT_REF})\b")
# Markdown a reader does not see as part of a key (`**TC-412**`, `` `TC-412` ``, `[TC-412](…)`), and the other
# hyphens a key may be typed with.
_MARKUP = re.compile(r"[*_`~\[\]()<>\"']")
_HYPHENS = re.compile("[‐-―−﹘﹣－]")


def item_ref(raw: str) -> Optional[str]:
    """`TC-412` (upper-cased) or `412` for a reference the console can address, else None."""
    raw = raw.strip().lstrip("#")
    return raw.upper() if re.fullmatch(_REF, raw) else None


def _closing_refs(text: str) -> List[str]:
    """Every key after a closing keyword in `text`."""
    refs = []
    text = _MARKUP.sub(" ", _HYPHENS.sub("-", text or ""))
    for keyword in _KEYWORD.finditer(text):
        match = _FIRST_REF.match(text, keyword.end())
        while match:
            refs.append(match.group(1))
            match = _NEXT_REF.match(text, match.end())
    return refs


def item_refs(head_ref: str, title: str = "", body: str = "", *, branch_only: bool = False) -> List[str]:
    """The item references of a PR, the head branch's first, each once."""
    found = []
    match = _BRANCH_REF.match(_HYPHENS.sub("-", head_ref or ""))
    if match:
        found.append(match.group(1))
    if not branch_only:
        for text in (title or "", body or ""):
            found += _closing_refs(text)
    refs = []
    for raw in found:
        ref = item_ref(raw)
        if ref and ref not in refs:
            refs.append(ref)
    return refs


def names_item(refs: Iterable[str], key: str) -> bool:
    """Whether the item `key` (`TC-412`) is among the references a PR names: that key, or its bare number. Only that
    way round (team-console#628): a PR naming `ST-412` does not name item 412 of this project, so a caller holding a
    bare number resolves it to the item's key first."""
    number = key.rsplit("-", 1)[-1]
    return any(r == key or r == number for r in refs)


def naming_refusal(pr: dict, key: str) -> str:
    """'' when the PR (a GitHub pull) names item `key`, else why linking it is refused and how to fix that."""
    head = (pr.get("head") or {}).get("ref") or ""
    if names_item(item_refs(head, pr.get("title") or "", pr.get("body") or ""), key):
        return ""
    shown = f"#{key}" if key.isdigit() else key  # in text a bare number is no reference (#68)
    return (f"PR #{pr.get('number')} does not name {shown}: add `Closes {shown}` to its body (or name it in the head "
            f"branch, feature/{key.lower()}-slug) so the PR says which item it is for, then link again")


def security_reasons(paths: Iterable[str], labels: Iterable[str] = (), security_paths: Iterable[str] = ()) -> List[str]:
    """Why a PR needs SECURITY. `security_paths` are the project's own globs (`security_paths:` in project.yml on the
    base branch): they only add to the built-in rules, never remove one."""
    project_paths = [(p, glob_regex(p, "security_paths")) for p in security_paths if p.strip()]
    reasons = []
    if SECURITY_LABEL in set(labels):
        reasons.append("issue labelled security")
    for path in paths:
        if AGENT_TOOLING.search(path):
            reasons.append(f"agent tooling or gate config: {path}")
        elif SENSITIVE.search(path):
            reasons.append(f"sensitive path: {path}")
        elif DEPENDENCY_FILES.search(path):
            reasons.append(f"dependencies or CI: {path}")
        else:
            glob = next((p for p, rx in project_paths if rx.match(path)), None)
            if glob is not None:
                reasons.append(f"project security path ({glob}): {path}")
    return reasons


PR_FILES_LIMIT = 3000  # GET /pulls/N/files returns at most this many files


def glob_regex(pattern: str, what: str = "review.code_paths") -> "re.Pattern[str]":
    """A path glob as a regex over the whole repo-relative path: `**` crosses directories, `*` and `?` do not,
    a trailing `/` means everything below, and a pattern without `/` matches the file name in any directory.
    Case-insensitive. ValueError for syntax it does not support (`{a,b}`, `[abc]`, `!negation`): silently reading
    them literally would match nothing and drop a required review."""
    pattern = pattern.strip()
    while pattern.startswith("./"):
        pattern = pattern[2:]
    if pattern.startswith("!") or "{" in pattern or "[" in pattern:
        raise ValueError(f"{what}: {pattern!r} is not supported; use plain globs with *, ** and ? "
                         "(one pattern per alternative, no negation)")
    pattern = pattern.lstrip("/")
    if not pattern:
        raise ValueError(f"{what} has an empty pattern")
    if pattern.endswith("/"):
        pattern += "**"
    if "/" not in pattern:
        pattern = "**/" + pattern
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z", re.DOTALL | re.IGNORECASE)


def code_changes(paths: Iterable[str], code_paths: Iterable[str]) -> List[str]:
    """The changed paths that count as app or library code under `review.code_paths`."""
    patterns = [glob_regex(p) for p in code_paths if p.strip()]
    return [p for p in paths if any(rx.match(p) for rx in patterns)]


def required_verdicts(policy: dict, paths: List[str], security: List[str]) -> Tuple[List[str], Dict[str, dict]]:
    """Which verdicts a PR needs under `policy` (the console's `gates`, or a `review:` block), and why each is or is
    not required.

    SECURITY is never configurable: `security` is what `security_reasons` found for this PR.
    """
    source = policy.get("source") or (
        "review" if policy.get("configured") else "default (no review block in project.yml on the base branch)")
    code = code_changes(paths, policy.get("code_paths") or ())
    shown = ", ".join(code[:3]) + (f" (+{len(code) - 3} more)" if len(code) > 3 else "")
    if len(paths) >= PR_FILES_LIMIT:  # GitHub stops listing there: the unlisted rest may be code
        code, shown = code or list(paths), f"GitHub lists only the first {PR_FILES_LIMIT} files"
    required: List[str] = []
    why: Dict[str, dict] = {}
    for role, key in (("QA", "qa"), ("REVIEW", "reviewer")):
        mode = policy.get(key, "always")
        setting = f"{source}: {key}: {mode}"
        if mode == "always":
            needed, reason = True, f"{setting}: needed on every PR"
        elif mode == "never":
            needed, reason = False, f"{setting}: never needed"
        elif code:
            needed, reason = True, f"{setting}: the PR changes code ({shown})"
        else:
            needed = False
            reason = f"{setting}: no changed path matches code_paths ({', '.join(policy.get('code_paths') or [])})"
        if needed:
            required.append(role)
        why[role] = {"required": needed, "why": reason}
    if security:
        required.append("SECURITY")
        why["SECURITY"] = {"required": True, "why": "security-check: " + "; ".join(security[:3]) +
                           (f" (+{len(security) - 3} more)" if len(security) > 3 else "")}
    else:
        why["SECURITY"] = {"required": False, "why": "security-check found no sensitive path, dependency, CI or "
                                                     "security label"}
    return required, why


def verdict(body: str) -> Optional[tuple]:
    m = _VERDICT.match(body or "")
    return (m.group(1).upper(), m.group(2).upper()) if m else None


def _review_id(review: dict) -> int:
    value = review.get("id")
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


UNORDERED = "\uffff"  # the cutoff of an untrusted review without a submission time: nothing is after it


def _posted_after(review: dict, cutoff: Optional[str]) -> bool:
    """Whether a review was submitted strictly after `cutoff` (None: there is none). A review of the same second is
    not after it, whatever their ids say: an id is taken when a review is started, not when it is submitted."""
    if cutoff is None:
        return True
    at = review.get("submitted_at")
    return bool(at) and at > cutoff


def void_cutoff(unchecked: Optional[dict]) -> Optional[str]:
    """The submission time up to which no verdict counts (`unchecked`: provenance.screen_reviews), None when every
    review is as it was posted."""
    untrusted = (unchecked or {}).get("untrusted") or []
    if not untrusted:
        return None
    return max(u.get("at") or UNORDERED for u in untrusted)


def counted_reviews(reviews: List[dict], reviewers: Iterable[str] = (),
                     cutoff: Optional[str] = None) -> Dict[str, dict]:
    """The review each role's verdict is read from: the newest submitted one of an allowed author per role, in order
    of submission time, then id. cutoff: only reviews submitted after it count (`void_cutoff`)."""
    allowed = {r.lower() for r in reviewers}
    found: Dict[str, dict] = {}
    for r in sorted(reviews, key=lambda r: (r.get("submitted_at") or "", _review_id(r))):
        if r.get("state", "COMMENTED") not in ("COMMENTED", "APPROVED", "CHANGES_REQUESTED"):
            continue
        if allowed and ((r.get("user") or {}).get("login") or "").lower() not in allowed:
            continue
        if not _posted_after(r, cutoff):
            continue
        v = verdict((r.get("body") or "").splitlines()[0] if r.get("body") else "")
        if v:
            found[v[0]] = dict(r, verdict=v[1])
    return found


def latest_verdicts(reviews: List[dict], head_sha: str, reviewers: Iterable[str] = (),
                    cutoff: Optional[str] = None) -> Dict[str, dict]:
    """Newest verdict per role; `current` is False when it was given on an older commit than the head.

    Only submitted comment reviews count (a pending draft does not). When `reviewers` is set — the logins of a
    separate reviewing account — verdicts from anyone else are ignored, so a developer cannot approve itself.
    cutoff: verdicts submitted up to it do not count (`void_cutoff`).
    """
    return {role: {"verdict": r["verdict"], "current": r.get("commit_id") == head_sha, "at": r.get("submitted_at")}
            for role, r in counted_reviews(reviews, reviewers, cutoff).items()}


FOLLOW_UPS_HEADING = "follow-ups to file:"
FOLLOW_UPS_PER_VERDICT = 5
FOLLOW_UPS_PER_STEP = 10
FOLLOW_UP_TITLE_MAX = 100
FOLLOW_UP_DETAIL_MAX = 2000
_FOLLOW_UP = re.compile(r"^- (finding (critical|high|medium|low)|chore):\s*(.+)$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u0085\u2028\u2029]")


def follow_ups(reviews: List[dict], head_sha: str, reviewers: Iterable[str], required: Iterable[str],
               unchecked: Optional[dict] = None) -> dict:
    """The *Follow-ups to file* entries of the verdicts the gate counts — an allowed author's newest verdict of a
    required role, on the current head, posted after every review that is no longer as it was posted (`unchecked`:
    provenance.screen_reviews; none at all when that could not be checked) — capped per verdict and in total; the
    rest is only counted (`dropped`).
    Kind and severity are enums; the title is one line, clipped; no label is taken from the text: `security` comes
    only from a SECURITY verdict's finding, `release-blocker` never (the owner or triage sets it)."""
    entries: List[dict] = []
    dropped = 0
    if unchecked is not None and unchecked.get("error"):
        return {"head_sha": head_sha, "entries": entries, "dropped": dropped}
    counted = counted_reviews(reviews, reviewers, void_cutoff(unchecked))
    for role in [r for r in ROLES if r in set(required)]:
        r = counted.get(role)
        if not r or r.get("commit_id") != head_sha:
            continue
        lines = (r.get("body") or "").splitlines()
        start = next((i for i, line in enumerate(lines) if line.strip().lower() == FOLLOW_UPS_HEADING), None)
        if start is None:
            continue
        taken = 0
        current: Optional[dict] = None
        for line in lines[start + 1:]:
            match = _FOLLOW_UP.match(line.strip())
            if match:
                current = None
                if taken >= FOLLOW_UPS_PER_VERDICT or len(entries) >= FOLLOW_UPS_PER_STEP:
                    dropped += 1
                    continue
                kind = "finding" if match.group(2) else "chore"
                title = _CONTROL.sub(" ", match.group(3)).strip()[:FOLLOW_UP_TITLE_MAX]
                current = {"role": role, "kind": kind, "severity": match.group(2), "title": title, "detail": "",
                           "labels": [SECURITY_LABEL] if role == "SECURITY" and kind == "finding" else []}
                entries.append(current)
                taken += 1
            elif current is not None and line.startswith((" ", "\t")) and line.strip():
                current["detail"] = (current["detail"] + line.strip() + "\n")[:FOLLOW_UP_DETAIL_MAX]
            elif line.strip() and not line.startswith((" ", "\t")):
                break
    return {"head_sha": head_sha, "entries": entries, "dropped": dropped}


def allowed_reviewers(configured: List[str], review_bot: Optional[str],
                      team_login: Optional[str] = None) -> Tuple[List[str], str]:
    """Logins whose verdicts count, plus a warning ('' when none). ValueError when the team could approve itself.

    With the review app configured its bot is the only reviewer: the key is what makes a verdict independent, so a
    login listed in project.yml never widens it. `team.reviewer_logins` is for sessions without the review app's
    key and for a reviewing machine account. `team_login` is the team app's bot in app mode.
    """
    team = (team_login or "").lower()
    if team and review_bot and review_bot.lower() == team:
        raise ValueError(f"the review app and the team app are the same bot ({review_bot}): verdicts would be "
                         "self-approval; configure a separate review app")
    if team and team in {c.lower() for c in configured}:
        raise ValueError(f"team.reviewer_logins lists the team's own bot {team_login}: the team could approve its "
                         "own work; list only the review app's bot")
    if not review_bot:
        return list(configured), ""
    warning = ""
    if configured and review_bot.lower() not in {c.lower() for c in configured}:
        warning = (f"team.reviewer_logins does not list {review_bot}: sessions without the review app's key will "
                   f"not count its verdicts; add '{review_bot}' there")
    return [review_bot], warning


def unguarded_warning(same_account: bool) -> str:
    """Why a gate with no reviewer restriction is weak — worded for the setup the owner actually has."""
    if same_account:
        return ("same-account mode: the agents act as your GitHub account, so any agent can post a verdict; set up the "
                "review app (reference/identities.md) or team.reviewer_logins (owner checklist)")
    return ("no reviewing identity: the team's own identity can post a verdict that counts; set up the review app "
            "(reference/identities.md) and list its '<slug>[bot]' login in team.reviewer_logins")


UNCHECKED_SHOWN = 10


def _unchecked_why(unchecked: dict) -> str:
    """Why no verdict up to a point counts, for `missing`: the newest review that is not as it was posted."""
    newest = unchecked["untrusted"][-1]
    who = f"review {newest['id']}" if newest.get("id") is not None else "a review"
    more = len(unchecked["untrusted"]) - 1
    return (f"{who} by {newest.get('author') or 'a deleted account'} at {newest.get('at') or 'an unknown time'}: "
            f"{newest['reason']}, so no verdict submitted up to it counts"
            + (f"; {more} more such review{'s' if more > 1 else ''}" if more else ""))


def gate(reviews: List[dict], head_sha: str, security_required: bool, reviewers: Iterable[str] = (),
         roles: Iterable[str] = ("QA", "REVIEW"), unchecked: Optional[dict] = None) -> dict:
    """roles: the verdicts required besides SECURITY (required_verdicts); QA and REVIEW unless a policy says less.

    unchecked: provenance.screen_reviews of the same reviews (None: not screened). A verdict counts only as it was
    posted: a review of a counted reviewer that is no longer as it was posted voids every verdict submitted up to and
    including it, of every role and commit, since its own role and verdict are unknown; when the screen could not be
    done at all (`error`), no verdict counts. The result then carries `unchecked_reviews`.
    """
    required = [r for r in roles if r != "SECURITY"] + (["SECURITY"] if security_required else [])
    failed = (unchecked or {}).get("error") if unchecked is not None else None
    cutoff = void_cutoff(unchecked)
    verdicts = {} if failed else latest_verdicts(reviews, head_sha, reviewers, cutoff)
    missing = []
    for role in required:
        v = verdicts.get(role)
        if failed:
            missing.append(f"{role}: no verdict that can be checked as posted (the reviews' edit history could not "
                           f"be read: {str(failed)[:200]}): try again, and if it keeps failing run the gate where "
                           "GitHub's GraphQL API is reachable")
        elif not v and cutoff is not None:
            missing.append(f"{role}: no verdict that can be checked as posted ({_unchecked_why(unchecked)}): "
                           "post a new one")
        elif not v:
            missing.append(f"{role}: no verdict")
        elif v["verdict"] != "APPROVED":
            missing.append(f"{role}: changes requested")
        elif not v["current"]:
            missing.append(f"{role}: approved an older commit")
    result = {"required": required, "verdicts": verdicts, "missing": missing, "passed": not missing}
    if unchecked is not None:
        shown = [] if failed else (unchecked.get("untrusted") or [])[-UNCHECKED_SHOWN:]
        result["unchecked_reviews"] = {"error": str(failed)[:200] if failed else None, "reviews": shown}
    return result


BRANCH_OPERATIONS = {("dev", "stage"), ("stage", "main"), ("stage", "dev"), ("main", "stage"), ("main", "dev")}


def ci_only_allowed(head: str, base: str, files: List[str]) -> str:
    """'' when a merge may skip the verdicts, else the reason it may not.

    Allowed: the fixed branch operations of the release flow (cut, release, back-merges), and the plugin's
    self-update PR into dev when every changed file is generated team tooling under .claude/.
    """
    if (head, base) in BRANCH_OPERATIONS:
        return ""
    if head.startswith("chore/product-team-"):
        if base != "dev":
            return "the self-update PR must target dev"
        outside = [f for f in files if not f.startswith(".claude/")]
        return f"the self-update PR changes files outside .claude/: {outside[:3]}" if outside else ""
    return f"{head} → {base} is not a branch operation"
