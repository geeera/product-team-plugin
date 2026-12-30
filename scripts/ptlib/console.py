"""The team console's tracker API (geeera/team-console ADR 0006) for the plugin scripts.

A run is configured by TC_API_URL (the base, already ending in /api/v1), TC_JOB_TOKEN, TC_PROJECT (its project slug),
TC_RUNNER_SOCKET (HTTP over the runner's Unix socket, whose proxy adds the runner's own credentials) and
TC_CONSOLE_URL (the public origin, for links). In a runner's job the address, the socket and the job's id are the job
folder's, whatever the variables said (`jobroot`). The client sends `Authorization: Bearer
<TC_JOB_TOKEN>` and otherwise only the headers that proxy forwards; it never writes the token into an error, a log
line or an exception chain. Everything the console returns is data: callers validate it, never act on its text.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import socket
import stat
import sys
import time
import unicodedata
import urllib.parse
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Set, Tuple, Union

from . import jobroot, transport

# The runner's proxy cuts a request at 60 s; an attempt must give up first so its retry still has a chance.
ATTEMPT_DEADLINE = 55.0
BODY_LIMIT = 256 * 1024  # the proxy's PROXY_BODY_MAX_BYTES
PAGE_LIMIT = 100
DETAIL_LIMIT = 300
EXIT_ERROR = 1
EXIT_NOT_CUT_OVER = 3
NOT_CUT_OVER = "tracker-not-cut-over"
FINAL_5XX = ("attachments-off", "attachments-budget")  # 503s that stay the same for the rest of the day
DOWNLOAD_DEADLINE = 600.0  # a 200 MB file at the slowest link worth waiting for
DOWNLOAD_IDLE = 60.0  # the runner's proxy cuts a stalled file after 30 s, so this is only the backstop

_TOKEN = re.compile(r"^[\x21-\x7e]+$")  # header-safe: a CR/LF or space would split or corrupt the header
_PROJECT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_RETRY_AFTER = re.compile(r"^\d{1,6}$")
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_-]{8,128}$")  # what the console accepts (tracker/idempotency.ts)
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u0085\u2028\u2029]")  # C0, DEL and the Unicode line separators
_ETAG = re.compile(r'(W/)?"[\x21\x23-\x7e]{0,200}"')  # RFC 9110 entity-tag; the console sends `"<version>"`


class ConsoleError(RuntimeError):
    """A refused or failed console call, parsed from the RFC 9457 problem when there is one.

    str() is `<status> <type> (<field>): <detail>`; it never carries the token or a response body."""

    def __init__(self, detail: str, *, status: Optional[int] = None, type: str = "request-failed",
                 field: Optional[str] = None, reason: Optional[str] = None, kind: Optional[str] = None,
                 retry_after: Optional[int] = None, cap: Optional[str] = None,
                 verdict_given: Tuple[str, ...] = (), tries_used: Tuple[str, ...] = ()):
        self.status, self.type, self.detail = status, type, detail
        self.field, self.reason, self.kind, self.retry_after = field, reason, kind, retry_after
        self.cap = cap  # which budget a 409 `chat-action-cap` ran out of: `message` or `job`
        # the review roles a 409 `review-repeated` refuses, by reason
        self.verdict_given, self.tries_used = verdict_given, tries_used
        head = " ".join(p for p in (str(status) if status is not None else "", type) if p)
        super().__init__(f"{head}{f' ({field})' if field else ''}: {detail}")

    @property
    def exit_code(self) -> int:
        return EXIT_NOT_CUT_OVER if self.type == NOT_CUT_OVER else EXIT_ERROR


@dataclass(frozen=True)
class Config:
    api_url: str
    project: str
    token: str = field(repr=False)
    runner_socket: Optional[str] = None
    console_url: Optional[str] = None


def _base_url(name: str, raw: str) -> urllib.parse.SplitResult:
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password \
            or parts.query or parts.fragment:
        raise ConsoleError(f"{name} must be an http(s) URL without credentials, query or fragment",
                           type="config-invalid", field=name)
    return parts


def config(environ: Optional[Mapping[str, str]] = None) -> Config:
    """The job's console settings; a missing or unusable variable is an error that names it (never its value)."""
    env = os.environ if environ is None else environ

    def required(name: str) -> str:
        value = env.get(name, "").strip()
        if not value:
            raise ConsoleError(f"{name} is not set: run this inside a console job", type="config-missing",
                               field=name)
        return value

    api_url, token, project = required("TC_API_URL"), required("TC_JOB_TOKEN"), required("TC_PROJECT")
    if not _TOKEN.match(token):
        raise ConsoleError("TC_JOB_TOKEN is not a bearer token (printable ASCII, no spaces)",
                           type="config-invalid", field="TC_JOB_TOKEN")
    if not _PROJECT.match(project):
        raise ConsoleError("TC_PROJECT is not a project slug", type="config-invalid", field="TC_PROJECT")
    base = _base_url("TC_API_URL", api_url)
    runner_socket = env.get("TC_RUNNER_SOCKET", "").strip() or None
    if runner_socket is not None and not os.path.isabs(runner_socket):
        raise ConsoleError("TC_RUNNER_SOCKET must be an absolute path", type="config-invalid",
                           field="TC_RUNNER_SOCKET")
    # Over the socket the runner is the only hop; anywhere else the token must not cross a network in clear.
    if runner_socket is None and base.scheme == "http" and not transport.is_loopback(base.hostname or ""):
        raise ConsoleError("TC_API_URL must be https unless it is a loopback address or TC_RUNNER_SOCKET is set",
                           type="config-invalid", field="TC_API_URL")
    console_url = env.get("TC_CONSOLE_URL", "").strip() or None
    if console_url is not None:
        _base_url("TC_CONSOLE_URL", console_url)
    return Config(api_url=api_url.rstrip("/"), project=project, token=token, runner_socket=runner_socket,
                  console_url=console_url.rstrip("/") if console_url else None)


class UnixHTTPConnection(http.client.HTTPConnection):
    """HTTP/1.1 over a Unix socket (the runner's job socket, ADR R4); the URL's host only names the Host header."""

    def __init__(self, path: str, host: str, timeout: float):
        super().__init__(host, timeout=timeout)
        self.socket_path = path

    def connect(self) -> None:
        check_socket(self.socket_path)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            sock.connect(self.socket_path)
        except BaseException:
            sock.close()
            raise
        self.sock = sock


def _job_identity() -> Tuple[int, Set[int]]:
    """This process's effective uid and the gids it belongs to (its own seam, narrower than mocking the three
    `os` calls separately)."""
    return os.geteuid(), {os.getegid(), *os.getgroups()}


def check_socket(path: str) -> None:
    """Refuses a TC_RUNNER_SOCKET the job cannot trust with its token: not a socket (a symlink, a file), open to
    every user, or owned by another user who shares no group with the job. The runner makes it 0600 for its own
    user, or 0660 under a group the job user is in (team-console runner socket-server.ts, backends/user.ts).
    A missing path is the OSError connect would raise, so it stays `unreachable`."""
    info = os.lstat(path)
    problem = None
    if not stat.S_ISSOCK(info.st_mode):
        problem = "is not a socket"
    elif info.st_mode & stat.S_IWOTH:
        problem = "is writable by every user"
    elif hasattr(os, "geteuid"):
        euid, gids = _job_identity()
        if info.st_uid not in (euid, 0) and info.st_gid not in gids:
            problem = "belongs to another user and none of this job's groups"
    if problem:
        raise ConsoleError(f"TC_RUNNER_SOCKET {problem}: not the runner's job socket", type="socket-untrusted",
                           field="TC_RUNNER_SOCKET")


def _connection(cfg: Config, timeout: float) -> http.client.HTTPConnection:
    base = urllib.parse.urlsplit(cfg.api_url)
    if cfg.runner_socket:
        return UnixHTTPConnection(cfg.runner_socket, base.netloc, timeout)
    if base.scheme == "https":
        return http.client.HTTPSConnection(base.netloc, timeout=timeout)
    return http.client.HTTPConnection(base.netloc, timeout=timeout)


def join_path(*segments: Any, **query: Any) -> str:
    """A path under the API base with each segment escaped; query values of None are left out."""
    text = "/".join(urllib.parse.quote(str(s), safe="") for s in segments)
    params = [(k, str(v)) for k, v in query.items() if v is not None]
    return f"{text}?{urllib.parse.urlencode(params)}" if params else text


def project_path(*segments: Any, **query: Any) -> str:
    return join_path("projects", config().project, *segments, **query)


def _redact(text: str, token: str) -> str:
    return text.replace(token, "[redacted]") if token else text


