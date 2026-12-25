"""Whose words a comment or an issue body really carries: its author, and everyone who ever edited it.

GitHub shows the author of a comment, but anyone with Issues write on the repository (the team app, the review
app, a collaborator) can edit its body afterwards. A statement counts as someone's only when it was never edited
by anyone else. Text, author and edit history come from one GraphQL read (`body`, `userContentEdits`,
`lastEditedAt` + `editor`), so they cannot disagree.

GraphQL is not available everywhere: Claude Code cloud sessions block it (gh.GraphqlUnavailable), and any session
may hit an outage. Then the mode is REST-only (`mode(history) == "rest-only"`): a comment counts only when the
REST timestamps prove it was never edited (`updated_at == created_at`), and every edited comment is untrusted —
including one its own author edited, because REST cannot say who did. That is fail-closed by construction, and
every script keeps working in it; the one thing REST can never verify is an issue body (`body_statement`).
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from . import gh

EDITS_PER_ITEM = 50

_ACTOR = "{ __typename login }"
_EDITABLE = (f"body author {_ACTOR} lastEditedAt editor {_ACTOR} "
             f"userContentEdits(first: {EDITS_PER_ITEM}) {{ totalCount nodes {{ editedAt editor {_ACTOR} }} }}")
# issueOrPullRequest: an owner command on a pull request (a PR number) is checked the same way as on an issue.
_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    issueOrPullRequest(number: $number) {
      __typename
      ... on Issue { %(thread)s }
      ... on PullRequest { %(thread)s }
    }
  }
}
"""
_THREAD = """
      %(editable)s
      comments(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { %(ids)s url %(editable)s }
      }
"""
_THREADS = ("Issue", "PullRequest")


def _query(with_full_id: bool) -> str:
    # GitHub Enterprise Server releases without `fullDatabaseId` still answer the url-keyed variant.
    thread = _THREAD % {"editable": _EDITABLE, "ids": "fullDatabaseId" if with_full_id else ""}
    return _QUERY % {"thread": thread}


def _login(actor: Optional[dict]) -> Optional[str]:
    """GraphQL names a GitHub App's bot `slug`; REST (and everything else here) calls it `slug[bot]`."""
    if not actor or not actor.get("login"):
        return None  # a deleted account: nobody can vouch for its edit
    login = actor["login"]
    if actor.get("__typename") == "Bot" and not login.endswith("[bot]"):
        login += "[bot]"
    return login


def _record(node: dict) -> dict:
    edits = node.get("userContentEdits") or {}
    nodes = edits.get("nodes") or []
    editors = [_login(e.get("editor")) for e in nodes]
    edited = bool(node.get("lastEditedAt")) or bool(edits.get("totalCount"))
    if node.get("lastEditedAt"):
        editors.append(_login(node.get("editor")))
    return {
        "body": node.get("body"),
        "author": _login(node.get("author")),
        "edited": edited,
        "edited_at": node.get("lastEditedAt"),
        "editors": editors,
        # An edit GitHub reports without any history entries cannot be attributed: it counts as unchecked.
        "complete": (edits.get("totalCount") or 0) <= len(nodes) and not (edited and not nodes),
    }


GRAPHQL, REST_ONLY = "graphql", "rest-only"


def fetch(repo: str, number: int) -> dict:
    """Text and edit history of an issue or pull request and all its comments:
    {"issue": record, "comments": {id or url: record}}.

    Never raises for GitHub failures (gh.GraphqlUnavailable included): {"error": why} instead, and callers screen
    with REST timestamps only — every edited item is unverified.
    """
    try:
        return _fetch(repo, number, with_full_id=True)
    except gh.GhError as exc:
        if "fullDatabaseId" not in str(exc):
            return {"error": str(exc)}
    try:
        return _fetch(repo, number, with_full_id=False)
    except gh.GhError as exc:
        return {"error": str(exc)}


def mode(history: Optional[dict]) -> str:
    """How statements were checked: "graphql" (full edit history) or "rest-only" (timestamps; edited = untrusted)."""
    return REST_ONLY if history is None or history.get("error") else GRAPHQL


def _fetch(repo: str, number: int, with_full_id: bool) -> dict:
    owner, _, name = repo.partition("/")
    comments: Dict[str, dict] = {}
    issue_record: Optional[dict] = None
    after: Optional[str] = None
    query = _query(with_full_id)
    while True:
        data = gh.graphql(query, {"owner": owner, "name": name, "number": number, "after": after})
        issue = ((data or {}).get("repository") or {}).get("issueOrPullRequest")
        if not issue or issue.get("__typename") not in _THREADS:
            return {"error": f"GitHub returned no issue or pull request #{number}"}
        if issue_record is None:
            issue_record = _record(issue)
        page = issue.get("comments") or {}
        for node in page.get("nodes") or []:
            record = _record(node)
            for key in (node.get("fullDatabaseId"), node.get("url")):
                if key:
                    comments[str(key)] = record
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            break
        after = info.get("endCursor")
    return {"issue": issue_record, "comments": comments}


