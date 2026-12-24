"""The identity of a runner's job comes from its folder: `<runner home>/jobs/<job id>/{clone,sock,tmp}`.

Every runner release makes that folder, before the clone, and the job cannot change it. The scripts run from the
clone, or in it from the runner's read-only plugin copy, so the folder is found from where this module and the working
directory are. What it settles is put into this process's environment when `ptlib` is imported, before anything reads
it: the console client, the job limits, temporary files and child processes then all see the same job.

The token and the project stay the runner's variables: the job's socket accepts only the job's own.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import MutableMapping, Optional

API_URL = "http://tc/api/v1"  # the runner's JOB_API_URL: the host is a name only, the socket is the address
RUNNER_TOKEN = "tcj_"
JOB_ID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")  # a ULID, like every id of the console
_TREE_ID = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
# In a job these are the scripts' built-in addresses, and nothing here reads the handoff file.
_DROPPED = ("PT_GITHUB_API", "PT_NTFY_SERVER", "TC_HANDOFF_FILE")


class JobFolderError(ValueError):
    """A run that is a runner's job without one job folder to take its identity from."""


def folder_of(path: Path) -> Optional[Path]:
    """The job folder `path` (every link resolved) is in, or None."""
    for folder in (path, *path.parents):
        if folder.parent.name == "jobs" and JOB_ID.fullmatch(folder.name):
            return folder
    return None


def _runner_home_of(module: Path) -> Optional[Path]:
    """The runner's home when this module is in its plugin copy, `<home>/plugin/<tree id>/…`."""
    for folder in module.parents:
        home = folder.parent.parent
        if folder.parent.name == "plugin" and _TREE_ID.fullmatch(folder.name) and (home / "jobs").is_dir():
            return home
    return None


def find(module: Path, cwd: Optional[Path]) -> Optional[Path]:
    """The one job folder of this run, or None outside a runner's job."""
    found = {folder for folder in (folder_of(module), folder_of(cwd) if cwd else None) if folder}
    if len(found) > 1:
        raise JobFolderError("two job folders: the scripts are in one, the working directory is in the other")
    folder = found.pop() if found else None
    home = _runner_home_of(module)
    if home is not None and (folder is None or folder.parent.parent != home):
        raise JobFolderError("the runner's plugin copy works in a job folder of the same runner only")
    return folder


def pin(module: Path, cwd: Optional[Path], env: MutableMapping[str, str]) -> None:
    """Put what the job folder settles into `env`. Outside a runner's job nothing changes; variables that name a
    runner's job without its folder are refused, never used."""
    folder = find(module, cwd)
    if folder is None:
        if env.get("TC_RUNNER_SOCKET", "").strip() or env.get("TC_JOB_TOKEN", "").strip().startswith(RUNNER_TOKEN):
            raise JobFolderError("the variables name a runner's job, but there is no job folder here")
        return
    temp = str(folder / "tmp")
    env.update({"TC_JOB_ID": folder.name, "TC_API_URL": API_URL, "TMPDIR": temp,
                "TC_RUNNER_SOCKET": str(folder / "sock" / "tc.sock")})
    for name in _DROPPED:
        env.pop(name, None)
    tempfile.tempdir = temp


def pin_process() -> None:
    try:
        cwd: Optional[Path] = Path.cwd()
    except FileNotFoundError:  # a working directory that was removed is in no job
        cwd = None
    try:
        pin(Path(__file__).resolve(), cwd, os.environ)
    except JobFolderError as exc:
        raise SystemExit(f"console job: {exc}") from None
