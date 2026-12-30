"""Files the owner attached to an item, its comments or a chat message (team-console ADR 0016), for `scripts/files` and
`chat files`.

A file is untrusted: its name is printed as data and never becomes a path. It lands in `$TMPDIR/tc-files` as
`<id>.<extension of the type the console decided from the content>`, outside the clone, readable by this job alone."""
from __future__ import annotations

import os
import re
import secrets
import stat
import time
import unicodedata
from typing import Any, Dict, List, Optional

from . import console, joblimits
from .console import ConsoleError

FOLDER = "tc-files"
FILE_MAX_BYTES = 200 * 1000 * 1000  # `@shared/contracts` attachments.ts ATTACHMENT_FILE_MAX_BYTES
FREE_MARGIN = 64 * 1024 * 1024  # TMPDIR is memory in the container backend: leave the job room to work
# ATTACHMENT_MEDIA_TYPES of the console; a type not named here is a download no tool should guess about.
EXTENSIONS = {
    "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif",
    "video/mp4": "mp4", "video/webm": "webm", "video/quicktime": "mov",
    "audio/mpeg": "mp3", "audio/wav": "wav", "audio/ogg": "ogg", "audio/flac": "flac", "audio/mp4": "m4a",
    "application/pdf": "pdf", "text/plain": "txt",
}
# After one of these every further download is refused as well, so `get` stops there.
STOPS = ("attachments-off", "attachments-budget")
# What Read opens: the only types `chat files` fetches (a video is its frames).
READABLE = ("image/png", "image/jpeg", "image/webp", "image/gif", "application/pdf", "text/plain")
_PART = re.compile(r"\.[0-9A-HJKMNP-TV-Z]{26}\.[0-9a-f]{16}\.part\Z")  # the temporary name `fetch` writes under
FAILED = "the file could not be fetched: work without it and say so"
_UNSEEN = ("Cc", "Cf", "Zl", "Zp")  # controls, invisible and direction marks, line separators


def _name(row: Dict[str, Any]) -> Optional[str]:
    """The owner's name for the file, as one line without characters that do not show."""
    name = console.text_of(row, "name")
    return None if name is None else "".join(c for c in name if unicodedata.category(c) not in _UNSEEN)


def _file(row: Any) -> Dict[str, Any]:
    size = row.get("sizeBytes") if isinstance(row, dict) else None
    if not isinstance(row, dict) or not console.is_ulid(row.get("id")) or not isinstance(size, int) \
            or isinstance(size, bool) or not 0 <= size <= FILE_MAX_BYTES:
        raise ConsoleError("a file in the answer has no id or size", type="unexpected-answer")
    frame_ms = row.get("frameMs")
    return {"id": row["id"], "name": _name(row), "kind": console.text_of(row, "kind"),
            "type": console.text_of(row, "mediaType"), "size": size, "state": console.text_of(row, "state"),
            "at_ms": frame_ms if isinstance(frame_ms, int) and not isinstance(frame_ms, bool) else None}


def entry_of(row: Any) -> Dict[str, Any]:
    """A file of the console's answer as the scripts print it; a video with its frames."""
    entry = _file(row)
    del entry["at_ms"]
    if entry["kind"] == "video":
        frames = row.get("frames")
        entry["frames"] = [{k: f[k] for k in ("id", "at_ms", "type", "size", "state")}
                           for f in map(_file, frames if isinstance(frames, list) else [])]
    return entry


def of_item(ref: Any) -> List[Dict[str, Any]]:
    """The item's files in the order they were attached, deleted ones included; `comments` are the ids of the comments
    that carry the file, `on_item` whether the item itself does."""
    dto, _ = console.request("GET", console.project_path("items", ref, "attachments"))
    rows = dto.get("attachments") if isinstance(dto, dict) else None
    placements = dto.get("placements") if isinstance(dto, dict) else None
    if not isinstance(rows, list) or not isinstance(placements, list) \
            or not all(isinstance(p, dict) for p in placements):
        raise ConsoleError("GET attachments: the answer has no lists of files and placements",
                           type="unexpected-answer")
    found = []
    for row in rows:
        entry = entry_of(row)
        places = [p.get("commentId") for p in placements if p.get("attachmentId") == entry["id"]]
        entry["on_item"] = None in places
        entry["comments"] = [p for p in places if p is not None]
        found.append(entry)
    return found