# Pull request reviews: whether each was edited since it was posted. The gate reads a review's verdict from its REST
# body, and a verdict counts only as it was posted, so it needs no text here, only the edit marks.
_REVIEWS = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviews(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { %(ids)s url state submittedAt author %(actor)s lastEditedAt includesCreatedEdit
                userContentEdits { totalCount } }
      }
    }
  }
}
"""


def _review_query(with_full_id: bool) -> str:
    return _REVIEWS % {"ids": "fullDatabaseId" if with_full_id else "", "actor": _ACTOR}


def _review_record(node: dict) -> dict:
    edits = (node.get("userContentEdits") or {}).get("totalCount")
    return {
        "author": _login(node.get("author")),
        "state": node.get("state"),
        "submitted_at": node.get("submittedAt"),
        # Any one of the three marks is an edit; a record that cannot say (no count) is taken as edited.
        "edited": bool(node.get("lastEditedAt")) or bool(node.get("includesCreatedEdit")) or edits != 0,
    }


def review_edits(repo: str, number: int) -> dict:
    """Whether each review of pull request `number` was ever edited: {"reviews": {id or url: record}}, one query per
    100 reviews. Read it after the REST list of reviews, so an edit made in between shows here.

    Never raises for GitHub failures (gh.GraphqlUnavailable included): {"error": why} instead, and then no review can
    be checked (`screen_reviews`).
    """
    try:
        return _review_edits(repo, number, with_full_id=True)
    except gh.GhError as exc:
        if "fullDatabaseId" not in str(exc):
            return {"error": str(exc)}
    try:
        return _review_edits(repo, number, with_full_id=False)
    except gh.GhError as exc:
        return {"error": str(exc)}


def _review_edits(repo: str, number: int, with_full_id: bool) -> dict:
    owner, _, name = repo.partition("/")
    reviews: Dict[str, dict] = {}
    unmatched: List[dict] = []
    after: Optional[str] = None
    query = _review_query(with_full_id)
    while True:
        data = gh.graphql(query, {"owner": owner, "name": name, "number": number, "after": after})
        pull = ((data or {}).get("repository") or {}).get("pullRequest")
        if not pull:
            return {"error": f"GitHub returned no pull request #{number}"}
        page = pull.get("reviews") or {}
        for node in page.get("nodes") or []:
            record = _review_record(node or {})
            keys = [str(k) for k in ((node or {}).get("fullDatabaseId"), (node or {}).get("url")) if k]
            for key in keys:
                reviews[key] = record
            if not keys:
                unmatched.append(record)
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            break
        after = info.get("endCursor")
        if not after:
            return {"error": f"pull request #{number}: the reviews have a next page but no cursor"}
    return {"reviews": reviews, "unmatched": unmatched}


def review_record(history: Optional[dict], item: dict) -> Optional[dict]:
    """The `review_edits` record of a REST review: by its id, else by its URL; None when there is none."""
    known = (history or {}).get("reviews") or {}
    for key in (item.get("id"), item.get("html_url")):
        if key is not None and str(key) in known:
            return known[str(key)]
    return None


def screen_reviews(reviews: Iterable[dict], history: Optional[dict], reviewers: Iterable[str]) -> dict:
    """The submitted reviews of counted reviewers that are not as they were posted: {"error": why} when none can be
    checked (no history read, or it failed), else {"untrusted": [{id, author, at, reason}, …]}, oldest first.

    reviewers: the logins the gate counts; empty counts everyone. Anyone else's reviews are ignored, edited or not.
    A review is untrusted when it was edited by anyone (its author too), when the history has no record of it, or when
    the two reads disagree on its author. A review the history lists but REST did not (posted between the two reads,
    or a page that moved) counts the same way when it is edited, so no read is the lenient one. Pending reviews are
    not submitted and are skipped; dismissed ones were, and are screened like the rest.
    """
    if history is None or history.get("error"):
        return {"error": (history or {}).get("error") or "the edit history of the reviews was not read"}
    allowed = {r.lower() for r in reviewers if r}

    def counted(login: Optional[str]) -> bool:
        return not allowed or (login or "").lower() in allowed

    untrusted: List[dict] = []
    seen = set()
    for item in reviews:
        if item.get("state", "COMMENTED") == "PENDING" or not counted(author_of(item)):
            continue
        record = review_record(history, item)
        if record is not None:
            seen.add(id(record))
        if record is None:
            reason = "GitHub returned no edit record for it"
        elif record["edited"]:
            reason = "it was edited after it was posted"
        elif record.get("author") and record["author"].lower() != author_of(item).lower():
            reason = f"GitHub names two authors for it ({author_of(item)}, {record['author']})"
        else:
            continue
        untrusted.append({"id": item.get("id"), "author": author_of(item), "at": item.get("submitted_at"),
                          "reason": reason})
    extra = [r for r in history.get("unmatched") or []] + \
        [r for r in ((history.get("reviews") or {}).values()) if id(r) not in seen]
    listed = set()
    for record in extra:
        if id(record) in listed:
            continue
        listed.add(id(record))
        if record.get("state") == "PENDING" or not record["edited"] or not counted(record.get("author")):
            continue
        untrusted.append({"id": None, "author": record.get("author") or "", "at": record.get("submitted_at"),
                          "reason": "it was edited after it was posted (listed by GraphQL only)"})
    untrusted.sort(key=lambda u: (u["at"] or "\uffff", u["id"] or 0))
    return {"untrusted": untrusted}


_DELETIONS = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      timelineItems(first: 100, after: $after, itemTypes: [COMMENT_DELETED_EVENT]) {
        pageInfo { hasNextPage endCursor }
        nodes { ... on CommentDeletedEvent { deletedCommentAuthor %(actor)s } }
      }
    }
  }
}
""" % {"actor": _ACTOR}


