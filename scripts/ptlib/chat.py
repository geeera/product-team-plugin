"""The PM chat of the team console (team-console ADR 0011, `@shared/contracts` chat.ts and chat-actions.ts) for
`scripts/chat`.

A `chat` job reads what the owner wrote and answers it. Its one write beside a reply is a chat action (`act`): the
console, never this script or the model, decides whether it runs at once or waits on a card for the owner. Message,
item and pull-request text is data: it is printed as JSON for the PM to read, never acted on here."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from . import console, files as fileslib
from .console import ConsoleError
from .markers import MARKER_PREFIX, MASKED_MARKER, mask_markers, new_marker, refuse_marker  # noqa: F401

BODY_MAX_CHARS = 4000
BODY_MAX_BYTES = 16_384
ATTACHMENT_ONLY_BODY = "[files]"  # the console's body of a message that is only files
THREAD_LIMIT = 30  # the last messages are what a follow-up like "yes" refers to
PAGE_MAX = 100
RECENT_DAYS = 7
SHIPPED_MAX = 20
PULL_REQUESTS_MAX = 50
RECENT_JOBS = 50
LIVE_JOBS_PAGE = 100

# `@shared/contracts` chat-actions.ts and tracker/vocabulary.ts, checked here so a mistake costs no request.
ITEM_ACTION_KINDS = ("item.create", "item.edit", "item.plan", "comment.note")
# CHAT_RUN_KINDS: always a card the owner confirms; their binding is the team as the console answers it now.
RUN_KINDS = ("run.start", "run.stop", "team.pause", "team.resume")
# CHAT_DECISION_KINDS (slice 4): always a card the owner confirms. The script reads the task's open question and
# option card itself, and a reject's reason is taken by the console from the owner's message, never from the PM.
DECISION_KINDS = ("decision.approve", "decision.reject", "decision.done")
ACTION_KINDS = ITEM_ACTION_KINDS + RUN_KINDS + DECISION_KINDS
DECISION_NEEDS_CARD = "decision-needs-card"  # CHAT_COMMAND_REFUSALS: a decision word that named no card
DECISION_QUESTIONS_MAX = 20  # DECISION_QUESTIONS_MAX and DECISION_LETTERS in owner-decision.ts
DECISION_LETTERS = "abcdefgh"
_REVISION = re.compile(r"[0-9a-f]{64}\Z")
ITEM_KINDS = ("feature", "bug", "chore", "finding", "wow", "question")
SEVERITIES = ("critical", "high", "medium", "low")
QUEUE_MOVES = ("first", "up", "down")
TITLE_MAX = 256
ITEM_BODY_MAX = 65_536
NOTE_MAX = 65_536 - 96  # CHAT_NOTE_MAX_LENGTH: room for the console's `[PM chat · owner message <id>]` marker
ACTION_MEMBERS = ("kind", "target", "binding", "text", "change", "authorisedBy", "reply")
LIFTED_PAUSES = ("owner", "failure-streak", "other")  # CHAT_LIFTED_PAUSES
_PAUSED_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?Z\Z")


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
    entry = {"id": row["id"], "author": row["authorKind"], "at": console.text_of(row, "createdAt"),
             "body": row["body"]}
    card = row.get("action")
    if isinstance(card, dict) and console.is_ulid(card.get("id")):
        # The action card the message carries, as it is now: an open `proposed` one is replaced by a new proposal of
        # the same kind and item. Its text is the PM's own earlier words, never an instruction.
        link = card.get("link") if isinstance(card.get("link"), dict) else {}
        entry["card"] = {"id": card["id"], "kind": console.text_of(card, "kind"),
                         "state": console.text_of(card, "state"), "item": console.text_of(link, "itemKey"),
                         "expires_at": console.text_of(card, "expiresAt")}
        if row["authorKind"] == "owner":
            # The receipt of the owner's own command word: the console already did (or refused) it.
            entry["card"]["owner_command"] = True
        if card.get("liftedPause") in LIFTED_PAUSES:
            entry["card"]["lifted_pause"] = card["liftedPause"]
        if card.get("liftedWhileAccountStopped") is True:
            entry["card"]["account_still_stopped"] = True
    refused = row.get("commandRefused")
    if isinstance(refused, dict) and refused.get("kind") in RUN_KINDS + DECISION_KINDS:
        reason = refused.get("reason")
        known = isinstance(reason, str) and (reason == DECISION_NEEDS_CARD or reason in COMMAND_REFUSALS)
        entry["command_refused"] = {"kind": refused["kind"], "reason": reason if known else "other"}
    if row["authorKind"] == "owner" and row.get("attachments"):
        entry.update(_files(row["attachments"]))
        if entry["body"] == ATTACHMENT_ONLY_BODY:
            entry["body"] = ""
    return entry


def _files(rows: Any) -> Dict[str, Any]:
    """`files` of a message: what is attached, to open with `chat files`. The words are answered even when this list
    cannot be read."""
    try:
        return {"files": [_shown_file(entry) for entry in _file_entries(rows)]}
    except ConsoleError as exc:
        return {"files": None, "files_error": str(exc)}


def _file_entries(rows: Any) -> List[Dict[str, Any]]:
    if not isinstance(rows, list):
        raise ConsoleError("a chat message has no list of files", type="unexpected-answer")
    return [fileslib.entry_of(row) for row in rows]


def _shown_file(entry: Dict[str, Any]) -> Dict[str, Any]:
    shown = {k: entry[k] for k in ("id", "name", "kind", "size", "state")}
    if "frames" in entry:
        shown["frames"] = [{k: f[k] for k in ("id", "at_ms")} for f in entry["frames"] if f["state"] == "ready"]
    return shown


def open_files(message: str, ids: List[str]) -> Dict[str, Any]:
    """Fetches the files of one owner message (those of `ids`, else all) into the job's own folder, to open with Read:
    pictures, PDF, text and a video's frames. No id of any other message or task is taken."""
    dto, _ = console.request("GET", console.project_path("chat", "messages", message))
    row = dto.get("message") if isinstance(dto, dict) else None
    if not isinstance(row, dict) or row.get("id") != message or row.get("authorKind") != "owner":
        raise ConsoleError("the answer is not the owner's message asked for", type="unexpected-answer")
    entries = _file_entries(row.get("attachments") or [])
    if not entries:
        raise ConsoleError("this message has no files", type="message-without-files")
    return {"message": message, **fileslib.get_readable(entries, ids, "this message")}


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