def summary_of(number: Any) -> Dict[str, Any]:
    """`files` for `backlog show`: what is attached. An item is readable without them, so a console that has no files
    gives an empty list and any other failure is named in `files_error` instead of failing the read."""
    try:
        return {"files": [{k: f[k] for k in ("id", "name", "kind", "size", "state", "on_item", "comments")}
                          for f in of_item(number)]}
    except ConsoleError as exc:
        # `not-found` is a console older than files; the item itself was just read.
        return {"files": []} if exc.type in ("attachments-off", "not-found") \
            else {"files": None, "files_error": str(exc)}


def folder() -> str:
    """The job's own folder for files, made on first use. Anything already there that another user made or can read,
    or a link, is refused."""
    try:
        path = os.path.join(joblimits.temp_folder(), FOLDER)
    except joblimits.JobLimit as exc:
        raise ConsoleError(str(exc), type="folder-untrusted") from None
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    except OSError as exc:
        raise _disk_error(exc) from None
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise ConsoleError(f"{path} is not this job's own folder: remove it and try again", type="folder-untrusted")
    return path


def _disk_error(exc: OSError) -> ConsoleError:
    return ConsoleError(f"the file could not be stored: {type(exc).__name__} (errno {exc.errno})", type="disk")


def _present(fd: int, name: str, size: int) -> bool:
    """Whether an earlier `get` of this job left the whole file, so it is not asked for (and counted) twice. A file
    with another name elsewhere, or open to others, is not one `get` made."""
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1 \
        and info.st_uid == os.geteuid() and info.st_size == size


def _drop_stale_parts(fd: int) -> None:
    """Removes what a killed `get` left behind: this job's own part files, older than any download may take. A younger
    one may belong to a `get` running beside this one."""
    for name in os.listdir(fd):
        if not _PART.match(name):
            continue
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() \
                    and time.time() - info.st_mtime > console.DOWNLOAD_DEADLINE:
                os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            continue  # the `get` that wrote it has just finished