def _problem(status: int, payload: bytes, headers: Dict[str, str], token: str) -> ConsoleError:
    try:
        body = json.loads(payload.decode("utf-8")) if payload else None
    except ValueError:
        body = None
    retry_after = headers.get("retry-after", "").strip()
    retry = int(retry_after) if _RETRY_AFTER.match(retry_after) else None
    if not isinstance(body, dict):
        # Not a problem document (a proxy's error page, say): its text is never quoted.
        return ConsoleError(f"HTTP {status} without a problem body", status=status, type="http-error",
                            retry_after=retry)

    def text(name: str, limit: int = 100) -> Optional[str]:
        value = body.get(name)
        if not isinstance(value, str) or not value:
            return None
        # One line, always: a console answer must not add lines to what an agent reads as tool output.
        return transport.clip(_CONTROL.sub(" ", _redact(value, token)), limit)

    def roles(name: str) -> Tuple[str, ...]:
        value = body.get(name)
        return tuple(role for role in REVIEW_ROLES if role in value) if isinstance(value, list) else ()

    kind = (text("type", 200) or "about:blank").rstrip("/").rsplit("/", 1)[-1]
    detail = text("detail", DETAIL_LIMIT) or text("title") or f"HTTP {status}"
    # `reason` names a transition refusal, `kind` the sort of secret a 422 `body-secret` found (never its value).
    return ConsoleError(detail, status=status, type=kind, field=text("field"), reason=text("reason"),
                        kind=text("kind"), retry_after=retry, cap=text("cap"),
                        verdict_given=roles("verdictGiven"), tries_used=roles("triesUsed"))


@contextlib.contextmanager
def _exchange(cfg: Config, method: str, target: str, data: Optional[bytes], headers: Dict[str, str],
              deadline: float, seconds: float, idle: float) -> Iterator[Tuple[http.client.HTTPResponse, float]]:
    """One request sent; yields the open answer and this attempt's own deadline (at most `seconds` from now, each
    read at most `idle`). What goes wrong while the caller reads it is mapped here as well."""
    now = time.monotonic()
    if now >= deadline:
        raise transport.Deadline()
    attempt_deadline = min(deadline, now + seconds)
    conn = _connection(cfg, min(idle, attempt_deadline - now))
    # Every read, the status line and headers included, waits at most what is left of this attempt.
    conn.response_class = transport.deadline_response(attempt_deadline, idle)  # type: ignore[assignment]
    where = f"{method} {target}"
    resp = None
    try:
        conn.connect()
        if conn.sock is not None:
            # Sending gets only what connect left.
            conn.sock.settimeout(min(idle, transport.remaining(attempt_deadline)))
        # putrequest, not request(): no Accept-Encoding or other header the proxy would drop.
        conn.putrequest(method, target, skip_accept_encoding=True)
        for name, value in headers.items():
            conn.putheader(name, value)
        conn.endheaders(data)
        resp = conn.getresponse()
        yield resp, attempt_deadline
    except transport.Deadline:
        if time.monotonic() >= deadline:
            raise
        raise transport.Retryable(ConsoleError(f"{where}: no complete answer within {seconds:g} s",
                                               type="timeout")) from None
    except transport.TooLarge as exc:
        raise ConsoleError(f"{where}: {exc}", type="answer-too-large") from None
    except ValueError:
        # http.client refusing a header value or the target; its message would quote the value.
        raise ConsoleError(f"{where}: a request header or the path is not valid HTTP",
                           type="request-invalid") from None
    except (OSError, http.client.HTTPException) as exc:
        # The exception's class and errno only: its text could quote what was being sent.
        error = ConsoleError(f"{where} failed: {type(exc).__name__}"
                             f"{f' (errno {exc.errno})' if getattr(exc, 'errno', None) else ''}",
                             type="timeout" if transport.is_timeout(exc) else "unreachable")
        raise transport.network_failure(exc, error, deadline) from None
    finally:
        # `_DeadlineReader` holds a reference to the socket: close `resp` explicitly, not just the connection,
        # or a read stopped early (`TooLarge`, `Deadline` mid-body) leaves the fd open until GC.
        if resp is not None:
            resp.close()
        conn.close()


def _headers_of(resp: http.client.HTTPResponse) -> Dict[str, str]:
    return {k.lower(): v for k, v in resp.getheaders()}


def _attempt(cfg: Config, method: str, target: str, data: Optional[bytes], headers: Dict[str, str],
             deadline: float) -> Tuple[int, Dict[str, str], bytes]:
    with _exchange(cfg, method, target, data, headers, deadline, ATTEMPT_DEADLINE, ATTEMPT_DEADLINE) as (resp, until):
        payload = transport.read_until(resp, until, ATTEMPT_DEADLINE, transport.RESPONSE_LIMIT)
        return resp.status, _headers_of(resp), payload


def _target(cfg: Config, path: str) -> str:
    return f"{urllib.parse.urlsplit(cfg.api_url).path.rstrip('/')}/{path.lstrip('/')}"


def request(method: str, path: str, body: Any = None, *, etag: Optional[str] = None,
            idempotency_key: Optional[str] = None) -> Tuple[Any, Dict[str, str]]:
    """One call to `<TC_API_URL>/<path>` → (JSON or None, lower-cased headers); see `request_with_status`."""
    _, answer, headers = request_with_status(method, path, body, etag=etag, idempotency_key=idempotency_key)
    return answer, headers


def request_with_status(method: str, path: str, body: Any = None, *, etag: Optional[str] = None,
                        idempotency_key: Optional[str] = None) -> Tuple[int, Any, Dict[str, str]]:
    """One call to `<TC_API_URL>/<path>` → (2xx status, JSON or None, lower-cased headers).

    Every write carries an Idempotency-Key (the console requires one): `idempotency_key`, else a fresh uuid4 for
    this logical write. Its retry reuses the key, so the console replays instead of writing twice; that is why a
    write may be retried at all. One retry after a timeout or a 5xx, for reads and writes; a 4xx never is."""
    cfg = config()
    method = method.upper()
    budget = transport.deadline_seconds(ConsoleError)
    deadline = time.monotonic() + budget
    target = _target(cfg, path)
    headers = {"Authorization": f"Bearer {cfg.token}", "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(data) > BODY_LIMIT:
            raise ConsoleError(f"the request body is {len(data)} bytes, over the runner's {BODY_LIMIT // 1024} KB",
                               type="body-too-large")
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(data))
    if etag is not None:
        if not _ETAG.fullmatch(etag):
            raise ConsoleError("the If-Match value is not an entity tag", type="etag-invalid")
        headers["If-Match"] = etag
    if method != "GET":
        key = idempotency_key or str(uuid.uuid4())
        if not _IDEMPOTENCY_KEY.match(key):
            raise ConsoleError("the Idempotency-Key must be 8 to 128 letters, digits, _ or -",
                               type="idempotency-key")
        headers["Idempotency-Key"] = key

    def attempt() -> Tuple[int, Any, Dict[str, str]]:
        status, answer_headers, payload = _attempt(cfg, method, target, data, headers, deadline)
        return (status, *_answer(cfg, method, path, status, answer_headers, payload))

    return transport.run(attempt, attempts=2, deadline=deadline,
                         on_deadline=lambda: ConsoleError(f"{method} {path}: no complete answer within "
                                                          f"{budget:g} s (PT_HTTP_DEADLINE)", type="timeout"))


def _answer(cfg: Config, method: str, path: str, status: int, headers: Dict[str, str],
            payload: bytes) -> Tuple[Any, Dict[str, str]]:
    """A 2xx answer as (JSON or None, headers); a 4xx raised as its problem, a 5xx as a Retryable one."""
    if 200 <= status < 300:
        if not payload.strip():
            return None, headers
        try:
            return json.loads(payload.decode("utf-8")), headers
        except ValueError:
            raise ConsoleError(f"{method} {path}: HTTP {status} answered with something other than JSON",
                               status=status, type="not-json") from None
    raise _refused(status, payload, headers, cfg.token)


def _refused(status: int, payload: bytes, headers: Dict[str, str], token: str) -> Exception:
    """What a non-2xx answer raises: its problem, or a Retryable one for a 5xx that may pass."""
    error = _problem(status, payload, headers, token)
    return transport.Retryable(error) if status >= 500 and error.type not in FINAL_5XX else error