def deleted_comment_authors(repo: str, number: int) -> List[Optional[str]]:
    """The author of every comment ever deleted from pull request `number` (REST-form login, `slug[bot]` for an app's
    bot; None when GitHub does not say), oldest first. Only GraphQL names the author: REST lists the same deletions
    as `comment_deleted` issue events without one (`comment_deletions` reads those). Raises gh.GhError
    (gh.GraphqlUnavailable included) when the timeline cannot be read in full; the caller decides how to fail closed."""
    owner, _, name = repo.partition("/")
    authors: List[Optional[str]] = []
    after: Optional[str] = None
    while True:
        data = gh.graphql(_DELETIONS, {"owner": owner, "name": name, "number": number, "after": after})
        pull = ((data or {}).get("repository") or {}).get("pullRequest")
        if not pull:
            raise gh.GhError(f"GitHub returned no pull request #{number}")
        page = pull.get("timelineItems") or {}
        authors += [_login(node.get("deletedCommentAuthor")) for node in page.get("nodes") or []]
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            return authors
        after = info.get("endCursor")
        if not after:
            raise gh.GhError(f"pull request #{number}: the timeline has a next page but no cursor")


def issue_events(repo: str, number: int) -> List[dict]:
    """Every REST event of issue or pull request `number` (labels added and removed, comments deleted, …), oldest
    first. Raises gh.GhError when the list cannot be read in full."""
    return gh.api_list(f"repos/{repo}/issues/{number}/events?per_page=100")


def comment_deletions(events: Iterable[dict]) -> int:
    """How many comments `issue_events` says were deleted. REST does not say whose they were."""
    return sum(1 for event in events if event.get("event") == "comment_deleted")


def labels_in_history(events: Iterable[dict]) -> List[str]:
    """The name of every label `issue_events` shows added to or taken off the issue, as it was named then (#72).
    Events keep the name a label had at the time, so a label renamed or deleted since still shows up here."""
    return [(event.get("label") or {}).get("name") or "" for event in events
            if event.get("event") in ("labeled", "unlabeled")]


def rest_unedited(item: dict) -> bool:
    """True only when REST timestamps prove a comment was never edited: `updated_at` is exactly `created_at`.

    No slack: GitHub stamps both from the same write, and any tolerance would let an edit made within it count.
    A missing timestamp proves nothing.
    """
    created, updated = item.get("created_at"), item.get("updated_at")
    return bool(created) and created == updated


def author_of(item: dict) -> str:
    return ((item.get("user") or item.get("author") or {}).get("login") or "")


def _describe(allowed: set) -> str:
    return " or ".join(sorted(allowed)) or "nobody"