def fetch(entry: Dict[str, Any]) -> str:
    """One file into the folder; its path. It is written under a temporary name that did not exist and renamed once it
    is whole, relative to the open folder, so no link is followed and no part is ever left under the file's name."""
    where = folder()
    name = f"{entry['id']}.{EXTENSIONS.get(entry['type'] or '', 'bin')}"
    part = f".{entry['id']}.{secrets.token_hex(8)}.part"
    try:
        fd = os.open(where, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise _disk_error(exc) from None
    try:
        if _present(fd, name, entry["size"]):
            return os.path.join(where, name)
        _drop_stale_parts(fd)
        space = os.fstatvfs(fd)
        if space.f_bavail * space.f_frsize < entry["size"] + FREE_MARGIN:
            raise ConsoleError(f"no room for {entry['size']} bytes in {where}: remove files you no longer need",
                               type="disk")
        _store(fd, part, name, entry)
        return os.path.join(where, name)
    except OSError as exc:
        raise _disk_error(exc) from None
    finally:
        os.close(fd)


def _store(fd: int, part: str, name: str, entry: Dict[str, Any]) -> None:
    out = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(out, "wb") as sink:
            def write(chunk: bytes) -> None:
                # Mapped here: an OSError inside the download would read as a network failure.
                try:
                    sink.write(chunk)
                except OSError as exc:
                    raise _disk_error(exc) from None

            def restart() -> None:
                sink.seek(0)
                sink.truncate()

            console.download(console.project_path("attachments", entry["id"], "content"), entry["size"], write, restart)
        os.replace(part, name, src_dir_fd=fd, dst_dir_fd=fd)
    except BaseException:
        os.unlink(part, dir_fd=fd)
        raise


def _wanted(entries: List[Dict[str, Any]], ids: List[str], video: bool, of: str) -> List[Dict[str, Any]]:
    """What is fetched of `entries`, in order: a file or one frame itself, for a video its frames (and the video with
    `video`). `of` names where they are attached, for the refusal of another id."""
    known: Dict[str, Dict[str, Any]] = {}
    for f in entries:
        known[f["id"]] = f
        known.update((frame["id"], {**frame, "kind": "image", "video": f["id"]}) for frame in f.get("frames", []))
    missing = [i for i in ids if i not in known]
    if missing:
        raise ConsoleError(f"no such file on {of}: {', '.join(missing)}", type="file-unknown")
    wanted: List[Dict[str, Any]] = []
    for entry in (known[i] for i in dict.fromkeys(ids)):
        if entry["kind"] == "video":
            wanted.extend({**f, "video": entry["id"]} for f in entry["frames"])
        if entry["kind"] != "video" or video or not entry["frames"]:
            wanted.append(entry)
    return wanted


def get(ref: Any, ids: List[str], video: bool = False) -> Dict[str, Any]:
    """Fetches files of an item, as `_fetched` answers."""
    return _fetched(_wanted(of_item(ref), ids, video, f"item {ref}"), video=video)


def get_readable(entries: List[Dict[str, Any]], ids: List[str], of: str) -> Dict[str, Any]:
    """Fetches those of `entries` that Read opens (all of them without `ids`), as `_fetched` answers; a video is its
    frames, never the video itself."""
    return _fetched(_wanted(entries, ids or [e["id"] for e in entries], False, of), readable_only=True)


def _fetched(wanted: List[Dict[str, Any]], video: bool = False, readable_only: bool = False) -> Dict[str, Any]:
    """Every file wanted is in `files` with its `path`, or in `not_fetched` with `why`. `why` is always one of this module's own sentences, since the agent acts on it; what the console or the system
    said is data beside it, in `error`."""
    files: List[Dict[str, Any]] = []
    not_fetched: List[Dict[str, Any]] = []
    stopped: Optional[str] = None
    for entry in wanted:
        row = {k: entry[k] for k in ("id", "video", "at_ms", "name", "type", "size") if k in entry}
        why = stopped
        if why is None and entry["state"] != "ready":
            why = "the file was deleted: work without it" if entry["state"] == "deleted" \
                else "the file is not ready: work without it and say so"
        if why is None and entry.get("kind") == "video" and not video:
            why = "the video has no frames, so it cannot be looked at here: say so" if readable_only \
                else "the video has no frames; --video fetches the video itself"
        if why is None and readable_only and entry["type"] not in READABLE:
            why = "only pictures, PDF and plain text can be opened here: say so"
        if why is not None:
            not_fetched.append({**row, "why": why})
            continue
        try:
            files.append({**row, "path": fetch(entry)})
        except ConsoleError as exc:
            why = refusal(exc)
            not_fetched.append({**row, "why": why} if why else {**row, "why": FAILED, "error": str(exc)})
            stopped = why if exc.type in STOPS else None
    return {"files": files, "not_fetched": not_fetched}


def refusal(exc: ConsoleError) -> Optional[str]:
    """A refusal in words that say what the agent does next; None for one with nothing to add."""
    return {
        "attachments-off": "files are switched off on this console: work without them",
        "attachments-budget": "today's allowance for reading files is used up: work without the file and say so, "
                              "do not try again",
        "attachment-job-limit": "what this job may still read has no room for this file, though a smaller one may fit: "
                                "work without it and say so, do not try it again",
        "runner-too-old": "this runner is too old to pass on a file this large: work without it and say that the "
                          "runner needs an update",
        "attachment-not-found": "the file was deleted or this job may not read it: work without it",
    }.get(exc.type)