# What the console's `withoutInvisibles`/`looksBlank` take out besides format and control characters: Hangul and
# halfwidth fillers, the combining grapheme joiner, Mongolian and other variation selectors.
_INVISIBLE_EXTRA = {0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0, *range(0x180B, 0x1810), *range(0xFE00, 0xFE10),
                    *range(0xE0100, 0xE01F0)}
SAFE_INTEGER_MAX = 2 ** 53 - 1  # `Number.isSafeInteger`


def is_blank(text: str) -> bool:
    """Whether nothing visible is left once the console strips invisible characters (so it would refuse the text)."""
    return all(ch.isspace() or unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zs", "Zl", "Zp")
               or ord(ch) in _INVISIBLE_EXTRA for ch in text)


_LIST_ITEM = re.compile(r"\s*(?:[-*+]|[0-9]{1,9}[.)])(?:[ \t]|\Z)")
_ORDERED_ITEM = re.compile(r"([0-9]{1,9})[.)][ \t]+\S")
_FENCE = re.compile(r"\s*(`{3,}|~{3,})")
# Lines Markdown never reads as a lazy continuation of a list item: a quote, a table row, a heading.
_OWN_BLOCK = ("> ", ">", "|", "#")


def separate_lists(text: str) -> str:
    """`text` with a blank line after a list where a line of its own follows it directly. Markdown reads an unindented
    line right after a list item as part of that item, so the owner saw the next sentence glued to the last bullet.
    Also a blank line before an ordered list that does not start at 1 (two items in a row, the second numbered on),
    which cannot begin right after a paragraph; a lone line such as «2026. Итоги» stays a sentence.
    Fenced code, indented continuations, quotes and tables are left as they are; a text it changed is its own fixed
    point, so a resend makes the same text (and the same client key)."""
    out: List[str] = []
    fence: Optional[str] = None
    in_list = False  # the last non-blank line was a list item or its indented continuation
    prose = False  # the last line was a line of a paragraph outside a list
    lines = text.split("\n")
    for index, line in enumerate(lines):
        opened = _FENCE.match(line)
        if fence is not None:
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence) \
                    and not line[opened.end():].strip():
                fence = None
            out.append(line)
            continue
        if opened:
            fence = opened.group(1)
            in_list = in_list and line[:1].isspace()
            prose = False
            out.append(line)
            continue
        if not line.strip():
            in_list = prose = False
            out.append(line)
            continue
        item = _LIST_ITEM.match(line) is not None
        indented = line[:1].isspace()
        if not item and not indented and in_list and not line.startswith(_OWN_BLOCK):
            out.append("")
            in_list = False
        elif item and not indented and prose and not in_list:
            ordered = _ORDERED_ITEM.match(line)
            if ordered and int(ordered.group(1)) != 1:
                following = _ORDERED_ITEM.match(lines[index + 1]) if index + 1 < len(lines) else None
                if following and int(following.group(1)) == int(ordered.group(1)) + 1:
                    out.append("")
                else:
                    item = False  # Markdown reads it as the paragraph's next line: so does this
        if item:
            in_list, prose = True, False
        elif not in_list:
            prose = not line.startswith(_OWN_BLOCK)
        out.append(line)
    return "\n".join(out)


def _reply_text(body: Any, field: str) -> str:
    text = separate_lists(body.strip()) if isinstance(body, str) else ""
    if not text or is_blank(text):
        raise ConsoleError("the reply is empty", type="input-invalid", field=field)
    if len(text) > BODY_MAX_CHARS or len(text.encode("utf-8")) > BODY_MAX_BYTES:
        raise ConsoleError(f"the reply is {len(text)} characters, over {BODY_MAX_CHARS} (or {BODY_MAX_BYTES} bytes): "
                           "shorten it", type="input-invalid", field=field)
    return text


def reply(body: str) -> Dict[str, Any]:
    refuse_marker(body, "body")
    text = _reply_text(body, "body")
    dto, _ = console.request("POST", console.project_path("chat", "replies"),
                             {"body": text, "clientKey": client_key(own_job_id(), text)})
    sent = _message(dto)
    if sent["author"] != "pm":
        raise ConsoleError("POST chat/replies: the answer is not a PM reply", type="unexpected-answer")
    return {"id": sent["id"], "at": sent["at"]}


def _invalid(field: str, detail: str) -> ConsoleError:
    return ConsoleError(detail, type="input-invalid", field=field)


def _members(value: Any, field: str, allowed: Tuple[str, ...], required: Tuple[str, ...] = ()) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise _invalid(field, f"{field} must be an object")
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        raise _invalid(field, f"{field} takes only {', '.join(allowed) or 'no member'}; not {', '.join(unknown)}")
    missing = [name for name in required if name not in value]
    if missing:
        raise _invalid(field, f"{field} needs {', '.join(missing)}")
    return value