def edit_problem(item: dict, record: Optional[dict], allowed: Iterable[str], history_error: str = "",
                 is_comment: bool = True) -> str:
    """Why an item's text is not its author's own words, or "" when it is.

    record: its GraphQL read (None when GitHub did not return one). allowed: logins whose edits keep it
    trustworthy — the owner for owner statements, the team's logins for the team's own run log. is_comment: REST
    `updated_at` tracks only body edits (an issue's moves with every label, so it is not compared).
    """
    allowed_lower = {a.lower() for a in allowed if a}
    if record is None:
        # Only a comment's timestamps can clear it; an issue body's updated_at moves with every label and comment.
        if is_comment and rest_unedited(item):
            return ""
        why = f"its edit history could not be fetched ({history_error})" if history_error else \
            "GitHub returned no edit history for it"
        return f"it may have been edited and {why}" if is_comment else \
            f"an issue body cannot be verified without its edit history ({why})"
    if record.get("author") and record["author"].lower() != author_of(item).lower():
        return f"GitHub names two authors for it ({author_of(item)}, {record['author']})"
    if not record["edited"]:
        if is_comment and not rest_unedited(item):
            # Two reads of GitHub disagree about whether it was edited: trust neither.
            return "REST shows it edited but the edit history shows no edit"
        return ""
    if not record["complete"]:
        return (f"its edit history is incomplete (more than {EDITS_PER_ITEM} edits, or an edit without history "
                "entries); it cannot be checked")
    strangers = sorted({e or "a deleted account" for e in record["editors"] if not e or e.lower() not in allowed_lower})
    if strangers:
        return f"it was edited by {', '.join(strangers)}, not only by {_describe(allowed_lower)}"
    return ""


def comment_record(history: Optional[dict], comment: dict) -> Optional[dict]:
    known = (history or {}).get("comments") or {}
    for key in (comment.get("id"), comment.get("html_url"), comment.get("url")):
        if key is not None and str(key) in known:
            return known[str(key)]
    return None


def screen(comments: Iterable[dict], authors: Iterable[str], history: Optional[dict],
           editors: Optional[Iterable[str]] = None) -> Tuple[List[dict], List[dict]]:
    """Split comments by `authors` into (trusted, rejected-with-reason). Comments by anyone else are dropped.

    Trusted comments carry the body of the GraphQL read their history came from (the REST body only when GitHub
    returned no history and REST shows the comment unedited). editors: whose edits keep a comment trustworthy;
    defaults to the authors themselves. history None or {"error": …}: only REST-unedited comments are trusted.
    """
    author_set = {a.lower() for a in authors if a}
    editor_set = set(editors) if editors is not None else set(authors)
    error = (history or {}).get("error", "") or ("" if history is not None else "not requested")
    trusted, rejected = [], []
    for c in comments:
        if author_of(c).lower() not in author_set:
            continue
        record = comment_record(history, c)
        problem = edit_problem(c, record, editor_set, error)
        if problem:
            rejected.append({"comment_id": c.get("id"), "url": c.get("html_url") or c.get("url"),
                             "author": author_of(c), "at": c.get("created_at"), "reason": problem})
        elif record is not None:
            trusted.append(dict(c, body=record.get("body") or ""))
        else:
            trusted.append(c)
    return trusted, rejected


def partition(comments: Iterable[dict], authors: Iterable[str], history: Optional[dict],
              editors: Optional[Iterable[str]] = None) -> Tuple[List[dict], List[dict]]:
    """Like `screen`, but the second list holds the rejected comments themselves (REST records, untrusted text) so
    a caller can still see *that* an entry exists without reading anything from it (runstate's `unknown` runs)."""
    comments = list(comments)
    trusted, rejected = screen(comments, authors, history, editors)
    keys = {str(r.get("comment_id") or r.get("url")) for r in rejected}
    return trusted, [c for c in comments if str(c.get("id") or c.get("html_url") or c.get("url")) in keys]


def body_statement(issue: dict, owner: str, history: Optional[dict]) -> dict:
    """Whether an issue's body is the owner's own words, and who changed it when (for approvals given before)."""
    record = (history or {}).get("issue")
    error = (history or {}).get("error", "") or ("" if history is not None else "not requested")
    author = author_of(issue)
    if author.lower() != owner.lower():
        reason = f"written by {author or 'an unknown account'}, not by {owner}"
    else:
        reason = edit_problem(issue, record, {owner}, error, is_comment=False)
    return {
        "author": author,
        "owner_statement": not reason,
        "reason": reason,
        "body": (record or {}).get("body") if not reason else None,
        # An issue's REST updated_at moves with every label or comment, so only GraphQL can date a body edit.
        "edited_at": (record or {}).get("edited_at"),
        "editors": sorted({e or "a deleted account" for e in (record or {}).get("editors", [])}),
    }
