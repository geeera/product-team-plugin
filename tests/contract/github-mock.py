#!/usr/bin/env python3
"""A local stand-in for the GitHub REST endpoints `scripts/pr` calls for one pull request (run-local.sh, #1041).

  github-mock.py PORT REPO NUMBER HEAD_REF HEAD_SHA

Serves `PT_GITHUB_API=http://127.0.0.1:PORT`: the pull request (open, clean, base `dev`), its files (one
UI-library change: a code path, no security path), green CI on the head, no project.yml on the base, its
reviews (a `pr review` POST is stored and listed), the merge PUT (the PR is merged after it) and the branch
DELETE. Test-only: no auth is checked, state lives in memory, nothing leaves the machine.
"""
from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PORT, REPO, NUMBER, HEAD_REF, HEAD_SHA = int(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]
LOGIN = "run-local-agent"
state = {"merged": False, "reviews": []}
lock = threading.Lock()


def pull() -> dict:
    return {"number": NUMBER, "title": "run-local pull request", "html_url": f"https://github.com/{REPO}/pull/{NUMBER}",
            "state": "closed" if state["merged"] else "open", "merged": state["merged"], "draft": False,
            "mergeable": True, "mergeable_state": "clean", "body": "Closes the run-local item",
            "base": {"ref": "dev", "repo": {"full_name": REPO}},
            "head": {"ref": HEAD_REF, "sha": HEAD_SHA, "repo": {"full_name": REPO}}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # one line per call on stderr, for the transcript
        sys.stderr.write(f"github-mock: {self.command} {self.path}\n")

    def answer(self, status: int, body=None) -> None:
        raw = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length)) if length else {}

    def route(self) -> None:
        path = urlsplit(self.path).path
        base = f"/repos/{REPO}"
        pr = f"{base}/pulls/{NUMBER}"
        with lock:
            if self.command == "GET" and path == "/user":
                return self.answer(200, {"login": LOGIN})
            if self.command == "GET" and path == base:
                return self.answer(200, {"full_name": REPO, "owner": {"login": REPO.split("/")[0]},
                                         "default_branch": "dev"})
            if self.command == "GET" and path == pr:
                return self.answer(200, pull())
            if self.command == "GET" and path == f"{pr}/files":
                return self.answer(200, [{"filename": "libs/console/ui/src/lib/run-local.ts", "status": "modified"}])
            if self.command == "GET" and path == f"{pr}/reviews":
                return self.answer(200, state["reviews"])
            if self.command == "POST" and path == f"{pr}/reviews":
                fields = self.body()
                review = {"id": len(state["reviews"]) + 1, "user": {"login": LOGIN}, "body": fields.get("body"),
                          "commit_id": fields.get("commit_id"), "state": "COMMENTED",
                          "submitted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z",
                          "html_url": f"https://github.com/{REPO}/pull/{NUMBER}#review"}
                state["reviews"].append(review)
                return self.answer(200, review)
            if self.command == "GET" and path == f"{base}/commits/{HEAD_SHA}/check-runs":
                return self.answer(200, {"total_count": 1, "check_runs": [
                    {"name": "ci", "status": "completed", "conclusion": "success"}]})
            if self.command == "GET" and path in (f"{base}/commits/{HEAD_SHA}/statuses",
                                                  f"{base}/commits/{HEAD_SHA}/check-suites"):
                return self.answer(200, [])
            if self.command == "GET" and path == f"{base}/contents/.product-team/project.yml":
                return self.answer(404, {"message": "Not Found"})
            if self.command == "PUT" and path == f"{pr}/merge":
                fields = self.body()
                if state["merged"] or fields.get("sha") != HEAD_SHA:
                    return self.answer(409, {"message": "Head branch was modified or the PR is merged"})
                state["merged"] = True
                return self.answer(200, {"merged": True, "sha": "f" * 40, "message": "Pull Request merged"})
            if self.command == "DELETE" and path == f"{base}/git/refs/heads/{HEAD_REF}":
                return self.answer(204)
        return self.answer(404, {"message": f"run-local GitHub mock: no route {self.command} {path}"})

    do_GET = do_POST = do_PUT = do_DELETE = route


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