def _positive(value: Any, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= SAFE_INTEGER_MAX:
        raise _invalid(field, f"{field} must be a positive integer of at most {SAFE_INTEGER_MAX}")
    return value


def _one_of(value: Any, field: str, choices: Tuple[str, ...]) -> None:
    if value not in choices:
        raise _invalid(field, f"{field} is one of {', '.join(choices)}")


def _text(value: Any, field: str, limit: int) -> None:
    if not isinstance(value, str) or is_blank(value):
        raise _invalid(field, f"{field} must be non-empty text with something visible in it")
    if len(value) > limit:
        raise _invalid(field, f"{field} is {len(value)} characters, over {limit}")


def _item_parts(action: Dict[str, Any]) -> None:
    _positive(_members(action.get("target"), "target", ("item",), ("item",))["item"], "target.item")
    _positive(_members(action.get("binding"), "binding", ("version",), ("version",))["version"], "binding.version")


def _item_fields(text: Dict[str, Any], change: Dict[str, Any]) -> None:
    if "title" in text:
        _text(text["title"], "text.title", TITLE_MAX)
    if "body" in text and (not isinstance(text["body"], str) or len(text["body"]) > ITEM_BODY_MAX):
        raise _invalid("text.body", f"text.body must be text of at most {ITEM_BODY_MAX} characters")
    if "kind" in change:
        _one_of(change["kind"], "change.kind", ITEM_KINDS)
    if "severity" in change and change["severity"] is not None:
        _one_of(change["severity"], "change.severity", SEVERITIES)


def check_action(action: Any) -> Dict[str, Any]:
    """The stdin object of `chat act` as `POST …/chat/actions` takes it, without `clientKey` (the script derives it),
    checked member by member as `checkChatActionInput` does. A `text` or `change` of `null` counts as absent."""
    if not isinstance(action, dict):
        raise _invalid("action", "standard input must be one JSON object")
    if "clientKey" in action:
        raise _invalid("clientKey", "clientKey is derived by `chat act` from this job and the action: leave it out")
    action = {k: v for k, v in action.items() if not (k in ("text", "change") and v is None)}
    _members(action, "action", ACTION_MEMBERS, ("kind", "target", "binding", "authorisedBy", "reply"))
    kind = action["kind"]
    _one_of(kind, "kind", ACTION_KINDS)
    if not console.is_ulid(action["authorisedBy"]):
        raise _invalid("authorisedBy", "authorisedBy is the id of the owner message this action answers")
    action["reply"] = _reply_text(action["reply"], "reply")
    if kind == "item.create":
        _members(action["target"], "target", ())
        _members(action["binding"], "binding", ())
        text = _members(action.get("text"), "text", ("title", "body"), ("title",))
        change = _members(action.get("change"), "change", ("kind", "severity"), ("kind",))
        _item_fields(text, change)
    elif kind == "item.edit":
        _item_parts(action)
        text = _members(action.get("text", {}), "text", ("title", "body"))
        change = _members(action.get("change", {}), "change", ("kind", "severity"))
        # This and the plan's rule below mirror checkChatActionInput; `action_of_form` judges both first, in form words.
        if not text and not change:
            raise _invalid("text", "an edit names a title, body, kind or severity")
        _item_fields(text, change)
    elif kind == "item.plan":
        _item_parts(action)
        if "text" in action:
            raise _invalid("text", "a plan has no text")
        change = _members(action.get("change"), "change", ("sprint", "move"))
        if ("sprint" in change) == ("move" in change):
            raise _invalid("change", "a plan names exactly one of sprint (a number, or null for none) and move")
        if "move" in change:
            _one_of(change["move"], "change.move", QUEUE_MOVES)
        elif change["sprint"] is not None:
            _positive(change["sprint"], "change.sprint")
    elif kind in RUN_KINDS:
        _members(action["target"], "target", ())
        for member in ("text", "change"):
            if member in action:
                raise _invalid(member, f"{kind} has no {member}")
        _run_binding_shape(kind, action["binding"])
    elif kind in DECISION_KINDS:
        _decision_shape(kind, action)
    else:  # comment.note
        _item_parts(action)
        if "change" in action:
            raise _invalid("change", "a note has no change")
        _text(_members(action.get("text"), "text", ("body",), ("body",))["body"], "text.body", NOTE_MAX)
    return action


def _decision_shape(kind: str, action: Dict[str, Any]) -> None:
    _positive(_members(action["target"], "target", ("item",), ("item",))["item"], "target.item")
    names = ("version", "askId", "revision")
    binding = _members(action["binding"], "binding", names, names)
    _positive(binding["version"], "binding.version")
    if binding["askId"] is not None:
        _positive(binding["askId"], "binding.askId")
    revision = binding["revision"]
    if revision is not None and not (isinstance(revision, str) and _REVISION.match(revision)):
        raise _invalid("binding", "a decision binds the option card's revision, or null")
    if "text" in action:
        raise _invalid("text", f"{kind} has no text: a reject's reason is the owner's own message")
    if kind != "decision.approve" or revision is None:
        if "change" in action:
            raise _invalid("change.choices", "only an approve of a task with options has choices")
        return
    choices = _members(action.get("change", {}), "change", ("choices",), ("choices",))["choices"]
    if not isinstance(choices, list) or not 1 <= len(choices) <= DECISION_QUESTIONS_MAX:
        raise _invalid("change.choices", "choices name every question of the task once")
    for choice in choices:
        _members(choice, "change.choices", ("number", "letter"), ("number", "letter"))
        _one_of(choice["letter"], "change.choices", tuple(DECISION_LETTERS))
        if _positive(choice["number"], "change.choices") > DECISION_QUESTIONS_MAX:
            raise _invalid("change.choices", f"a question's number is at most {DECISION_QUESTIONS_MAX}")
    if len({choice["number"] for choice in choices}) != len(choices):
        raise _invalid("change.choices", "every question is chosen once")


def _run_binding_shape(kind: str, binding: Any) -> None:
    if kind in ("run.start", "run.stop"):
        run = _members(binding, "binding", ("run",), ("run",))["run"]
        if (run is not None) if kind == "run.start" else not console.is_ulid(run):
            raise _invalid("binding", "a start binds the idle team (run null), a stop the run it stops")
        return
    paused_at = _members(binding, "binding", ("pausedAt",), ("pausedAt",))["pausedAt"]
    if (paused_at is not None) if kind == "team.pause" else not (isinstance(paused_at, str)
                                                                    and _PAUSED_AT.match(paused_at)):
        raise _invalid("binding", "a pause binds the running team (pausedAt null), a resume the pause it lifts")


def _refused(kind: str, reason: str) -> ConsoleError:
    """The console's own refusal, judged here from what it answered a moment ago: nothing was sent."""
    return ConsoleError(f"{kind}: {reason}", type="chat-command-refused", reason=reason)


def team_binding(kind: str) -> Dict[str, Any]:
    """The binding of a run kind, read from the console now; the PM never writes one. A start binds the idle team, a
    stop the run that is on, a pause the running team, a resume the pause in force (`pausedAt` of
    `GET …/orchestration`). A console older than that member (team-console#1669) still gets the pause card."""
    try:
        dto = console.orchestration()
    except ConsoleError as exc:
        if exc.type == console.NOT_CUT_OVER:
            raise _refused(kind, "not-console-tracker") from None
        raise
    run, state = dto.get("runId"), dto.get("state")
    if kind == "run.start":
        if run is not None:
            raise _refused(kind, "run-stopping" if state == "stopping" else "run-active")
        return {"run": None}
    if kind == "run.stop":
        if run is None:
            raise _refused(kind, "run-idle")
        if state == "stopping":
            raise _refused(kind, "run-stopping")
        return {"run": run}
    if kind == "team.pause":
        if dto.get("pausedAt") is not None:
            raise _refused(kind, "team-already-paused")
        return {"pausedAt": None}
    if "pausedAt" not in dto:
        raise ConsoleError("the console does not tell this job when the pause began", type="chat-binding-unknown")
    paused_at = dto["pausedAt"]
    if paused_at is None:
        raise _refused(kind, "team-not-paused")
    if not isinstance(paused_at, str) or not _PAUSED_AT.match(paused_at):
        raise ConsoleError("GET orchestration: pausedAt is not an instant", type="unexpected-answer")
    return {"pausedAt": paused_at}


def decision_binding(action: Dict[str, Any]) -> Dict[str, Any]:
    """The whole binding of a decision kind: the version the PM read, and the task's open question and option card as
    the console's inbox has them now. A task with nothing to ask is not in the inbox: both are null. The choices are
    held against the options there first, so a card never misses a question. The inbox shows no imported question and
    ends at the console's row cap, so without a question there the task's own asks are read: an open one is refused
    here, where the console could only answer that the action is stale."""
    number = action["target"]["item"]
    row = next((r for r in console.inbox()["items"] if r.get("number") == number), {})
    revision = row.get("ownerQuestionsRevision")
    choices = (action.get("change") or {}).get("choices")
    if action["kind"] == "decision.approve":
        if revision is None and choices is not None:
            raise _invalid("choices", "choices: this task has no options to choose from: leave choices: out")
        if revision is not None:
            _match_choices(row.get("ownerQuestions"), choices)
    if row.get("askId") is None:
        for ask in console.asks(number):
            if ask.get("state") == "open":
                slug = "ask-imported" if ask.get("source") == "import" else "decision-question-unread"
                raise ConsoleError("the task's open question is not in the inbox", type=slug)
    return {"version": action["binding"]["version"], "askId": row.get("askId"), "revision": revision}


def _match_choices(questions: Any, choices: Optional[List[Dict[str, Any]]]) -> None:
    letters = {}
    for question in questions if isinstance(questions, list) else []:
        options = question.get("options") if isinstance(question, dict) else None
        if not isinstance(options, list) or not all(isinstance(option, dict) for option in options):
            raise ConsoleError("GET inbox: a question has no options", type="unexpected-answer")
        letters[question.get("number")] = [option.get("letter") for option in options]
    if not letters:
        raise ConsoleError("GET inbox: an option card has no questions", type="unexpected-answer")
    wanted = f"this task asks {len(letters)} question(s) with options, so choices: names each once, like 1a 2b"
    chosen = {choice["number"]: choice["letter"] for choice in choices or []}
    if set(chosen) != set(letters):
        raise _invalid("choices", f"choices: {wanted}")
    wrong = next((n for n, letter in chosen.items() if letter not in letters[n]), None)
    if wrong is not None:
        raise _invalid("choices", f"choices: question {wrong} has no option {chosen[wrong]}; {wanted}")


def action_key(job: str, action: Dict[str, Any]) -> str:
    """The action's `clientKey`: the same action for the same owner message from the same job is one action, so a
    rerun after a lost answer is answered by the first row (the console's replay) instead of writing a second one.
    The reply is not part of it: a reworded reply never makes the action new."""
    what = {k: action.get(k) for k in ("kind", "target", "binding", "text", "change", "authorisedBy")}
    canonical = json.dumps(what, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"{job}:a{hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:24]}"


# The plain form `chat act` reads (#1600): the Claude CLI under the chat turn's flags refuses a command holding a
# straight quote or apostrophe while a curly brace is open, so JSON never reaches this script. `name: value` lines,
# then the reply block, then the optional body block: a `reply:` copied into a body is always a repeat, refused.
FIELDS = ("kind", "item", "version", "authorised-by", "sprint", "move", "item-kind", "severity", "title",
          "choices")
BLOCKS = ("reply", "body")  # in this order
BLOCK_INDENT = "  "
# Which names each kind takes, and which it needs (`body` of a create is optional, of a note required).
FORM_NAMES = {
    "item.create": ({"kind", "authorised-by", "item-kind", "severity", "title", "body", "reply"},
                    {"kind", "authorised-by", "item-kind", "title", "reply"}),
    "item.edit": ({"kind", "authorised-by", "item", "version", "item-kind", "severity", "title", "body", "reply"},
                  {"kind", "authorised-by", "item", "version", "reply"}),
    "item.plan": ({"kind", "authorised-by", "item", "version", "sprint", "move", "reply"},
                  {"kind", "authorised-by", "item", "version", "reply"}),
    "comment.note": ({"kind", "authorised-by", "item", "version", "body", "reply"},
                     {"kind", "authorised-by", "item", "version", "body", "reply"}),
    **{kind: ({"kind", "authorised-by", "reply"}, {"kind", "authorised-by", "reply"}) for kind in RUN_KINDS},
    **{kind: ({"kind", "authorised-by", "item", "version", "reply"} | extra,
              {"kind", "authorised-by", "item", "version", "reply"})
       for kind, extra in (("decision.approve", {"choices"}), ("decision.reject", set()), ("decision.done", set()))},
}
EDITED_NAMES = {"title", "body", "item-kind", "severity"}
_FIELD_LINE = re.compile(r"([a-z][a-z-]*):(?: (.*))?\Z")
_DIGITS = re.compile(r"[0-9]{1,20}\Z")
_CHOICE = re.compile(r"([1-9][0-9]?)([a-h])\Z")


def _breaks_a_line(char: str) -> bool:
    # A control character or a Unicode line or paragraph separator: some reader of the value would end the line there.
    return unicodedata.category(char) in ("Cc", "Zl", "Zp")


FORM_NAME_OF = {"text.title": "title", "text.body": "body", "change.kind": "item-kind",
                "change.severity": "severity", "change.sprint": "sprint", "change.move": "move",
                "change.choices": "choices", "target.item": "item",
                "binding.version": "version", "authorisedBy": "authorised-by"}
# A whole JSON member the console may name in a refusal, said as the form lines that make it.
FORM_LINES_OF = {"text": "title: or body:", "change": "item-kind:, severity:, sprint:, move: or choices:", "target": "item:",
                 "binding": "version:"}


def form_field_of(field: Optional[str]) -> str:
    """A request member's name as the PM wrote it in the form."""
    if not field:
        return "the action"
    if field in FORM_LINES_OF:
        return FORM_LINES_OF[field]
    if field in FORM_NAME_OF:
        return FORM_NAME_OF[field] + ":"
    return field + ":" if field in FIELDS + BLOCKS else field


def form_words(detail: str) -> str:
    """A judgement worded with the request's member names, worded with the form's instead."""
    for member, form_name in FORM_NAME_OF.items():
        detail = detail.replace(member, f"{form_name}:")
    return re.sub(r"\bnull\b", "none", detail)


def parse_form(raw: str) -> Dict[str, str]:
    """The names and values of the plain form, strictly: `name: value` lines first, then the `reply:` block, then
    an optional `body:` block, every block line starting with two spaces (an empty line is an empty block line). A
    line in a block can therefore never be read as a field or end the block, whatever it says; an unindented line
    after a block must be the next block's header, so a forgotten indent is refused, never taken as a field, and a
    `reply:` after the body is refused too. A field line holds no control character or line separator."""
    values: Dict[str, str] = {}
    block: Optional[str] = None
    lines: List[str] = []

    def close() -> None:
        while lines and not lines[-1].strip():
            lines.pop()
        while lines and not lines[0].strip():
            lines.pop(0)
        if not lines:
            raise _invalid(block or "action", f"{block}: has no text: indent each of its lines by two spaces")
        values[block or ""] = "\n".join(lines)

    for number, line in enumerate(raw.split("\n"), start=1):
        line = line[:-1] if line.endswith("\r") else line
        if block is not None and (line.startswith(BLOCK_INDENT) or not line.strip()):
            lines.append(line[len(BLOCK_INDENT):] if line.startswith(BLOCK_INDENT) else "")
            continue
        where = f"line {number}"
        breaking = next((char for char in line if _breaks_a_line(char)), None)
        if not line.strip() and breaking is None:
            continue  # a blank line between fields
        match = _FIELD_LINE.match(line.rstrip())
        if match is None and block is not None:
            raise _invalid(where, f"{where} is not indented: every line of {block}: starts with two spaces")
        if breaking is not None:
            raise _invalid(where, f"{where} holds U+{ord(breaking):04X}: a `name: value` line holds no control "
                                  "character or line separator")
        if match is None:
            raise _invalid(where, f"{where} is not a `name: value` line")
        name, value = match.group(1), (match.group(2) or "").strip()
        if name not in FIELDS + BLOCKS:
            raise _invalid(name, f"{name}: is not a name of the form; the names are "
                                 f"{', '.join(n + ':' for n in FIELDS + BLOCKS)}")
        if name in values or name == block:
            raise _invalid(name, f"{name}: is given twice")
        if name in BLOCKS:
            if value:
                raise _invalid(name, f"{name}: stands alone on its line; its text follows, each line indented by two "
                                     "spaces")
            if name == "reply" and block == "body":
                raise _invalid(name, "reply: comes before body:, right after the `name: value` lines")
            if block is not None:
                close()
            block, lines = name, []
            continue
        if block is not None:
            raise _invalid(name, f"{name}: comes after a block; the `name: value` lines come before reply: and body:")
        if not value:
            raise _invalid(name, f"{name}: has no value")
        values[name] = value
    if block is not None:
        close()
    return values


def _number(values: Dict[str, str], name: str) -> int:
    value = values[name]
    if name == "item" and console.is_item_ref(value):
        return console.item_number_of(value)
    if not _DIGITS.match(value):
        raise _invalid(name, f"{name}: must be a number")
    return int(value)


def _choices(value: str) -> List[Dict[str, Any]]:
    """`1a 2b` as the request's choices, in the order of the questions."""
    found = [_CHOICE.match(part) for part in value.replace(",", " ").split()]
    if not found or not all(found):
        raise _invalid("choices", "choices: is the number and letter of each question's option, like 1a 2b")
    return sorted(({"number": int(m.group(1)), "letter": m.group(2)} for m in found if m), key=lambda c: c["number"])


def action_of_form(values: Dict[str, str]) -> Dict[str, Any]:
    """The `POST …/chat/actions` members a parsed form names; `check_action` then judges them as before."""
    kind = values.get("kind")
    if kind not in FORM_NAMES:
        raise _invalid("kind", f"kind: is one of {', '.join(ACTION_KINDS)}")
    allowed, required = FORM_NAMES[kind]
    extra = sorted(set(values) - allowed)
    if extra:
        raise _invalid(extra[0], f"{kind} takes no {', '.join(n + ':' for n in extra)}")
    missing = sorted(required - set(values))
    if missing:
        raise _invalid(missing[0], f"{kind} needs {', '.join(n + ':' for n in missing)}")
    if kind == "item.edit" and not EDITED_NAMES & set(values):
        raise _invalid("title", "item.edit names what changes: title:, body:, item-kind: or severity:")
    if kind == "item.plan" and ("sprint" in values) == ("move" in values):
        raise _invalid("sprint", "item.plan names exactly one of sprint: (a number, or none) and move: (first, up or "
                                 "down)")
    action: Dict[str, Any] = {"kind": kind, "authorisedBy": values["authorised-by"], "reply": values["reply"]}
    if kind in RUN_KINDS:
        action["target"] = {}  # the binding is read from the console by `act`, never written in the form
        return action
    if kind == "item.create":
        action["target"], action["binding"] = {}, {}
    else:
        action["target"] = {"item": _number(values, "item")}
        action["binding"] = {"version": _number(values, "version")}
    text = {k: values[k] for k in ("title", "body") if k in values}
    if text:
        action["text"] = text
    change: Dict[str, Any] = {}
    if "item-kind" in values:
        change["kind"] = values["item-kind"]
    if "severity" in values:
        change["severity"] = None if values["severity"] == "none" else values["severity"]
    if "sprint" in values:
        change["sprint"] = None if values["sprint"] == "none" else _number(values, "sprint")
    if "move" in values:
        change["move"] = values["move"]
    if "choices" in values:
        change["choices"] = _choices(values["choices"])
    if change or kind == "item.plan":
        action["change"] = change
    return action


def act(raw: str) -> Dict[str, Any]:
    """Posts one chat action and says what the console made of it: `executed` (with the item's key and link),
    `proposed` (a card the owner confirms), or `already-open` (the same card was open: nothing written, the reply
    not sent). `reply_sent` says whether the reply went into the thread with it."""
    refuse_marker(raw, "action")
    parsed = action_of_form(parse_form(raw))
    if parsed["kind"] in RUN_KINDS:
        parsed["binding"] = team_binding(parsed["kind"])
    elif parsed["kind"] in DECISION_KINDS:
        parsed["binding"] = decision_binding(parsed)
    try:
        action = check_action(parsed)
    except ConsoleError as exc:
        # The judgement speaks the request's member names; the PM wrote the form's.
        raise _invalid(FORM_NAME_OF.get(exc.field or "", exc.field) or "action", form_words(exc.detail)) from None
    body = dict(action, clientKey=action_key(own_job_id(), action))
    status, dto, headers = console.request_with_status("POST", console.project_path("chat", "actions"), body)
    if not isinstance(dto, dict) or not console.is_ulid(dto.get("id")) or not isinstance(dto.get("state"), str) \
            or dto.get("kind") != action["kind"]:
        raise ConsoleError("POST chat/actions: the answer is not this action", type="unexpected-answer")
    replayed = headers.get("idempotent-replayed") == "true"
    state = dto["state"]
    # 200 without the replay mark: an identical card was already open, and the console wrote nothing, reply included.
    outcome = state if status == 201 or replayed else "already-open"
    link = dto.get("link") if isinstance(dto.get("link"), dict) else {}
    key = console.text_of(link, "itemKey")
    number = console.item_number_of(key) if key and console.is_item_ref(key) else None
    return {"outcome": outcome, "state": state, "action": dto["id"], "kind": dto["kind"], "item": key,
            "url": console.item_url(number) if number is not None else None,
            "confirm_with": console.text_of(dto, "confirmWith"), "expires_at": console.text_of(dto, "expiresAt"),
            "reply_sent": outcome != "already-open", "replayed": replayed}


def refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused `chat reply` (or read) means for the job that sent it; None for any other error."""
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


def files_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused `chat files` means for the turn; None for an error of the job itself, which `refusal` words."""
    say = "say in the reply that you could not open the file, never guess what it shows"
    if exc.type in ("owner-only", "not-found"):  # a console without the message's own route
        return f"this console does not open files from the chat yet: {say}"
    if exc.type == "message-without-files":
        return "this message has no files: take the message id and file ids from `chat unanswered` or `chat thread`"
    if exc.type in ("chat-message-not-found", "file-unknown"):
        return ("no such message or file in this chat: take the message id and its file ids from `chat unanswered` or "
                "`chat thread`; files of tasks are not opened here")
    explained = fileslib.refusal(exc)
    return None if explained is None else f"{explained}; {say}"


# What a refused `chat act` means. Every refusal wrote nothing, the reply included, and each ends in one of these.
TELL = ("Nothing was written: tell the owner in one `CH reply` what was not done and why, and offer the option; never "
        "pick another sprint, place or task yourself")
# The same end for a refusal that allows one more send: without the "only if", a sent retry would get a second reply.
TELL_UNLESS_RESENT = ("Nothing was written. Only if you do not send it again, or that send fails too: tell the owner in "
                      "one `CH reply` what was not done and why; never pick another sprint, place or task yourself")
RESENDABLE_SLUGS = ("chat-action-stale", "chat-action-conflict", "rate-limited", "chat-action-invalid", "input-invalid")
FIX_MEMBER = "If it is a slip in the form, correct that line alone and send once more"
STOP = "Nothing was written and this job can write nothing more: stop"
NO_ACTIONS = ("this console takes no chat actions here ({slug}). Nothing was written: answer in one `CH reply` as "
              "before, where the owner does it and the ready text, never as if it were done")
# Slugs that mean the console (or project) has no chat actions at all: a console before slice 2a answers a job on an
# unknown path with 403 `owner-only` (jobScopeMiddleware runs before the route table), a GitHub-Issues project 409.
NO_ACTIONS_SLUGS = ("owner-only", "not-found", "tracker-not-cut-over")
EXIT_NO_ACTIONS = console.EXIT_NOT_CUT_OVER  # the exit the skill's fallback reads, the same as a GitHub project's
# The job's own credentials or lease are gone (team-console auth/job-auth.ts, auth/runner-auth.ts).
JOB_GONE_SLUGS = ("job-finished", "chat-reply-cap", "job-token-invalid", "job-lease-expired", "job-runner-missing",
                  "job-runner-mismatch", "runner-revoked", "runner-jwt-missing", "runner-jwt-invalid",
                  "runner-jwt-expired", "runner-jwt-replayed")
# The request may have reached the console: what happened to it is not known from here.
UNKNOWN_OUTCOME = ("timeout", "unreachable", "unexpected-answer", "not-json", "answer-too-large", "http-error")
ACT_REFUSALS = {
    "chat-key-reused": "this job already sent a different action under the same key (chat-key-reused)",
    "chat-action-stale": ("what the action was bound to changed since it was read (chat-action-stale). If it still "
                          "fits what the owner asked: for a task, `B show` it and send once more with the new "
                          "version; for the team, send the same command once more, which reads the team again. "
                          "Stale again: the owner does it in the console"),
    "chat-action-conflict": ("another write changed the same task at once (chat-action-conflict). The same command "
                             "may be sent once more"),
    "chat-action-role": "only the pm writes chat actions; this job is another role (chat-action-role)",
    "chat-job-kind": "only the project's chat job writes chat actions; this is another kind of job (chat-job-kind)",
    "chat-kind": "the console refuses this write to a chat job (chat-kind)",
    "item-not-found": "no such task in this project (item-not-found); ask the owner which one they mean",
    "item-closed": "the task is closed and cannot be planned (item-closed)",
    "comment-kind": "the console does not let this job write that note (comment-kind)",
    "sprint-frozen": "that sprint is frozen before its demo and takes no new tasks (sprint-frozen)",
    "project-not-found": "the console does not know this project for this job (project-not-found)",
    "payload-too-large": "the action is too large for the console (payload-too-large); a shorter text may be sent",
    "rate-limited": "the console is busy (rate-limited); the same command may be sent once more",
    "csrf": "the console refused the request's form (csrf)",
    "unsupported-media-type": "the console refused the request's form (unsupported-media-type)",
    "decision-command": ("the task does not wait for this answer from the owner (decision-command): `B show` says what "
                         "it asks; a task with no question is only approved, and only while it is proposed"),
    "ask-not-open": "the task's question was answered or replaced since it was read (ask-not-open)",
    "ask-imported": ("the question came from the old tracker and is confirmed again in the console first "
                     "(ask-imported)"),
    "decision-question-unread": ("the console did not list the task's open question for this job "
                                 "(decision-question-unread): the owner answers it on the task's page → «Утвердить» or "
                                 "«Отклонить»"),
    "question-changed": "the task's options changed since they were read (question-changed)",
    "already-answered": "the owner already decided this (already-answered): `B show` has the decision",
    "answer-choices-invalid": "the options chosen do not fit the task's questions (answer-choices-invalid)",
}


# `decision-console-only` reasons (CHAT_DECISION_CONSOLE_ONLY_REASONS): why the chat takes no such decision, and where
# the owner makes it.
CONSOLE_ONLY = {
    "release": "a release is decided in the console: «Вопросы» → «Проводим» or «Переносим»",
    "design": "a design is approved where the owner sees it: «Вопросы», or the task's page → «Утвердить» or «Отклонить»",
    "sensitive": "money, access, legal and release questions are decided in the console only: «Вопросы», or the task's "
                 "page → «Утвердить» or «Отклонить»",
    "untrusted-options": "the text of these options is not the owner's own, so the owner chooses where all of it is "
                         "shown: «Вопросы», or the task's page → «Утвердить»",
    "protected": "a security task or a release blocker is approved on its page: «Статус» → «Одобрено»",
}


def console_only(reason: Optional[str]) -> str:
    words = CONSOLE_ONLY.get(reason or "") or "this one is decided in the console: «Вопросы», or the task's page"
    return f"{words} (decision-console-only, {reason or 'no reason given'})"


# `decision-reason-invalid`: the reason of a reject is the owner's cited message, whole, and the PM never writes one.
REJECT_REASONS = {
    "missing": "the owner's message gives no reason for the reject: ask for it in one question; their answer is the "
               "message to cite then",
    "too-long": "the owner's message is too long for a reason, and it is never cut: ask for a shorter one",
    "other-item": "the owner's message rejects another task than this one: read it again, and ask which one if unsure",
}


def reject_reason(reason: Optional[str]) -> str:
    words = REJECT_REASONS.get(reason or "") or "the owner's message cannot be the reason of a reject: ask for one"
    return f"{words} (decision-reason-invalid, {reason or 'no reason given'})"


# `chat-command-refused` reasons (CHAT_COMMAND_REFUSALS), in plain words with what the owner does instead. The
# console's names of its sections and buttons are quoted as it shows them.
COMMAND_REFUSALS = {
    "start-off": "starting the team from the chat is switched off on this console: the owner starts it with the "
                 "«Запустить команду» button on «Доска»",
    "not-console-tracker": "only a project on the console's own task list is run from the chat: here the owner uses "
                           "the console's buttons — «Доска» → «Запустить команду» or «Остановить», «Действия» → "
                           "«Приостановить» or «Возобновить»",
    "team-paused": "the team is paused: it can start only after the pause is lifted, which the owner does by writing "
                   "«продолжай»",
    "run-active": "the team is already working",
    "run-stopping": "the team is already stopping after its current step; it can be started again once it stopped",
    "run-idle": "the team is not working, so there is nothing to stop",
    "team-already-paused": "the team is already paused",
    "team-not-paused": "the team is not paused, so there is nothing to lift",
    "no-runner": "no runner serves this project yet: the owner connects one in «Настройки» → «Раннеры»",
    "runner-offline": "the project's runner is not online or is paused now: the owner starts it and asks again",
    "access-source-hosted": "this project works on a Claude subscription and cannot run on GitHub Actions: the owner "
                            "checks «Настройки» → «Проекты» → the project → «Команда» → «Как команда обращается к "
                            "Claude»",
    "job-exists": "the team was already started another way and is still working; wait until it finishes",
    "budget-stop": "the month's budget stopped the team, and only the console lifts that: the owner does it on "
                   "«Доска» or in «Ждут вас»",
    "pause-changed": "the pause is no longer the one that was read, so nothing was lifted: the owner looks at why the "
                     "team is paused and writes «продолжай» again",
    "account-stopped": "all work of the account is stopped, and only the console resumes it",
}


def command_refusal(reason: Optional[str]) -> str:
    words = COMMAND_REFUSALS.get(reason or "")
    return (f"{words} (chat-command-refused, {reason})" if words
            else f"the console did not do it (chat-command-refused, {reason or 'no reason given'})")


def act_refusal(exc: ConsoleError) -> str:
    """What a refused or failed `chat act` means and what the PM does next; never None, so no refusal is silent."""
    slug = exc.type
    if slug in NO_ACTIONS_SLUGS:
        return NO_ACTIONS.format(slug=slug)
    if slug in UNKNOWN_OUTCOME or (exc.status or 0) >= 500:
        return (f"no usable answer came back ({exc}), so whether the action was written is unknown. The same command "
                "may be sent once more: a repeat is answered with the first result, never written twice. Else tell "
                "the owner in one `CH reply` that it may not have been done; never say it was")
    if slug in JOB_GONE_SLUGS:
        return f"this chat job cannot write any more ({slug}). {STOP}"
    if slug == "body-secret":
        return (f"the {exc.field or 'action'} carries a secret ({exc.kind or 'credential'}) (body-secret): remove it "
                "and send again, never tell the owner its value")
    if slug == "chat-action-invalid" and exc.field == "kind":
        # Every kind of the form is known here, so the console is older than this one.
        why = ("this console does not take that kind of action from the chat yet (chat-action-invalid, kind:): the "
               "owner does it in the console")
        return f"{why}. {TELL}"
    if slug == "chat-action-invalid":
        why = (f"the console refused the action: {form_words(exc.detail or '')} (chat-action-invalid, "
               f"{form_field_of(exc.field)}). {FIX_MEMBER}")
    elif slug == "input-invalid":
        why = f"the action was not sent ({exc}). {FIX_MEMBER}"
    elif slug == "item-invalid":
        field = form_field_of(exc.field)
        what = "that sprint is closed or unknown" if exc.field == "sprint" else f"{field} is not valid"
        why = f"{what} (item-invalid, {field}): {form_words(exc.detail or '')}"
    elif slug == "chat-action-unauthorised":
        why = _unauthorised(exc.reason)
    elif slug == "chat-command-refused":
        why = command_refusal(exc.reason)
    elif slug == "decision-console-only":
        why = console_only(exc.reason)
    elif slug == "decision-reason-invalid":
        why = reject_reason(exc.reason)
    elif slug == "chat-binding-unknown":
        why = ("the console does not tell this job when the team's pause began, so no resume card can be made "
               "(chat-binding-unknown): tell the owner that writing «продолжай» lifts the pause")
    elif slug == "chat-action-cap":
        who = "this owner message" if exc.cap == "message" else "this job"
        why = f"{who} has used its actions (chat-action-cap); the owner can ask again in a new message"
    elif slug.startswith("transition-"):
        why = (f"the approved title and body are the owner's ({slug}, edit-after-approval); a note is the option"
               if exc.reason == "edit-after-approval" else f"the tracker does not let the PM make this change ({slug})")
    else:
        why = ACT_REFUSALS.get(slug) or f"the action failed ({exc})"
    return f"{why}. {TELL_UNLESS_RESENT if slug in RESENDABLE_SLUGS else TELL}"


def act_exit_code(exc: ConsoleError) -> int:
    return EXIT_NO_ACTIONS if exc.type in NO_ACTIONS_SLUGS else console.EXIT_ERROR


def _unauthorised(reason: Optional[str]) -> str:
    if reason == "too-old":
        return ("the owner's message is over 30 minutes old and authorises nothing now (chat-action-unauthorised): "
                "ask whether they still want it")
    return ("authorisedBy is not an owner message of this project (chat-action-unauthorised): it must be the id of "
            "the waiting owner message that asks for this action, from `CH unanswered`")


def _item(dto: Dict[str, Any]) -> Dict[str, Any]:
    issue = console.as_issue(dto)
    return {k: issue[k] for k in ("number", "key", "title", "url", "kind", "status")}


def _pull_requests() -> Dict[str, Any]:
    dto, _ = console.request("GET", console.project_path("prs", state="open", limit=PULL_REQUESTS_MAX))
    rows = dto.get("pullRequests") if isinstance(dto, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ConsoleError("GET prs: the answer has no 'pullRequests' list", type="unexpected-answer")
    return {"open": [{"number": r.get("number"), "title": console.text_of(r, "title"), "url": console.text_of(r, "url"),
                      "ci": console.text_of(r, "ci"), "ci_stale": r.get("ciStale") is True,
                      "draft": r.get("draft") is True} for r in rows],
            "more": dto.get("next") is not None}


TEAM_PAUSERS = ("owner", "system:budget", "system:failure-streak", "other")  # CHAT_TEAM_PAUSERS


def _run() -> Dict[str, Any]:
    dto = console.orchestration()
    run = {"state": dto["state"], "steps": dto["steps"], "wait_reason": console.text_of(dto, "waitReason"),
           "children": {k: dto["children"][k] for k in ("queued", "running", "finished", "failed")}}
    # Who paused the team, where the console tells a job (the same read `chat act` binds a resume to); else absent,
    # and the PM does not guess the cause.
    if dto.get("pausedBy") in TEAM_PAUSERS:
        run["paused_by"] = dto["pausedBy"]
    return run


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
        return [{"number": s.get("number"), "title": console.sprint_title(s), "demo": console.text_of(s, "dueOn"),
                 "open": s.get("openCount")}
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