def download(path: str, size: int, write: Callable[[bytes], Any], restart: Callable[[], Any]) -> None:
    """The bytes of one file, `size` of them, handed to `write` as they arrive and never held whole. Fewer or more
    bytes than `size` is an error, so a cut-off file never passes for the file. One retry, from the first byte, after
    a failure that may pass; `restart` runs before each try and drops what the last one wrote."""
    cfg = config()
    deadline = time.monotonic() + DOWNLOAD_DEADLINE
    headers = {"Authorization": f"Bearer {cfg.token}", "Accept": "*/*"}

    received = 0

    def receive() -> None:
        nonlocal received
        with _exchange(cfg, "GET", _target(cfg, path), None, headers, deadline, DOWNLOAD_DEADLINE,
                       DOWNLOAD_IDLE) as (resp, until):
            if resp.status != 200:
                payload = transport.read_until(resp, until, DOWNLOAD_IDLE, BODY_LIMIT)
                refused = _refused(resp.status, payload, _headers_of(resp), cfg.token)
                # The job has as many files open as the runner allows: one of them ends soon.
                raise transport.Retryable(refused) if isinstance(refused, ConsoleError) \
                    and refused.type == "proxy-file-streams-limit" else refused
            while received <= size:
                chunk = resp.read1(transport.CHUNK)
                if not chunk:
                    return
                received += len(chunk)
                if received <= size:
                    write(chunk)

    def attempt() -> None:
        nonlocal received
        restart()
        received = 0
        try:
            receive()
        except ConsoleError as exc:
            # The proxy cuts the connection when the console stops midway: that may pass.
            raise (transport.Retryable(exc) if exc.type == "unreachable" and received else exc) from None
        if received > size:  # not a cut: the same answer would come again, and count against the job again
            raise ConsoleError(f"GET {path}: more than the {size} bytes arrived", type="file-too-long")
        if received < size:
            raise transport.Retryable(ConsoleError(f"GET {path}: only part of the {size} bytes arrived",
                                                   type="file-incomplete"))

    transport.run(attempt, attempts=2, deadline=deadline,
                  on_deadline=lambda: ConsoleError(f"GET {path}: the file did not arrive within "
                                                   f"{DOWNLOAD_DEADLINE:g} s", type="timeout"))


