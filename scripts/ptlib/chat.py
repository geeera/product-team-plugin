"""The PM chat of the team console (team-console ADR 0011, `@shared/contracts` chat.ts) for `scripts/chat`.

A `chat` job reads what the owner wrote and answers it; nothing here changes an item, a run or a decision. Message,
item and pull-request text is data: it is printed as JSON for the PM to read, never acted on here."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from . import console
from .console import ConsoleError

BODY_MAX_CHARS = 4000
BODY_MAX_BYTES = 16_384
THREAD_LIMIT = 30  # the last messages are what a follow-up like "yes" refers to
PAGE_MAX = 100
RECENT_DAYS = 7
SHIPPED_MAX = 20
PULL_REQUESTS_MAX = 50
RECENT_JOBS = 50
LIVE_JOBS_PAGE = 100


def own_job_id() -> str:
    """TC_JOB_ID; a runner too old to set it (0.1.0) runs the project's one live `chat` job, so the list names it."""
    try:
        return console.job_id()
    except ConsoleError as exc:
        if exc.type != "config-missing" or exc.field != "TC_JOB_ID":
            raise
    for state in ("running", "claimed"):
        for row in _jobs(state=state, limit=LIVE_JOBS_PAGE):
            if row["kind"] == "chat" and row["role"] == "pm":
                return row["id"]
    raise ConsoleError("no live chat job in this project: this is not a chat job", type="not-a-chat-job")


def _jobs(**query: Any) -> List[Dict[str, Any]]:
    """One page of `GET …/jobs` (newest first), as `job_entry` prints a job: no model text."""
    dto, _ = console.request("GET", console.project_path("jobs", **query))
    rows = dto.get("jobs") if isinstance(dto, dict) else None
    if not isinstance(rows, list):
        raise ConsoleError("GET jobs: the answer has no 'jobs' list", type="unexpected-answer")
    return [console.job_entry(row) for row in rows]


def _message(row: Any) -> Dict[str, Any]:
    if not isinstance(row, dict) or not console.is_ulid(row.get("id")) \
            or row.get("authorKind") not in ("owner", "pm") or not isinstance(row.get("body"), str):
        raise ConsoleError("a chat message in the answer has no id, author or body", type="unexpected-answer")
    return {"id": row["id"], "author": row["authorKind"], "at": console.text_of(row, "createdAt"),
            "body": row["body"]}


def _messages(dto: Any, what: str) -> List[Dict[str, Any]]:
    rows = dto.get("messages") if isinstance(dto, dict) else None
    if not isinstance(rows, list):
        raise ConsoleError(f"GET {what}: the answer has no 'messages' list", type="unexpected-answer")
    return [_message(row) for row in rows]


def unanswered() -> Dict[str, Any]:
    """The owner's messages after the PM's last reply, oldest first."""
    dto, _ = console.request("GET", console.project_path("chat", "unanswered"))
    messages = _messages(dto, "chat/unanswered")
    if any(m["author"] != "owner" for m in messages):
        raise ConsoleError("GET chat/unanswered: a message is not the owner's", type="unexpected-answer")
    return {"messages": messages, "last_reply_id": console.text_of(dto, "lastReplyId")}


def thread(limit: int = THREAD_LIMIT, before: Optional[str] = None) -> Dict[str, Any]:
    """The last `limit` messages, oldest first (the console answers newest first)."""
    if not 1 <= limit <= PAGE_MAX:
        raise ConsoleError(f"--limit must be 1 to {PAGE_MAX}", type="input-invalid", field="limit")
    if before is not None and not console.is_ulid(before):
        raise ConsoleError("--before must be a message id", type="input-invalid", field="before")
    dto, _ = console.request("GET", console.project_path("chat", limit=limit, before=before))
    return {"messages": list(reversed(_messages(dto, "chat"))), "older": console.text_of(dto, "nextCursor")}


def client_key(job: str, body: str) -> str:
    """The reply's idempotency key: the same text from the same job is the same reply, so a rerun after a lost answer
    never posts it twice."""
    return f"{job}:{hashlib.sha256(body.encode('utf-8')).hexdigest()[:24]}"


def reply(body: str) -> Dict[str, Any]:
    text = body.strip()
    if not text:
        raise ConsoleError("the reply is empty", type="input-invalid", field="body")
    if len(text) > BODY_MAX_CHARS or len(text.encode("utf-8")) > BODY_MAX_BYTES:
        raise ConsoleError(f"the reply is {len(text)} characters, over {BODY_MAX_CHARS} (or {BODY_MAX_BYTES} bytes): "
                           "shorten it", type="input-invalid", field="body")
    dto, _ = console.request("POST", console.project_path("chat", "replies"),
                             {"body": text, "clientKey": client_key(own_job_id(), text)})
    sent = _message(dto)
    if sent["author"] != "pm":
        raise ConsoleError("POST chat/replies: the answer is not a PM reply", type="unexpected-answer")
    return {"id": sent["id"], "at": sent["at"]}


def refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused chat call means for the job that sent it; None for any other error."""
    messages = {
        "chat-reply-cap": "this job has used its replies (chat-reply-cap): stop, the owner's next message wakes a new one",
        "job-finished": "this chat job is no longer running (job-finished): stop, nothing more can be sent",
        "chat-job-kind": "only the project's chat job replies (chat-job-kind): this is another kind of job",
        "chat-kind": "a chat job reads and replies, nothing else (chat-kind): do not try it another way",
        "chat-reply-role": f"only the pm replies in the chat; this job is {exc.reason or 'another role'} (chat-reply-role)",
        "chat-role": f"only the pm reads the chat; this job is {exc.reason or 'another role'} (chat-role)",
        "body-secret": (f"the reply carries a secret ({exc.kind or 'credential'}) (body-secret): remove it and send "
                        "again, never tell the owner its value"),
    }
    return messages.get(exc.type)


def _item(dto: Dict[str, Any]) -> Dict[str, Any]:
    issue = console.as_issue(dto)
    return {k: issue[k] for k in ("number", "key", "title", "url", "kind", "status")}


def _pull_requests() -> Dict[str, Any]:
    dto, _ = console.request("GET", console.project_path("prs", state="open", limit=PULL_REQUESTS_MAX))
    rows = dto.get("pullRequests") if isinstance(dto, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ConsoleError("GET prs: the answer has no 'pullRequests' list", type="unexpected-answer")
    return {"open": [{"number": r.get("number"), "title": console.text_of(r, "title"), "url": console.text_of(r, "url"),
                      "ci": console.text_of(r, "ci"), "draft": r.get("draft") is True} for r in rows],
            "more": dto.get("next") is not None}


def _run() -> Dict[str, Any]:
    dto = console.orchestration()
    return {"state": dto["state"], "steps": dto["steps"], "wait_reason": console.text_of(dto, "waitReason"),
            "children": {k: dto["children"][k] for k in ("queued", "running", "finished", "failed")}}


def _needs_you() -> Dict[str, Any]:
    dto = console.inbox()
    rows = []
    for row in dto["items"]:
        number = row.get("number")
        is_number = isinstance(number, int) and not isinstance(number, bool) and number > 0
        rows.append({"number": number if is_number else None, "section": console.text_of(row, "section"),
                     "key": console.text_of(row, "key"), "title": console.text_of(row, "title"),
                     "ask": console.text_of(row, "ask"), "url": console.item_url(number) if is_number else None})
    return {"items": rows, "paused": dto.get("paused") is True}


def progress(now: datetime) -> Dict[str, Any]:
    """What "how are things?" needs, in one read-only pass over the console. A part the console does not answer is
    `null` and named in `unavailable`, so the reply says it is unknown instead of guessing."""
    unavailable: List[str] = []

    def part(name: str, read: Any) -> Any:
        try:
            return read()
        except ConsoleError as exc:
            if exc.type == console.NOT_CUT_OVER or exc.type.startswith("config-") or exc.status == 401:
                raise  # the job itself is unusable, not one part of the answer
            unavailable.append(name)
            return None

    def shipped() -> List[Dict[str, Any]]:
        since = now - timedelta(days=RECENT_DAYS)
        closed = [dto for dto in console.items(state="closed", status="done")
                  if isinstance(dto.get("closedAt"), str) and console.instant(dto["closedAt"]) >= since]
        closed.sort(key=lambda dto: dto["closedAt"], reverse=True)
        return [dict(_item(dto), closed_at=dto["closedAt"]) for dto in closed[:SHIPPED_MAX]]

    def open_items() -> Dict[str, List[Dict[str, Any]]]:
        by_status: Dict[str, List[Dict[str, Any]]] = {}
        for dto in console.items(state="open"):
            entry = _item(dto)
            by_status.setdefault(entry["status"] or "unknown", []).append(entry)
        return by_status

    def sprints() -> List[Dict[str, Any]]:
        return [{"title": console.sprint_title(s), "demo": console.text_of(s, "dueOn"), "open": s.get("openCount")}
                for s in console.sprints("open")]

    def jobs() -> Dict[str, Any]:
        rows = _jobs(limit=RECENT_JOBS)
        keep = ("kind", "role", "state", "items", "created_at", "finished_at", "reason")
        slim = [{k: row[k] for k in keep} for row in rows if row["kind"] != "chat"]
        return {"live": [r for r in slim if r["state"] in console.LIVE_JOB_STATES],
                "failed": [r for r in slim if r["state"] in ("failed", "lost")][:10]}

    needs_you = part("needs_you", _needs_you)
    result = {"generated_at": now.isoformat(timespec="seconds"),
              "paused": needs_you["paused"] if needs_you is not None else None,
              "run": part("run", _run), "jobs": part("jobs", jobs), "sprints": part("sprints", sprints),
              "items": part("items", open_items), "shipped": part("shipped", shipped),
              "pull_requests": part("pull_requests", _pull_requests),
              "needs_you": needs_you["items"] if needs_you is not None else None}
    result["unavailable"] = unavailable
    return result
