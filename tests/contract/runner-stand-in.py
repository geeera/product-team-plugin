#!/usr/bin/env python3
"""A stand-in for the runner's job socket, for tests/contract/run-local.sh only (team-console#1105).

The real runner (team-console `apps/runner`, #1104) serves each job a Unix socket: `/ops/sign-verdict` answered by its
key agent with the job's role key, and the job's own API calls proxied with the job token plus the runner's JWT. No
runner runs in run-local.sh, so this script plays that part for one claimed `review` job:

  runner-stand-in.py SOCKET CONFIG.json

CONFIG names the API origin (`api`), the project, the runner (`runner`, its Ed25519 key `runner_key` as a PEM file),
the job (`job`, `token`, and for a review `role`, `pr_ref`, `head_sha`) and the audience (`team-console:local`). For a
review it makes a role key for `role` at start and registers it (`POST /api/v1/runner/keys`, the runner's JWT); it
prints `ready <roleKeyId|None>` on stdout. A job without a role gets the proxy alone (`verdict-kind` on the op). It signs only
the five request members, only for this job's token, pull request and head (the runner's local `verdict-binding`), and
fills the identity members itself, as `proxy/key-agent.ts` does. Local and test-only: never point it at a real
console; it needs python3 with `cryptography`.
"""
from __future__ import annotations

import base64
import http.client
import http.server
import json
import os
import re
import secrets
import socketserver
import sys
import time
import urllib.parse
import uuid
from datetime import datetime, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

FORWARDED = ("accept", "content-type", "idempotency-key", "if-match", "if-none-match")
PAYLOAD_KEYS = ("body_sha256", "env", "head_sha", "issued_at", "job_id", "nonce", "pr", "role", "v", "verdict")


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class StandIn:
    def __init__(self, config: dict):
        self.config = config
        self.api = urllib.parse.urlsplit(config["api"])
        with open(config["runner_key"], "rb") as f:
            self.runner_key = serialization.load_pem_private_key(f.read(), None)
        self.role_key = Ed25519PrivateKey.generate()
        self.role_key_id = None

    def runner_jwt(self) -> str:
        now = int(time.time())
        head = b64url(json.dumps({"alg": "EdDSA", "typ": "JWT"}, separators=(",", ":")).encode()) + "." + b64url(
            json.dumps({"sub": self.config["runner"], "aud": self.config["audience"], "iat": now, "exp": now + 120,
                        "jti": str(uuid.uuid4())}, separators=(",", ":")).encode())
        return head + "." + b64url(self.runner_key.sign(head.encode()))

    def call(self, method: str, path: str, body: bytes, headers: dict) -> tuple:
        conn = http.client.HTTPConnection(self.api.hostname, self.api.port, timeout=55)
        try:
            conn.request(method, path, body=body or None, headers=headers)
            resp = conn.getresponse()
            return resp.status, resp.getheader("Content-Type") or "application/json", resp.read()
        finally:
            conn.close()

    def register(self) -> int:
        raw = self.role_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        body = json.dumps({"role": self.config["role"],
                           "publicKeyJwk": {"kty": "OKP", "crv": "Ed25519", "x": b64url(raw)}}).encode()
        status, _, answer = self.call("POST", "/api/v1/runner/keys", body, {
            "Authorization": f"Bearer {self.runner_jwt()}", "Content-Type": "application/json"})
        if status not in (200, 201):
            sys.exit(f"role key not registered: HTTP {status} {answer[:300]!r}")
        self.role_key_id = json.loads(answer)["id"]
        return self.role_key_id

    def sign(self, request: object) -> tuple:
        """(status, problem slug or answer) as the key agent judges a request."""
        c = self.config
        if not isinstance(request, dict) or sorted(request) != sorted(["jobToken", "pr", "head_sha", "verdict",
                                                                         "body_sha256"]):
            return 422, "verdict-invalid"
        if request["jobToken"] != c["token"]:
            return 401, "verdict-token"
        if not c.get("role"):
            return 403, "verdict-kind"
        if request["verdict"] not in ("approved", "changes-requested") \
                or not re.fullmatch(r"[0-9a-f]{64}", str(request["body_sha256"])):
            return 422, "verdict-invalid"
        if request["pr"] != c["pr_ref"] or request["head_sha"] != c["head_sha"]:
            return 409, "verdict-binding"
        now = datetime.now(timezone.utc)
        payload = {"body_sha256": request["body_sha256"], "env": c["audience"], "head_sha": request["head_sha"],
                   "issued_at": now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z",
                   "job_id": c["job"], "nonce": b64url(secrets.token_bytes(16)), "pr": request["pr"],
                   "role": c["role"], "v": 1, "verdict": request["verdict"]}
        text = "{" + ",".join(f"{json.dumps(k)}:{json.dumps(payload[k])}" for k in PAYLOAD_KEYS) + "}"
        return 200, {"payload": text, "signature": b64url(self.role_key.sign(text.encode())),
                     "roleKeyId": self.role_key_id}


def handler_for(stand_in: StandIn):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def answer(self, status: int, body, content_type="application/json"):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def refuse(self, status: int, slug: str):
            self.answer(status, {"type": f"https://team-console/problems/{slug}", "title": "Refused by the runner",
                                 "status": status}, "application/problem+json")

        def handle_any(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            bearer = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            if bearer != stand_in.config["token"]:
                return self.refuse(401, "proxy-token-unknown")
            path = self.path
            if path == "/ops/sign-verdict" and self.command == "POST":
                try:
                    request = json.loads(body)
                except ValueError:
                    return self.refuse(415, "proxy-body-not-json")
                status, result = stand_in.sign(request)
                return self.answer(status, result) if status == 200 else self.refuse(status, result)
            headers = {k: v for k, v in self.headers.items() if k.lower() in FORWARDED}
            if body:
                headers["Content-Length"] = str(len(body))
            project = f"/api/v1/projects/{stand_in.config['project']}/"
            runner_job = f"/api/v1/runner/jobs/{stand_in.config['job']}/"
            if path.startswith(project):
                headers.update({"Authorization": f"Bearer {stand_in.config['token']}",
                                "X-Runner-Jwt": stand_in.runner_jwt()})
            elif path.startswith(runner_job) and path.rsplit("/", 1)[-1] in ("events", "heartbeat"):
                headers["Authorization"] = f"Bearer {stand_in.runner_jwt()}"
            else:
                return self.refuse(403, "proxy-path-not-allowed")
            status, content_type, answer = stand_in.call(self.command, path, body, headers)
            self.answer(status, answer, content_type)

        do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = handle_any

        def log_message(self, fmt, *args):
            sys.stderr.write(f"stand-in: {self.command} {self.path.split('?')[0]} {args[1] if len(args) > 1 else ''}\n")

    return Handler


class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        request, _ = super().get_request()
        return request, ("unix", 0)


def main() -> None:
    socket_path, config_path = sys.argv[1], sys.argv[2]
    with open(config_path, encoding="utf-8") as f:
        stand_in = StandIn(json.load(f))
    key_id = stand_in.register() if stand_in.config.get("role") else None
    if os.path.exists(socket_path):
        os.unlink(socket_path)
    server = UnixServer(socket_path, handler_for(stand_in))
    os.chmod(socket_path, 0o600)
    print(f"ready {key_id}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