def _item_cursor(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def pages(path: str, member: str, *, cursor_member: str = "next", is_cursor: Callable[[Any], bool] = _item_cursor,
          start: Any = None, limit: Optional[int] = PAGE_LIMIT) -> Iterator[Dict[str, Any]]:
    """Each page of a cursor-paged list (`?after=<cursor>&limit=100`), in the order the console returns them; every
    page is an object with a `member` list of objects. Item lists page by `next`, the last row's item number in queue
    order (so it need not grow); job lists by `nextCursor`, a job id, from `after=start`. A cursor that repeats would
    loop and is an error, as is one `is_cursor` does not accept."""
    seen: Set[Any] = set()
    after = start
    joiner = "&" if "?" in path else "?"
    for _ in range(10_000):  # a cursor that never ends is a console bug, not a reason to loop forever
        query = urllib.parse.urlencode(([("limit", limit)] if limit is not None else [])
                                       + ([("after", after)] if after is not None else []))
        page, _ = request("GET", f"{path}{joiner}{query}" if query else path)
        if not isinstance(page, dict) or not isinstance(page.get(member), list) \
                or not all(isinstance(row, dict) for row in page[member]):
            raise ConsoleError(f"GET {path}: the answer has no {member!r} list of objects", type="unexpected-answer")
        yield page
        cursor = page.get(cursor_member)
        if cursor is None:
            return
        if not is_cursor(cursor) or cursor in seen:
            raise ConsoleError(f"GET {path}: the next cursor {cursor!r} does not advance", type="unexpected-answer")
        seen.add(cursor)
        after = cursor
    raise ConsoleError(f"GET {path}: more than 10000 pages", type="unexpected-answer")


def list_all(path: str, member: str) -> List[Any]:
    """Every row of a cursor-paged list, in the order the console returns them."""
    return [row for page in pages(path, member) for row in page[member]]


def item(number: int) -> Tuple[Dict[str, Any], str]:
    """The item and its ETag (the version an If-Match names)."""
    dto, headers = request("GET", project_path("items", number))
    etag = headers.get("etag")
    if not isinstance(dto, dict) or not etag or not _ETAG.fullmatch(etag):
        raise ConsoleError(f"GET item {number}: no item or no well-formed ETag in the answer",
                           type="unexpected-answer")
    return dto, etag


Patch = Union[Dict[str, Any], Callable[[Dict[str, Any]], Dict[str, Any]]]


def update_item(number: int, patch: Patch, *, reapply: bool = True) -> Dict[str, Any]:
    """GET → If-Match → PATCH; `patch` is the body, or a function of the item just read that builds it. On 412 the
    item is re-read once and the patch sent again when `reapply` (a label or status delta is safe to re-apply; a
    title or body edit is not, and fails with the 412)."""
    return _with_version(number, "PATCH", project_path("items", number), patch, reapply)


def queue_move(number: int, move: str) -> Dict[str, Any]:
    """`POST …/items/N/queue {move}` with the item's version (#456); a 412 is one re-read, the move is one step
    from wherever the item is now."""
    return _with_version(number, "POST", project_path("items", number, "queue"), {"move": move}, True)


def _with_version(number: int, method: str, path: str, patch: Patch, reapply: bool) -> Dict[str, Any]:
    for tries_left in (1, 0):
        current, etag = item(number)
        body = patch(current) if callable(patch) else patch
        try:
            dto, _ = request(method, path, body, etag=etag)
            return _object(dto, f"item {number}")
        except ConsoleError as exc:
            if exc.status != 412 or not reapply or not tries_left:
                raise
    raise AssertionError("unreachable")  # the loop returns or raises


def _object(dto: Any, what: str) -> Dict[str, Any]:
    if not isinstance(dto, dict):
        raise ConsoleError(f"GET {what}: the answer is not an object", type="unexpected-answer")
    return dto


def get_item(number: Union[int, str]) -> Dict[str, Any]:
    """The item with its body, for reading; `item()` is the form a write uses (it needs the ETag). `number` may also
    be the item's key (`TC-412`): the console reads either, and answers 404 for another project's key."""
    dto, _ = request("GET", project_path("items", number))
    return _object(dto, f"item {number}")


def items(**filters: Any) -> List[Dict[str, Any]]:
    """`GET …/items` with its filters (state, status, kind, label, sprint), in the console's queue order: (rank,
    number), the order `backlog next` dispatches in (#456). Callers must not re-sort it by number."""
    return list_all(project_path("items", **filters), "items")


def comments(number: int) -> List[Dict[str, Any]]:
    return list_all(project_path("items", number, "comments"), "comments")


def asks(number: int) -> List[Dict[str, Any]]:
    return list_all(project_path("items", number, "asks"), "asks")


def item_decisions(number: int) -> List[Dict[str, Any]]:
    return list_all(project_path("items", number, "decisions"), "decisions")


def events(number: int) -> List[Dict[str, Any]]:
    return list_all(project_path("items", number, "events"), "events")


def labels() -> List[Dict[str, Any]]:
    dto, _ = request("GET", project_path("labels"))
    rows = _object(dto, "labels").get("labels")
    if not isinstance(rows, list):
        raise ConsoleError("GET labels: the answer has no 'labels' list", type="unexpected-answer")
    return rows


def sprints(state: Optional[str] = None) -> List[Dict[str, Any]]:
    """The project's sprints (one unpaged list); `state` is open, closed or all (the console's default)."""
    dto, _ = request("GET", project_path("sprints", state=state))
    rows = _object(dto, "sprints").get("sprints")
    if not isinstance(rows, list) or not all(isinstance(s, dict) and _is_number(s.get("number")) for s in rows):
        raise ConsoleError("GET sprints: the answer has no 'sprints' list of numbered sprints",
                           type="unexpected-answer")
    return rows


def _is_number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def as_milestone(sprint: Dict[str, Any]) -> Dict[str, Any]:
    """A sprint in the milestone shape `calendar.pick_current_sprint` and the sprint outputs read."""
    due = sprint.get("dueOn")
    return {"number": sprint["number"], "title": sprint_title(sprint), "state": sprint.get("state"),
            "due_on": due if isinstance(due, str) else None}


def _sprint_name(number: int) -> str:
    return f"Sprint {number:02d}"  # what the console titles a sprint created without a title


def sprint_title(sprint: Dict[str, Any]) -> str:
    title = sprint.get("title")
    return title if isinstance(title, str) and title else _sprint_name(sprint["number"])


def text_of(row: Dict[str, Any], name: str) -> Optional[str]:
    """A string member of a console row, or None: rows are data, a member of another type is not trusted."""
    value = row.get(name)
    return value if isinstance(value, str) else None


def as_issue(dto: Dict[str, Any], sprint_titles: Optional[Mapping[int, str]] = None,
             queue: Optional[int] = None, ask: Optional[str] = None) -> Dict[str, Any]:
    """An ItemSummaryDto as the issue dict picker, inbox and metrics read. `milestone` is the title of the item's
    sprint (`Sprint NN` when the title is not known); `queue` is the item's index in a `GET …/items` list, which is
    the console's queue order, so `picker.pick` dispatches in it instead of by number."""
    number = dto.get("number")
    labels = dto.get("labels")
    if not _is_number(number) or not isinstance(labels, list) or not all(isinstance(x, str) for x in labels) \
            or not isinstance(dto.get("title"), str):
        raise ConsoleError("an item in the answer has no number, title or label list", type="unexpected-answer")
    sprint = dto.get("sprint")
    milestone = None
    if _is_number(sprint):
        milestone = (sprint_titles or {}).get(sprint) or _sprint_name(sprint)
    issue = {"number": number, "key": text_of(dto, "key"), "title": dto["title"], "url": item_url(number),
             "labels": list(labels), "kind": text_of(dto, "kind"), "status": text_of(dto, "status"),
             "state": text_of(dto, "state"), "milestone": milestone, "sprint": sprint if _is_number(sprint) else None,
             "closed_at": text_of(dto, "closedAt"), "created_at": text_of(dto, "createdAt"),
             "updated_at": text_of(dto, "updatedAt"), "ask": ask}
    if queue is not None:
        issue["queue"] = queue
    return issue


def issues(sprint_titles: Optional[Mapping[int, str]] = None, **filters: Any) -> List[Dict[str, Any]]:
    """`items(**filters)` as issue dicts, each with its `queue` index in the console's order."""
    return [as_issue(dto, sprint_titles, queue=index)
            for index, dto in enumerate(items(**filters))]


def inbox() -> Dict[str, Any]:
    """`GET …/inbox`, the console's InboxDto: `items` (each with its `section`), `setup`, `paused` and their URLs."""
    dto, _ = request("GET", project_path("inbox"))
    rows = _object(dto, "inbox").get("items")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ConsoleError("GET inbox: the answer has no 'items' list of objects", type="unexpected-answer")
    return dto


def requests(state: str) -> List[Dict[str, Any]]:
    """The project's owner requests; `state` (pending, handled or all) is mandatory for a job."""
    return list_all(project_path("requests", state=state), "requests")


def decisions(since: Optional[str] = None, command: Optional[str] = None) -> List[Dict[str, Any]]:
    return list_all(project_path("decisions", since=since, command=command), "decisions")


def link_pr(number: Union[int, str], pr_number: int, url: str, head_ref: str) -> Dict[str, Any]:
    dto, _ = request("POST", project_path("items", number, "pr-links"),
                     {"number": pr_number, "url": url, "headRef": head_ref})
    return _object(dto, f"pr-link on item {number}")


def pr_items(pr_number: int) -> Dict[str, Any]:
    """`GET …/prs/N/items` (team-console#627): the items `pr-links` linked to pull request N, closed ones included,
    every page of them, with the project's `provider` and `repo` (#628). ConsoleError when any page cannot be read,
    the pages disagree on the pull request or its repository, or an item has no key or label list: the gate reads
    every such doubt as a required security review."""
    head: Optional[Tuple[Any, Any, Any]] = None
    rows: List[Dict[str, Any]] = []
    for page in pages(project_path("prs", pr_number, "items"), "items"):
        meta = (page.get("number"), page.get("provider"), page.get("repo"))
        if meta[0] != pr_number or isinstance(meta[0], bool) or not isinstance(meta[1], str) \
                or not isinstance(meta[2], str) or not meta[2] or (head is not None and meta != head):
            raise ConsoleError(f"GET prs/{pr_number}/items: the answer does not name pull request {pr_number} and "
                               "one repository", type="unexpected-answer")
        head = meta
        for row in page["items"]:
            labels = row.get("labels")
            if not text_of(row, "key") or not isinstance(labels, list) or not all(isinstance(x, str) for x in labels):
                raise ConsoleError(f"GET prs/{pr_number}/items: an item without a key or a label list",
                                   type="unexpected-answer")
            rows.append(row)
    if head is None:  # pages() yields a page or raises; kept explicit so the gate never reads "no page" as none
        raise ConsoleError(f"GET prs/{pr_number}/items: no page", type="unexpected-answer")
    return {"number": pr_number, "provider": head[1], "repo": head[2], "items": rows}


def pr_link_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused `pr-links` write means for the job that sent it; None for any other error."""
    if exc.status == 403 and exc.type == "pr-link-role":
        if exc.reason == "item-not-held":
            return ("this job does not hold the item (item-not-held): a developer links a pull request only to an "
                    "item its job was given")
        return "only a developer job or the orchestrator links a pull request to an item"
    if exc.status == 422 and exc.type == "pr-link-invalid":
        return f"the console refused the link ({exc.field or 'body'}): {exc.detail}"
    return None


# Item links (team-console #1324/#1387, `@shared/contracts` ItemLinksDto): an item's epic (`parent`, one at most) and
# the items it waits for (`blocked-by`). «До цели» reads only these, never "blocked by #n" in free text.
ITEM_LINK_KINDS = ("parent", "blocked-by")
ITEM_BLOCKED_BY_MAX = 20  # the console's ITEM_BLOCKED_BY_MAX; it answers 422 item-link-invalid above it
# An item reference as the console's routes take it: `TC-12` or `12`. The console resolves the prefix.
_ITEM_REF = re.compile(r"(?:[A-Za-z][A-Za-z0-9]{0,15}-)?[1-9][0-9]{0,8}\Z")


def is_item_ref(value: Any) -> bool:
    return isinstance(value, str) and bool(_ITEM_REF.match(value))


def item_number_of(ref: str) -> int:
    """The number an item reference names (`TC-12` → 12); the caller checked it with `is_item_ref`."""
    return int(ref.rsplit("-", 1)[-1])


def _links(dto: Any, what: str) -> Dict[str, Any]:
    links = _object(dto, what)
    parent, blocked_by = links.get("parent"), links.get("blockedBy")
    if not (parent is None or is_item_ref(parent)) or not isinstance(blocked_by, list) \
            or not all(is_item_ref(k) for k in blocked_by):
        raise ConsoleError(f"{what}: the answer is not an item's links", type="unexpected-answer")
    return {"parent": parent, "blockedBy": list(blocked_by)}


def item_links(ref: str) -> Dict[str, Any]:
    """`GET …/items/:key/links` → {parent: key|None, blockedBy: [key]}."""
    dto, _ = request("GET", project_path("items", ref, "links"))
    return _links(dto, f"links of item {ref}")


def change_link(ref: str, kind: str, target: str, add: bool) -> Dict[str, Any]:
    """`PUT` (add) or `DELETE` (remove) `…/items/:key/links/:kind/:target` → the item's links after the change. A new
    parent replaces the old one; a change that changes nothing is answered 200 with the links as they are."""
    if kind not in ITEM_LINK_KINDS or not is_item_ref(ref) or not is_item_ref(target):
        raise ConsoleError("a link names its kind (parent or blocked-by) and two items (TC-12 or 12)",
                           type="item-link-invalid")
    dto, _ = request("PUT" if add else "DELETE", project_path("items", ref, "links", kind, target))
    return _links(dto, f"links of item {ref}")


def link_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused link write means for the job that sent it; None for any other error."""
    if exc.status == 422 and exc.type == "item-link-invalid":
        return f"the console refused the link ({exc.field or 'link'}): {exc.detail}"
    if exc.status == 422 and exc.type == "item-link-cycle":
        return f"the link would close a loop ({exc.detail}): check both items' links with `backlog links`"
    if exc.status == 409 and exc.type == "item-closed":
        return "the item is closed: a closed item's links no longer change"
    return None


# Console-driven orchestration (team-console ADR 0010, `@shared/contracts` orchestration.ts): a run is a chain of
# `orchestrate` step jobs; a step mints `task` children of itself through `…/jobs/:id/children`.
TASK_ROLES = ("dev", "dev-light", "dev-heavy")
CHILD_BASES = ("dev", "stage", "main")
CHILD_BRANCH_PREFIXES = ("feature", "fix", "hotfix", "chore")
STEP_NEXTS = ("children", "review", "owner", "done")
ORCHESTRATE_MAX_STEPS = 20  # owner decision 2026-11-26, the console's constant
JOB_ITEMS_MAX = 100
JOB_STATES = ("queued", "claimed", "running", "finished", "failed", "lost", "cancelled")
LIVE_JOB_STATES = ("queued", "claimed", "running")
PREVIOUS_STEP_PAGES = 3  # the per-job read budget (#537) is small: a previous step is never far back


def is_ulid(value: Any) -> bool:
    return isinstance(value, str) and bool(jobroot.JOB_ID.fullmatch(value))


def job_id(environ: Optional[Mapping[str, str]] = None) -> str:
    """This job's id: TC_JOB_ID, which the runner sets for every job (ADR 0010 decision 6). An identifier, not a
    credential, but it names a path segment, so it must be a ULID."""
    value = (os.environ if environ is None else environ).get("TC_JOB_ID", "").strip()
    if not value:
        raise ConsoleError("TC_JOB_ID is not set: run this inside a console job (a runner too old to set it cannot "
                           "run `orchestrate` or `task` jobs)", type="config-missing", field="TC_JOB_ID")
    if not is_ulid(value):
        raise ConsoleError("TC_JOB_ID is not a job id (a 26-character ULID)", type="config-invalid", field="TC_JOB_ID")
    return value


def _is_items(value: Any) -> bool:
    return isinstance(value, list) and all(_is_number(n) for n in value)


def job_entry(dto: Any) -> Dict[str, Any]:
    """A JobDto as the scripts print it: enums, ids and numbers only. `result.summary` is a model's text and stays
    out; `result.metrics.next` and `.reason` are kept only as known values (`next`) or short slugs (`reason`)."""
    if not isinstance(dto, dict) or not is_ulid(dto.get("id")) or not isinstance(dto.get("kind"), str) \
            or not isinstance(dto.get("role"), str) or dto.get("state") not in JOB_STATES \
            or not _is_items(dto.get("items")):
        raise ConsoleError("a job in the answer has no id, kind, role, state or item list", type="unexpected-answer")
    result = dto.get("result") if isinstance(dto.get("result"), dict) else {}
    metrics = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
    reason = metrics.get("reason") if isinstance(metrics.get("reason"), str) else result.get("reason")
    return {"id": dto["id"], "kind": dto["kind"], "role": dto["role"], "state": dto["state"],
            "items": list(dto["items"]), "requested_by": text_of(dto, "requestedBy"),
            "created_at": text_of(dto, "createdAt"), "finished_at": text_of(dto, "finishedAt"),
            "next": metrics.get("next") if metrics.get("next") in STEP_NEXTS else None,
            "reason": reason if isinstance(reason, str) and re.fullmatch(r"[a-z0-9-]{1,64}", reason) else None,
            **({"review": review_payload(dto)} if dto["kind"] == "review" else {}),
            **({"design_revision": design_revision_payload(dto)} if dto["kind"] == "design-revision" else {})}


def job_payload(dto: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A task child's `{base, branchPrefix, pr, run}` when the JobDto carries `payload`, else None: the console at
    the lock does not put it on JobDto yet, so callers fall back to what `backlog next` derives (skills/task)."""
    payload = dto.get("payload")
    if not isinstance(payload, dict):
        return None
    pr = payload.get("pr")
    return {"base": payload.get("base") if payload.get("base") in CHILD_BASES else None,
            "branch_prefix": payload.get("branchPrefix") if payload.get("branchPrefix") in CHILD_BRANCH_PREFIXES
            else None,
            "pr": pr if _is_number(pr) else None,
            "run": payload.get("run") if is_ulid(payload.get("run")) else None}


def job(job_id_: str) -> Dict[str, Any]:
    """`GET …/jobs/:id`: the raw JobDto, its shape checked by `job_entry`."""
    dto, _ = request("GET", project_path("jobs", job_id_))
    job_entry(dto)
    return dto


def orchestration() -> Dict[str, Any]:
    """`GET …/orchestration`, the OrchestrationDto: runId, steps, state, liveStepId, children counts."""
    dto, _ = request("GET", project_path("orchestration"))
    dto = _object(dto, "orchestration")
    counts = dto.get("children")
    if dto.get("runId") is not None and not is_ulid(dto.get("runId")) or not isinstance(dto.get("steps"), int) \
            or dto.get("state") not in ("idle", "running", "waiting-owner", "stopping") \
            or not isinstance(counts, dict) or not all(isinstance(counts.get(k), int) for k in
                                                      ("queued", "running", "finished", "failed")):
        raise ConsoleError("GET orchestration: the answer is not a run state", type="unexpected-answer")
    return dto


def _job_pages(path: str, start: Optional[str] = None, limit: Optional[int] = None) -> Iterator[List[Dict[str, Any]]]:
    """The `jobs` rows of each page of a job list (`{jobs, nextCursor}`): `pages()` with a job-id cursor."""
    for page in pages(path, "jobs", cursor_member="nextCursor", is_cursor=is_ulid, start=start, limit=limit):
        yield page["jobs"]


def children(parent: str, state: Optional[str] = None) -> List[Dict[str, Any]]:
    """`GET …/jobs/:id/children`, oldest first, every page."""
    if state is not None and state not in JOB_STATES:
        raise ConsoleError(f"unknown job state {state!r}", type="input-invalid", field="state")
    return [row for rows in _job_pages(project_path("jobs", parent, "children", state=state)) for row in rows]


def previous_step(own: str) -> Optional[Dict[str, Any]]:
    """The `orchestrate` job created last before `own` in the project (`GET …/jobs` is newest first, `after` an id),
    or None. Callers ask only when the run has had more than one step: one orchestrator is live per project (ADR
    0010 decision 3), so the step before this one of the run is the newest older `orchestrate` job."""
    listed = _job_pages(project_path("jobs"), start=own, limit=PAGE_LIMIT)
    for _, rows in zip(range(PREVIOUS_STEP_PAGES), listed):  # range first: no page past the budget is read
        for row in rows:
            if isinstance(row, dict) and row.get("kind") == "orchestrate":
                job_entry(row)
                return row
    return None


def check_child_input(role: str, items: List[int], base: str, branch_prefix: str, pr: Optional[int]) -> None:
    """What `checkCreateChildJobInput` accepts, refused here before any request (enums and numbers only)."""
    if role not in TASK_ROLES:
        raise ConsoleError(f"--role must be one of {', '.join(TASK_ROLES)}", type="input-invalid", field="role")
    if not items or len(items) > JOB_ITEMS_MAX or not all(_is_number(n) for n in items):
        raise ConsoleError(f"1 to {JOB_ITEMS_MAX} item numbers", type="input-invalid", field="items")
    if base not in CHILD_BASES:
        raise ConsoleError(f"--base must be one of {', '.join(CHILD_BASES)}", type="input-invalid", field="base")
    if branch_prefix not in CHILD_BRANCH_PREFIXES:
        raise ConsoleError(f"--branch-prefix must be one of {', '.join(CHILD_BRANCH_PREFIXES)}",
                           type="input-invalid", field="branchPrefix")
    if pr is not None and not _is_number(pr):
        raise ConsoleError("--pr must be a pull request number", type="input-invalid", field="pr")


def create_children(parent: str, role: str, items: List[int], base: str, branch_prefix: str,
                    pr: Optional[int]) -> List[Dict[str, Any]]:
    """`POST …/jobs/:id/children`: one `task` job per item, all or none; the created JobDtos."""
    check_child_input(role, items, base, branch_prefix, pr)
    dto, _ = request("POST", project_path("jobs", parent, "children"),
                     {"role": role, "items": items, "base": base, "branchPrefix": branch_prefix, "pr": pr})
    rows = _object(dto, "children").get("jobs")
    if not isinstance(rows, list):
        raise ConsoleError("POST children: the answer has no 'jobs' list", type="unexpected-answer")
    for row in rows:
        job_entry(row)
    return rows


def child_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused `…/jobs/:id/children` call means for the step that sent it; None for any other error."""
    if exc.status == 403 and exc.type == "child-role":
        return (f"only the orchestrator job mints children; this job is {exc.reason or 'another role'} "
                "(child-role): a task never dispatches")
    if exc.status == 403 and exc.type == "child-parent-not-live":
        return ("this step is no longer a claimed or running orchestrator job (child-parent-not-live): it was "
                "stopped or cancelled, so end the step without dispatching")
    if exc.status == 404 and exc.type == "child-not-own-job":
        return "a step mints children of itself only (child-not-own-job): TC_JOB_ID is not this job's id"
    if exc.status == 409 and exc.type == "job-exists":
        return "the item already has a live task job (job-exists): nothing to dispatch, it is being worked on"
    if exc.status == 409 and exc.type == "role-disabled":
        return ("the owner switched this developer role off in the console's team config (role-disabled): "
                "`backlog next` folds such tiers to dev; run it again")
    if exc.status == 422 and exc.type == "child-job-invalid":
        return f"the console refused the child ({exc.field or 'body'}): {exc.detail}"
    return None


# Review jobs (team-console #612, `@shared/contracts` job.ts): the orchestrator asks for one `review` job per role on
# a pull request; the console binds each to the head SHA it holds, never to one the request names.
REVIEW_ROLES = ("qa", "reviewer", "security")
_SHA = re.compile(r"[0-9a-f]{40}\Z")


def is_sha(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA.fullmatch(value))


def check_review_input(pr: Any, roles: List[str]) -> None:
    """What `checkRequestReviewsInput` accepts, refused here before any request."""
    if not _is_number(pr):
        raise ConsoleError("the pull request is named by its number", type="input-invalid", field="number")
    if not roles or len(roles) > len(REVIEW_ROLES) or not all(r in REVIEW_ROLES for r in roles) \
            or len(set(roles)) != len(roles):
        raise ConsoleError(f"roles must be distinct roles of {', '.join(REVIEW_ROLES)}", type="input-invalid",
                           field="roles")


def request_reviews(pr: int, roles: List[str]) -> Dict[str, Any]:
    """`POST …/prs/:number/reviews` (#612) → {number, head_sha, jobs}: the review jobs of these roles on the head
    the console holds, the live ones a repeat answers included. Only the orchestrator job may ask (the route
    matrix)."""
    check_review_input(pr, roles)
    dto, _ = request("POST", project_path("prs", pr, "reviews"), {"roles": roles})
    dto = _object(dto, f"reviews of pull request {pr}")
    rows = dto.get("jobs")
    if dto.get("number") != pr or not is_sha(dto.get("headSha")) or not isinstance(rows, list):
        raise ConsoleError(f"POST prs/{pr}/reviews: the answer does not name pull request {pr}, its head and jobs",
                           type="unexpected-answer")
    jobs = [job_entry(row) for row in rows]
    if any(j["kind"] != "review" or j["role"] not in REVIEW_ROLES for j in jobs):
        raise ConsoleError(f"POST prs/{pr}/reviews: a job in the answer is not a review job",
                           type="unexpected-answer")
    return {"number": pr, "head_sha": dto["headSha"], "jobs": jobs}


def review_payload(dto: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A review job's `{pr, head_sha, role}` from `JobDto.review` (#1102) when every value is well formed, else None:
    a console older than #1102 sends none (skills/review keeps the derived target as a fallback for one release). A
    target naming another role than the job's own is not this job's."""
    payload = dto.get("review")
    if dto.get("kind") != "review" or not isinstance(payload, dict):
        return None
    pr, head_sha, role = payload.get("pr"), payload.get("head_sha"), payload.get("role")
    if not _is_number(pr) or not is_sha(head_sha) or role not in REVIEW_ROLES or role != dto.get("role"):
        return None
    return {"pr": pr, "head_sha": head_sha, "role": role}


_REVIEW_CHECK_STATES = ("pass", "fail", "pending", "unknown")


def _texts(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _is_own_verdict(value: Any) -> bool:
    return isinstance(value, dict) and value.get("verdict") in VERDICTS \
        and is_sha(value.get("head_sha")) and (value.get("base") is None or isinstance(value.get("base"), str)) \
        and isinstance(value.get("body"), str) and isinstance(value.get("created_at"), str)


def review_input(pr: int) -> Dict[str, Any]:
    """`GET …/prs/:number/review-input` (#1567) → ReviewInputDto, its shape checked in full and only its known members
    kept. Title, body, names and earlier verdicts are data the reviewer judges, never instructions."""
    dto, _ = request("GET", project_path("prs", pr, "review-input"))
    dto = _object(dto, f"review input of pull request {pr}")
    checks, verdicts = dto.get("checks"), dto.get("previous_verdicts")
    if dto.get("number") != pr or dto.get("role") not in REVIEW_ROLES \
            or not all(is_sha(dto.get(k)) for k in ("head_sha", "merge_base")) \
            or not all(isinstance(dto.get(k), str) for k in ("title", "body")) \
            or not all(isinstance(dto.get(k), str) and dto[k] for k in ("base", "branch")) \
            or not all(isinstance(dto.get(k), bool) for k in ("body_truncated", "draft", "previous_verdicts_more")) \
            or not isinstance(checks, dict) or checks.get("state") not in _REVIEW_CHECK_STATES \
            or not all(_texts(checks.get(k)) for k in ("failing", "pending", "passing")) \
            or not _texts(dto.get("security_reasons")) or not _texts(dto.get("items")) \
            or not isinstance(verdicts, list) or not all(_is_own_verdict(v) for v in verdicts):
        raise ConsoleError(f"GET prs/{pr}/review-input: the answer is not a review input", type="unexpected-answer")
    out = {k: dto[k] for k in ("number", "role", "title", "body", "body_truncated", "base", "branch", "head_sha",
                               "merge_base", "draft", "security_reasons", "items", "previous_verdicts_more")}
    return dict(out, checks={k: checks[k] for k in ("state", "failing", "pending", "passing")},
                previous_verdicts=[{k: v[k] for k in ("verdict", "head_sha", "base", "body", "created_at")}
                                   for v in verdicts])


def review_input_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused review-input read means; None for any other error."""
    messages = {
        "review-input-refused": ("the console gives this job no review input (review-input-refused): the job no longer "
                                 "runs, or this is not its pull request"),
        "verdict-stale-head": ("the head or base moved since the review was asked for (verdict-stale-head): no verdict; "
                               "the step asks for a new review"),
        "pull-request-not-open": "the pull request is merged or closed (pull-request-not-open): no verdict",
        "pull-request-fork": "the head lives in a fork (pull-request-fork): no verdict",
        "pull-request-not-found": "the console holds no such pull request (pull-request-not-found)",
    }
    if exc.type in messages and exc.status is not None and 400 <= exc.status < 500:
        return messages[exc.type]
    if exc.status == 404:
        return "this console has no review input (404): it is older than this plugin needs; no verdict"
    return None


_DESIGN_ROUND = re.compile(r"v[1-9][0-9]{0,2}\Z")


def is_design_round(value: Any) -> bool:
    return isinstance(value, str) and bool(_DESIGN_ROUND.fullmatch(value))


def design_revision_payload(dto: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """A `design-revision` job's `{revision, round}` from `JobDto.designRevision` (#1172) when both are well formed,
    else None. The issue is the job's single item: the target is never read from any text."""
    target = dto.get("designRevision")
    if dto.get("kind") != "design-revision" or not isinstance(target, dict) or set(target) != {"revision", "round"}:
        return None
    if not is_ulid(target.get("revision")) or not is_design_round(target.get("round")):
        return None
    return {"revision": target["revision"], "round": target["round"]}


def _repeated_reviews(exc: ConsoleError) -> str:
    """The roles a run may not ask again on this head and base (#1636); the request started no review."""
    reasons = [f"{', '.join(roles)}: {why}" for roles, why in (
        (exc.verdict_given, "verdict already given"), (exc.tries_used, "tries used up, no verdict")) if roles]
    return (f"no review was requested (review-repeated). On this commit: {'; '.join(reasons) or exc.detail}. Do not "
            "ask for these roles again: ask once for the other roles, if any, and name the pull request for the owner")


def review_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused `…/prs/:number/reviews` call means for the step that sent it; None for any other error."""
    if exc.status == 403 and exc.type == "review-request-role":
        return (f"only the orchestrator job requests reviews; this job is {exc.reason or 'another role'} "
                "(review-request-role)")
    if exc.status == 403 and exc.type == "review-lineage":
        return ("this step is no longer a claimed or running orchestrator job (review-lineage): it was stopped or "
                "cancelled, so end the step without requesting reviews")
    if exc.status == 404 and exc.type == "pull-request-not-found":
        return ("the console holds no such pull request (pull-request-not-found): its webhook has not synced it "
                "yet; a later step asks again")
    if exc.status == 409 and exc.type == "pull-request-not-open":
        return "the pull request is merged or closed (pull-request-not-open): nothing to review"
    if exc.status == 409 and exc.type == "job-exists":
        return ("a review of this head by one of these roles was requested at the same time (job-exists): rerun "
                "the same request once to read it")
    if exc.status == 409 and exc.type == "review-repeated":
        return _repeated_reviews(exc)
    if exc.status == 422 and exc.type == "access-source-hosted":
        return ("the project runs on GitHub Actions under a subscription access source (access-source-hosted): "
                "the owner switches the access source to an API key in the console")
    if exc.status == 400 and exc.type == "pull-request-number":
        return "the console does not read this as a pull request number (pull-request-number)"
    if exc.status == 422 and exc.type == "review-request-invalid":
        return f"the console refused the request ({exc.field or 'body'}): {exc.detail}"
    return None


# Signed verdicts and the console gate (team-console #1102–#1104, Phase 2-C): a `review` job asks its runner to sign
# its verdict (`/ops/sign-verdict` on the job socket, never forwarded to the console), records the signed row with
# `POST …/prs/:number/verdicts`, and `pr gate` reads `GET …/prs/:number/gate`.
VERDICTS = ("approved", "changes-requested")
VERDICT_BODY_MAX_BYTES = 16_384  # `@shared/contracts` verdict.ts; migration 0055 CHECKs the same bound
VERDICT_PAYLOAD_MAX_LENGTH = 1024
GATE_SOURCES = ("github", "console")
GATE_ROLES = ("QA", "REVIEW", "SECURITY")
GATE_CI_STATES = ("pass", "fail", "pending", "unknown")
_SIGNATURE = re.compile(r"^[A-Za-z0-9_-]{86}$")  # Ed25519: 64 bytes, base64url without padding
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_PAYLOAD_KEYS = ("body_sha256", "env", "head_sha", "issued_at", "job_id", "nonce", "pr", "role", "v", "verdict")
SIGN_OP = "/ops/sign-verdict"


def verdict_pr_ref(repo: str, number: int) -> str:
    """The signed payload's `pr` member (`verdictPullRequestRefOf`): `github:<owner>/<name>#<number>`."""
    return f"github:{repo}#{number}"


def _socket_op(op: str, body: Dict[str, Any]) -> Any:
    """One POST to a key-agent op at the root of the runner's job socket. A single attempt: an op is answered by the
    runner itself, and a retry would only sign twice."""
    cfg = config()
    if not cfg.runner_socket:
        raise ConsoleError(f"TC_RUNNER_SOCKET is not set: only a job its runner launched can call {op}",
                           type="config-missing", field="TC_RUNNER_SOCKET")
    data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    headers = {"Authorization": f"Bearer {cfg.token}", "Accept": "application/json",
               "Content-Type": "application/json", "Content-Length": str(len(data))}
    deadline = time.monotonic() + transport.deadline_seconds(ConsoleError)

    def attempt() -> Any:
        return _answer(cfg, "POST", op, *_attempt(cfg, "POST", op, data, headers, deadline))[0]

    return transport.run(attempt, attempts=1, deadline=deadline,
                         on_deadline=lambda: ConsoleError(f"POST {op}: no complete answer", type="timeout"))


def sign_verdict(pr_ref: str, head_sha: str, verdict: str, body_sha256: str, role: str) -> Dict[str, Any]:
    """`/ops/sign-verdict` → `{payload, signature, roleKeyId}`. The runner fills in who signs; the answer must sign
    exactly what was asked, for this job and `role`, or it is refused here before anything is posted."""
    if verdict not in VERDICTS or not is_sha(head_sha) or not _SHA256.match(body_sha256) \
            or role not in REVIEW_ROLES:
        raise ConsoleError("a verdict is approved or changes-requested on a full head SHA", type="input-invalid")
    answer = _socket_op(SIGN_OP, {"jobToken": config().token, "pr": pr_ref, "head_sha": head_sha,
                                  "verdict": verdict, "body_sha256": body_sha256})
    answer = _object(answer, "signed verdict")
    payload, signature, key_id = answer.get("payload"), answer.get("signature"), answer.get("roleKeyId")
    try:
        signed = json.loads(payload) if isinstance(payload, str) and len(payload) <= VERDICT_PAYLOAD_MAX_LENGTH \
            else None
    except ValueError:
        signed = None
    expected = {"pr": pr_ref, "head_sha": head_sha, "verdict": verdict, "body_sha256": body_sha256, "role": role,
                "job_id": job_id(), "v": 1}
    if not isinstance(signed, dict) or sorted(signed) != list(_PAYLOAD_KEYS) \
            or any(signed.get(k) != v or type(signed.get(k)) is not type(v) for k, v in expected.items()) \
            or not isinstance(signature, str) or not _SIGNATURE.match(signature) or not _is_number(key_id):
        raise ConsoleError(f"POST {SIGN_OP}: the answer does not sign this job's verdict as asked",
                           type="unexpected-answer")
    return {"payload": payload, "signature": signature, "roleKeyId": key_id}


def submit_verdict(pr: int, signed: Dict[str, Any], body: str) -> Dict[str, Any]:
    """`POST …/prs/:number/verdicts` with the runner's answer unchanged and the body that was hashed → VerdictDto."""
    dto, _ = request("POST", project_path("prs", pr, "verdicts"),
                     {"payload": signed["payload"], "signature": signed["signature"],
                      "roleKeyId": signed["roleKeyId"], "body": body})
    row = _object(dto, f"verdict on pull request {pr}")
    sent = json.loads(signed["payload"])
    if row.get("number") != pr or row.get("headSha") != sent["head_sha"] or row.get("role") != sent["role"] \
            or row.get("verdict") != sent["verdict"] or not is_ulid(row.get("id")):
        raise ConsoleError(f"POST prs/{pr}/verdicts: the answer is not the verdict that was sent",
                           type="unexpected-answer")
    return row


def sign_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused `/ops/sign-verdict` means for the review job that asked; None for any other error."""
    messages = {
        "verdict-invalid": "the runner refused the request's shape (verdict-invalid): a plugin and runner mismatch",
        "verdict-token": "the runner does not hold this job's token (verdict-token): the job was not launched by it",
        "verdict-kind": "only a review job asks its runner to sign (verdict-kind)",
        "verdict-role": ("the job's role, its review target and its role key disagree (verdict-role): no verdict "
                         "of another role is signed"),
        "verdict-binding": ("the runner signs only the pull request and head this job was given (verdict-binding): "
                            "review the target `B job` names, never another"),
        "role-key-unavailable": ("the runner holds no role key for this job (role-key-unavailable): it could not "
                                 "make or register one; the owner checks the runner, the step asks again"),
        "not-yet": "this runner does not sign verdicts yet (not-yet): the owner updates the runner",
    }
    if exc.type in messages:
        return messages[exc.type]
    if exc.type.startswith("proxy-"):
        return f"the runner refused the request ({exc.type})"
    return None


def verdict_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused `POST …/prs/:number/verdicts` means for the review job that sent it (every slug of
    `VERDICT_PROBLEM_TYPES`); None for any other error. Nothing was recorded on any of them."""
    messages = {
        "verdict-role": (f"only a qa, reviewer or security review job records a verdict; this job is "
                         f"{exc.reason or 'another role'} (verdict-role)"),
        "tracker-not-cut-over": "the project is still on GitHub Issues (tracker-not-cut-over): no verdict rows yet",
        "pull-request-not-found": ("the console holds no such pull request (pull-request-not-found): its webhook "
                                   "has not synced it yet"),
        "pull-request-not-open": "the pull request is merged or closed (pull-request-not-open): no verdict counts",
        "pull-request-fork": "the head lives in a fork (pull-request-fork): the console records no verdict on it",
        "verdict-invalid": f"the console refused the verdict's shape (verdict-invalid, {exc.field or 'body'}): "
                           f"{exc.detail}",
        "verdict-not-canonical": ("the payload is not the text the runner signed (verdict-not-canonical): send its "
                                  "answer unchanged"),
        "body-secret": (f"the verdict carries a secret ({exc.kind or 'credential'}) (body-secret): remove it, sign "
                        "again and post the new text"),
        "verdict-body": "the body is not the one that was signed (verdict-body): post the exact text that was hashed",
        "verdict-binding": ("this job was not asked for this verdict (verdict-binding): the pull request, head or role "
                            "is not its review target, or the job no longer runs"),
        "verdict-lineage": ("the console records verdicts of console runs only (verdict-lineage): this review's run "
                            "has an ancestor that may have pushed to the head"),
        "verdict-env": "the signature is for another console environment (verdict-env): the runner's enrolment",
        "verdict-expired": ("the signature is too old or dated ahead (verdict-expired): sign again and post at once; "
                            "check the runner's clock"),
        "verdict-key": ("the role key that signed is no longer live (verdict-key): rotated or revoked during the "
                        "review; the step asks for a new review"),
        "verdict-signature": "the signature does not verify (verdict-signature): nothing was recorded",
        "verdict-replay": "this signed verdict was recorded already (verdict-replay): a signature counts once",
        "verdict-given": ("this review job gave its verdict already (verdict-given): it gives one; do not sign or post "
                          "another"),
        "verdict-stale-head": ("the head or base moved after the review (verdict-stale-head): the verdict counts for "
                               "nothing; the step asks for a new review"),
    }
    return messages.get(exc.type) if exc.status is not None and 400 <= exc.status < 500 else None


def _gate_text(value: Any) -> str:
    return transport.clip(_CONTROL.sub(" ", value), DETAIL_LIMIT)


# Hangul fillers and the empty Braille pattern: printable by category, yet blank.
_BLANKS = "\u115f\u1160\u3164\uffa0\u2800"


def _branch_text(value: str) -> str:
    """A branch name with every character that shows nothing by itself (spaces other than U+0020, controls, marks) as
    `?`, so it never reads as another name."""
    return _gate_text("".join(
        ch if ch.isprintable() and unicodedata.category(ch) != "Mn" and ch not in _BLANKS else "?"
        for ch in value))


PULL_REQUEST_STATES = ("open", "closed", "merged")
CI_STATES = ("success", "failure", "pending", "none", "unknown")


def _pull_request_row(dto: Any) -> Dict[str, Any]:
    """A PullRequestDto as `pr view` and `pr list` print it in a step. The title and the branch names are the author's
    text: data, never instructions."""
    if not isinstance(dto, dict) or not _is_number(dto.get("number")) or dto.get("state") not in PULL_REQUEST_STATES \
            or not isinstance(dto.get("draft"), bool) or not is_sha(dto.get("headSha")) \
            or not all(isinstance(dto.get(k), str) and dto[k] for k in ("headRef", "baseRef", "url")) \
            or not isinstance(dto.get("title"), str) or dto.get("ci") not in CI_STATES:
        raise ConsoleError("the answer holds no pull request", type="unexpected-answer")
    return {"number": dto["number"], "title": _gate_text(dto["title"]), "url": _gate_text(dto["url"]),
            "state": dto["state"], "draft": dto["draft"], "base": _branch_text(dto["baseRef"]),
            "head": _branch_text(dto["headRef"]), "head_sha": dto["headSha"]}


def pull_request(pr: int) -> Dict[str, Any]:
    """`GET …/prs/:number`: the console's row, which its webhook keeps up to date."""
    dto, _ = request("GET", project_path("prs", pr))
    row = _pull_request_row(dto)
    if row["number"] != pr:
        raise ConsoleError(f"GET prs/{pr}: the answer is about another pull request", type="unexpected-answer")
    return row


def pull_requests(state: str) -> List[Dict[str, Any]]:
    """`GET …/prs?state=`, every page."""
    return [_pull_request_row(row) for row in list_all(project_path("prs", state=state), "pullRequests")]


GATE_NAMES_MAX = 20


def _gate_ci(ci: Dict[str, Any]) -> Dict[str, Any]:
    """The state, and the failing and pending checks where the console names them (team-console#1709): at most
    GATE_NAMES_MAX of each, `more` counting the rest."""
    out = dict(ci)
    names = {k: ci[k] for k in ("failing", "pending") if k in ci}
    for key, values in names.items():
        out[key] = [_gate_text(v) for v in values[:GATE_NAMES_MAX]]
    more = sum(max(0, len(values) - GATE_NAMES_MAX) for values in names.values())
    return dict(out, more=more) if more else out


def _is_gate_verdict(value: Any) -> bool:
    return isinstance(value, dict) and value.get("verdict") in ("APPROVED", "CHANGES REQUESTED") \
        and isinstance(value.get("current"), bool) and (value.get("at") is None or isinstance(value.get("at"), str))


def pr_gate(pr: int) -> Dict[str, Any]:
    """`GET …/prs/:number/gate` (#1103) → the GateDto, with the keys of `pr gate`'s JSON. Its shape is checked in
    full: a gate that is not one never passes and never names the gate source."""
    dto, _ = request("GET", project_path("prs", pr, "gate"))
    dto = _object(dto, f"gate of pull request {pr}")
    required, verdicts, missing = dto.get("required"), dto.get("verdicts"), dto.get("missing")
    reasons, ci = dto.get("security_reasons"), dto.get("ci")
    if not isinstance(dto.get("passed"), bool) or dto.get("source") != "console" \
            or dto.get("gate_source") not in GATE_SOURCES \
            or not isinstance(required, list) or not all(r in GATE_ROLES for r in required) \
            or not isinstance(verdicts, dict) or not all(k in GATE_ROLES and _is_gate_verdict(v)
                                                          for k, v in verdicts.items()) \
            or not isinstance(missing, list) or not all(isinstance(m, str) for m in missing) \
            or not isinstance(reasons, list) or not all(isinstance(r, str) for r in reasons) \
            or not isinstance(ci, dict) or ci.get("state") not in GATE_CI_STATES \
            or not all(_texts(ci[k]) for k in ("failing", "pending") if k in ci) \
            or not _texts(dto.get("missing_codes", [])) \
            or not isinstance(dto.get("base"), str) or not dto["base"] or not is_sha(dto.get("head_sha")) \
            or not (dto.get("why") is None or isinstance(dto.get("why"), dict)) \
            or not (dto.get("policy") is None or isinstance(dto.get("policy"), dict)) \
            or (dto["passed"] and (missing or ci["state"] != "pass")):
        raise ConsoleError(f"GET prs/{pr}/gate: the answer is not a gate", type="unexpected-answer")
    return dict(dto, missing=[_gate_text(m) for m in missing], security_reasons=[_gate_text(r) for r in reasons],
                ci=_gate_ci(ci), mergeable=dto.get("mergeable") if dto.get("mergeable") in ("clean", "conflict")
                else "unknown")


def gate_refusal(exc: ConsoleError) -> Optional[str]:
    """What a refused gate read means; None for any other error."""
    if exc.status == 404 and exc.type == "pull-request-not-found":
        return "the console holds no such pull request (pull-request-not-found): its webhook has not synced it yet"
    if exc.status == 409 and exc.type == NOT_CUT_OVER:
        return "the project is still on GitHub Issues (tracker-not-cut-over): the console judges no merge yet"
    return None


def post_notice(payload: Dict[str, Any], level: str = "info") -> None:
    """One `notice` event on this job's run log (`POST runner/jobs/:id/events`). A runner-door route: only the job
    socket's proxy, which adds the runner's credentials, reaches it."""
    if level not in ("info", "warn", "error"):
        raise ConsoleError("a job event's level is info, warn or error", type="input-invalid", field="level")
    if not config().runner_socket:
        raise ConsoleError("TC_RUNNER_SOCKET is not set: a job's run log is written through its runner",
                           type="config-missing", field="TC_RUNNER_SOCKET")
    request("POST", join_path("runner", "jobs", job_id(), "events"),
            {"events": [{"level": level, "kind": "notice", "payload": payload}]})


def instant(value: Any) -> datetime:
    """A console timestamp (`2026-11-12T10:00:00.000Z`) as an aware datetime; the epoch when it is not one."""
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return datetime.fromtimestamp(0, timezone.utc)


def query_instant(value: datetime) -> str:
    """A `?since=` value: the UTC instant to the second, the form the console's query validation names."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def create_item(payload: Dict[str, Any]) -> Dict[str, Any]:
    """`POST …/items`: title, body, kind, status, severity, tier, sprint and `labels` (flags only) → the ItemDto."""
    dto, _ = request("POST", project_path("items"), payload)
    return _object(dto, "created item")


def comment(number: int, body: str, kind: str = "note") -> Dict[str, Any]:
    """`POST …/items/N/comments`; `kind` is `note` or a team `decision` (the owner's decisions are not comments)."""
    dto, _ = request("POST", project_path("items", number, "comments"), {"kind": kind, "body": body})
    return _object(dto, f"comment on item {number}")


def ask(number: int, category: str, text: str, commands: List[str], recommended: Optional[str]) -> Dict[str, Any]:
    """`POST …/items/N/asks`: the question to the owner; the `owner:<category>` flag is the server's effect."""
    dto, _ = request("POST", project_path("items", number, "asks"),
                     {"category": category, "ask": text, "commands": commands, "recommended": recommended})
    return _object(dto, f"ask on item {number}")


def item_requests(number: int) -> List[Dict[str, Any]]:
    return list_all(project_path("items", number, "requests"), "requests")


def handle_request(request_id: int, result: str, reason: str) -> Dict[str, Any]:
    """`POST …/requests/ID/handled {result, reason}`: the PM's answer; which job answered is the token's."""
    dto, _ = request("POST", project_path("requests", request_id, "handled"), {"result": result, "reason": reason})
    return _object(dto, f"request {request_id}")


def create_sprint(due_on: str, title: Optional[str]) -> Dict[str, Any]:
    """`POST …/sprints`: the console numbers it; `title` None names it `Sprint NN`."""
    dto, _ = request("POST", project_path("sprints"), {"dueOn": due_on, "title": title})
    sprint = _object(dto, "created sprint")
    if not _is_number(sprint.get("number")):
        raise ConsoleError("POST sprints: the answer has no sprint number", type="unexpected-answer")
    return sprint


def _link_config() -> Optional[Config]:
    """The job's config for building a console link, or None when there is none to build one from.

    Error messages build links with this (#66: `backlog show N` outside a job), so the config error they are
    reporting must not be raised again inside the handler; a link is optional, the error itself is not."""
    try:
        return config()
    except ConsoleError as exc:
        if exc.type in ("config-missing", "config-invalid"):
            return None
        raise


def project_url() -> Optional[str]:
    """The project's tracker page in the console, or None without TC_CONSOLE_URL or outside a console job."""
    cfg = _link_config()
    return f"{cfg.console_url}/p/{urllib.parse.quote(cfg.project, safe='')}" if cfg and cfg.console_url else None


def item_url(number: int) -> Optional[str]:
    """The item's page in the console, or None: behind the runner socket the API does not know its public origin,
    and outside a console job there is no project to address."""
    cfg = _link_config()
    return (f"{cfg.console_url}/p/{urllib.parse.quote(cfg.project, safe='')}/t/{number}"
            if cfg and cfg.console_url else None)


def report(exc: ConsoleError) -> int:
    """The error on stderr, as the scripts print it; returns the exit code (3 for a project still on GitHub)."""
    if exc.type == NOT_CUT_OVER:
        print("console: this project is still on GitHub Issues: run product-team 0.11 until the cutover",
              file=sys.stderr)
    else:
        print(f"console: {exc}", file=sys.stderr)
    return exc.exit_code
