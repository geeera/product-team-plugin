"""Signed verdicts and the console gate (team-console#1105, Phase 2-C S4): `pr review`, `pr gate` and `pr merge` run as
their CLI against the fake console of test_console, served over a Unix socket the way the runner serves a job (its
key-agent op `/ops/sign-verdict` and the proxied API on one socket). The vendored `verdicts.*` and `gate.*` fixtures
are replayed; the runner's own refusals (`apps/runner/src/proxy/key-agent.ts` SIGN_REFUSALS) have no fixture there,
so they are problem documents of the shape `socket-server.ts` sends."""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
    from .test_console import RunnerSocketTest, fixture, problem, stand_in
    from .test_console_reads import P, ScriptTestCase, load
    from .test_pr import reviews_as_posted
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    from test_console import RunnerSocketTest, fixture, problem, stand_in
    from test_console_reads import P, ScriptTestCase, load
    from test_pr import reviews_as_posted
import contextlib
import copy
import hashlib
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from ptlib import console

pr = load("pr")
JOB = "00000000000000000000000001"  # the job the vendored verdict fixtures name
REPO = "acme/tc"
HEAD = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
HEAD_57 = "5555555555555555555555555555555555555555"
REVIEWER = stand_in("reviewer")
BODY = "REVIEW: APPROVED\n\n1. follow-up: a helper could be shared."
PR_GATE = json.loads((Path(__file__).resolve().parent / "contract" / "fixtures" / "gate" / "pr-gate.json")
                     .read_text(encoding="utf-8"))
REFUSAL_FIXTURES = ("verdicts.role", "verdicts.not-found", "verdicts.not-open", "verdicts.fork", "verdicts.invalid",
                    "verdicts.not-canonical", "verdicts.body-secret", "verdicts.body", "verdicts.binding",
                    "verdicts.lineage", "verdicts.env", "verdicts.expired", "verdicts.key", "verdicts.signature",
                    "verdicts.replay", "verdicts.given", "verdicts.stale-head")


def review_job(number=5, head=HEAD, role="reviewer", kind="review"):
    row = copy.deepcopy(fixture("children.list")["response"]["body"]["jobs"][0])
    row.update(id=JOB, kind=kind, role=role, state="running", items=[])
    if kind == "review":
        row["review"] = {"pr": number, "head_sha": head, "role": role}
    return row


def signed(number=5, head=HEAD, role="reviewer", verdict="approved", body=BODY, **change):
    """What the runner answers `/ops/sign-verdict`: the canonical payload text, a signature and the key id."""
    payload = {"body_sha256": hashlib.sha256(body.encode()).hexdigest(), "env": "team-console:local",
               "head_sha": head, "issued_at": "2026-11-12T10:00:00.000Z", "job_id": JOB,
               "nonce": "AAECAwQFBgcICQoLDA0ODw", "pr": f"github:{REPO}#{number}", "role": role, "v": 1,
               "verdict": verdict, **change}
    text = "{" + ",".join(f"{json.dumps(k)}:{json.dumps(payload[k])}" for k in sorted(payload)) + "}"
    return {"payload": text, "signature": "A" * 86, "roleKeyId": 1}


def gate_dto(gate_source="console", passed=True, head=HEAD_57, **change):
    """A GateDto: the first `pr-gate.json` scenario as the console answers it (#1103), on a full head SHA."""
    body = dict(copy.deepcopy(PR_GATE["cases"][0]["output"]), head_sha=head, source="console", gate_source=gate_source,
                mergeable="unknown")
    if not passed:
        body.update(passed=False, missing=["REVIEW: changes requested"],
                    verdicts=dict(body["verdicts"], REVIEW={"verdict": "CHANGES REQUESTED", "current": True,
                                                            "at": "2026-11-12T10:00:00.000Z"}))
    body.update(change)
    return body


class SocketJobTestCase(RunnerSocketTest, ScriptTestCase):
    """A console job served over its runner socket; GitHub is mocked per test."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"TC_JOB_ID": JOB, "TC_JOB_TOKEN": REVIEWER})
        env.start()
        self.addCleanup(env.stop)
        repo = mock.patch.object(pr.gh, "repo", return_value=REPO)
        repo.start()
        self.addCleanup(repo.stop)

    # RunnerSocketTest's own tests run once, in test_console.
    test_requests_go_through_the_unix_socket = None
    test_a_missing_socket_is_an_error_without_the_token = None
    test_a_socket_open_to_every_user_or_not_a_socket_is_refused = None

    def serve_kind(self, kind="slot-dev", role="dev"):
        row = dict(copy.deepcopy(fixture("children.list")["response"]["body"]["jobs"][0]), id=JOB, kind=kind, role=role,
                   state="running")
        self.fake.on("GET", f"{P}/jobs/{JOB}", (200, row, {}))

    def posts(self, path):
        return [s for s in self.fake.seen if s["method"] == "POST" and s["path"] == path]


class ReviewTest(SocketJobTestCase):
    def review(self, number=5, commit=HEAD, body=BODY):
        with mock.patch.object(pr.gh, "api", return_value={"id": 9, "html_url": "https://github.com/r/9"}) as api, \
                mock.patch.object(pr.gh, "review_token", return_value=None):
            code, out, err = self.run_cli(pr, "review", str(number), "--commit", commit, text=body)
        return code, out, err, api

    def serve_job(self, **target):
        self.fake.on("GET", f"{P}/jobs/{JOB}", (200, review_job(**target), {}))

    def test_a_review_job_signs_and_records_the_row_and_posts_nothing_on_github(self):
        fx = fixture("verdicts.recorded")
        self.serve_job()
        answer = signed()
        self.fake.on("POST", "/ops/sign-verdict", (200, answer, {}))
        self.fake.on("POST", fx["request"]["path"], (fx["response"]["status"], fx["response"]["body"], {}))
        code, out, err, api = self.review()
        self.assertEqual(code, 0, err)
        self.assertEqual(out["verdict_row"], {"id": fx["response"]["body"]["id"], "role": "reviewer",
                                              "verdict": "approved", "head_sha": HEAD})
        sign = self.posts("/ops/sign-verdict")[0]
        self.assertEqual(sign["body"], {"jobToken": REVIEWER, "pr": f"github:{REPO}#5", "head_sha": HEAD,
                                        "verdict": "approved",
                                        "body_sha256": hashlib.sha256(BODY.encode()).hexdigest()})
        self.assertNotIn("idempotency-key", sign["headers"])
        row = self.posts(fx["request"]["path"])[0]
        self.assertEqual(set(row["body"]), set(fx["request"]["body"]))
        self.assertEqual(row["body"], dict(answer, body=BODY))  # the runner's answer unchanged, the hashed body
        api.assert_not_called()

    def test_each_refusal_of_the_verdicts_route_is_explained_and_nothing_else_is_posted(self):
        for name in REFUSAL_FIXTURES:
            fx = fixture(name)
            number = int(fx["request"]["path"].split("/")[-2])
            head = HEAD_57 if number == 57 else HEAD
            with self.subTest(fixture=name):
                self.fake.routes, self.fake.seen = [], []
                self.serve_job(number=number, head=head)
                self.fake.on("POST", "/ops/sign-verdict", (200, signed(number, head), {}))
                self.fake.on("POST", fx["request"]["path"], (fx["response"]["status"], fx["response"]["body"], {}))
                with mock.patch.dict(os.environ, {"TC_JOB_TOKEN": stand_in(fx["as"]["role"])}):
                    code, out, err, api = self.review(number, head)
                slug = fx["response"]["body"]["type"].rsplit("/", 1)[-1]
                self.assertEqual((code, out), (1, None))
                self.assertIn("pr review: not recorded: ", err)
                self.assertRegex(err, rf"\({slug}[,)]")
                self.assertNotIn("\n", err.strip(), err)
                answer = fx["response"]["body"]
                self.assertIn(console.verdict_refusal(console.ConsoleError(
                    answer["detail"], status=fx["response"]["status"], type=slug, field=answer.get("field"),
                    kind=answer.get("kind"), reason=answer.get("reason"))), err)
                api.assert_not_called()  # never GitHub

    def test_every_route_slug_has_a_meaning(self):
        slugs = [fixture(n)["response"]["body"]["type"].rsplit("/", 1)[-1] for n in REFUSAL_FIXTURES]
        # VERDICT_PROBLEM_TYPES (`@shared/contracts` verdict.ts): the fixtures plus tracker-not-cut-over.
        self.assertEqual(sorted(slugs + ["tracker-not-cut-over"]), sorted([
            "verdict-role", "tracker-not-cut-over", "pull-request-not-found", "pull-request-not-open",
            "pull-request-fork", "verdict-invalid", "verdict-not-canonical", "body-secret", "verdict-body",
            "verdict-binding", "verdict-lineage", "verdict-env", "verdict-expired", "verdict-key",
            "verdict-signature", "verdict-replay", "verdict-given",
            "verdict-stale-head"]))
        for slug in slugs + ["tracker-not-cut-over"]:
            with self.subTest(slug=slug):
                self.assertIsNotNone(console.verdict_refusal(console.ConsoleError("d", status=409, type=slug)))
        self.assertIsNone(console.verdict_refusal(console.ConsoleError("d", status=503, type="verdict-key")))
        self.assertIn("this job is dev", console.verdict_refusal(console.ConsoleError(
            "d", status=403, type="verdict-role", reason="dev")))
        self.assertIn("(github-token)", console.verdict_refusal(console.ConsoleError(
            "d", status=422, type="body-secret", kind="github-token")))

    def test_each_refusal_of_the_runner_is_explained_and_nothing_is_posted(self):
        cases = {"verdict-invalid": 422, "verdict-token": 401, "verdict-kind": 403, "verdict-role": 403,
                 "verdict-binding": 409, "role-key-unavailable": 503, "not-yet": 501, "proxy-token-unknown": 401}
        for slug, status in cases.items():
            with self.subTest(slug=slug):
                self.fake.routes, self.fake.seen = [], []
                self.serve_job()
                self.fake.on("POST", "/ops/sign-verdict", problem(status, slug))
                code, out, err, api = self.review()
                self.assertEqual((code, out), (1, None))
                self.assertIn("pr review: not signed: ", err)
                self.assertIn(slug, err)
                self.assertNotIn("\n", err.strip(), err)
                self.assertEqual(len(self.posts("/ops/sign-verdict")), 1)  # an op is never retried
                self.assertEqual(self.posts(f"{P}/prs/5/verdicts"), [])
                api.assert_not_called()

    def test_an_answer_that_signs_something_else_is_refused_before_posting(self):
        for change in ({"head_sha": HEAD_57}, {"verdict": "changes-requested"}, {"role": "qa"},
                       {"job_id": "00000000000000000000000009"}, {"pr": "github:acme/other#5"},
                       {"body_sha256": "0" * 64}):
            with self.subTest(change=change):
                self.fake.routes, self.fake.seen = [], []
                self.serve_job()
                self.fake.on("POST", "/ops/sign-verdict", (200, signed(**change), {}))
                code, _, err, api = self.review()
                self.assertEqual(code, 1)
                self.assertIn("does not sign this job's verdict as asked", err)
                self.assertEqual(self.posts(f"{P}/prs/5/verdicts"), [])
                api.assert_not_called()
        for answer in (dict(signed(), signature="short"), dict(signed(), roleKeyId="1"),
                       dict(signed(), payload="{" + "x" * 2000)):
            with self.subTest(answer=str(answer)[:40]):
                self.fake.routes = []
                self.serve_job()
                self.fake.on("POST", "/ops/sign-verdict", (200, answer, {}))
                self.assertEqual(self.review()[0], 1)

    def test_the_verdict_must_be_the_jobs_own(self):
        self.serve_job()
        cases = (("5", HEAD, "QA: APPROVED\n\nx", "a qa verdict on #5"),
                 ("6", HEAD, BODY, "reviews PR #5, not #6"),
                 ("5", HEAD_57, BODY, f"at {HEAD_57}"),
                 ("5", HEAD, "Looks fine.\nREVIEW: APPROVED", "the first line must be exactly"))
        for number, commit, body, words in cases:
            with self.subTest(words=words):
                self.fake.seen = []
                code, _, err, api = self.review(int(number), commit, body)
                self.assertEqual(code, 1)
                self.assertIn(words, err)
                self.assertEqual(self.posts("/ops/sign-verdict"), [])
                api.assert_not_called()
        self.fake.seen = []
        code, _, err, _ = self.review(body="REVIEW: APPROVED\n" + "x" * console.VERDICT_BODY_MAX_BYTES)
        self.assertEqual(code, 1)
        self.assertIn("over the console's 16384", err)
        self.assertEqual(self.posts("/ops/sign-verdict"), [])

    def test_outside_a_review_job_only_the_github_review_is_posted(self):
        self.fake.on("GET", f"{P}/jobs/{JOB}", (200, review_job(kind="slot-qa", role="orchestrator"), {}))
        code, out, err, api = self.review()
        self.assertEqual((code, out["verdict_row"]), (0, None), err)
        self.assertEqual([s["path"] for s in self.fake.seen], [f"{P}/jobs/{JOB}"])
        api.assert_called_once()
        with mock.patch.dict(os.environ, dict.fromkeys((*pr.teamconfig.JOB_ENV, "TC_JOB_ID"), "")):
            self.fake.seen = []
            code, out, _, api = self.review()
        self.assertEqual((code, out["verdict_row"], self.fake.seen), (0, None, []))
        api.assert_called_once()

    def test_a_review_job_without_a_target_gives_no_verdict(self):
        job = review_job()
        del job["review"]  # a console older than #1102
        self.fake.on("GET", f"{P}/jobs/{JOB}", (200, job, {}))
        code, out, err, api = self.review()
        self.assertEqual((code, out), (1, None))
        self.assertIn("names no pull request, head and role of its own", err)
        self.assertEqual(self.posts("/ops/sign-verdict"), [])
        api.assert_not_called()

    def test_an_unreadable_job_posts_nothing(self):
        self.fake.on("GET", f"{P}/jobs/{JOB}", problem(503, "unavailable"))
        code, _, err, api = self.review()
        self.assertEqual(code, 1)
        self.assertIn("the job could not be read", err)
        api.assert_not_called()


@contextlib.contextmanager
def github(reviews, head=HEAD_57, base="dev", files=("apps/web/page.ts",), ci_state="pass", moved=None):
    """GitHub as the GitHub-era gate and the merge read it: PR 57 of acme/tc, `reviews` on it. `moved`: what a second
    `pr view` answers (a retarget between the gate and the merge PUT)."""
    info = {"number": 57, "base": base, "head": "feature/tc-412-x", "head_sha": head, "head_repo": REPO}
    views = [info] + ([dict(info, **moved)] if moved else [])
    with mock.patch.object(pr, "view", side_effect=lambda *_: views.pop(0) if len(views) > 1 else views[0]) as view, \
            mock.patch.object(pr, "changed_files", return_value=list(files)), \
            mock.patch.object(pr, "security_check", return_value=[]), \
            mock.patch.object(pr, "ci", return_value={"state": ci_state, "failing": [], "pending": [],
                                                      "passing": ["build"]}), \
            mock.patch.object(pr.gh, "api_list", return_value=reviews) as listed, \
            mock.patch.object(pr, "base_project_text", return_value=""), \
            mock.patch.object(pr.gh, "review_login", return_value=None), \
            mock.patch.object(pr.gh, "app_mode", return_value=False), \
            mock.patch.object(pr.gh, "acts_as_owner", return_value=False), \
            mock.patch.object(pr.gh, "api", return_value={"merged": True, "sha": "m1"}) as api, \
            reviews_as_posted():
        yield {"view": view, "reviews": listed, "api": api}


def approved(*roles, head=HEAD_57):
    return [{"body": f"{r}: APPROVED", "commit_id": head, "submitted_at": "2026-11-12T10:00:00Z",
             "user": {"login": "x"}} for r in roles]


class GateTest(SocketJobTestCase):
    EVENTS = f"/api/v1/runner/jobs/{JOB}/events"

    def setUp(self):
        super().setUp()
        self.reset()

    def reset(self):
        self.fake.routes = []
        self.serve_kind()
        self.serve_team_config()
        self.fake.on("POST", self.EVENTS, (200, {"lastSeq": 1, "capped": False}, {}))

    def gate(self, reviews, **kwargs):
        with github(reviews, **kwargs) as gh:
            code, out, err = self.run_cli(pr, "gate", "57")
        return code, out, err, gh

    def serve_gate(self, *answers):
        self.fake.on("GET", f"{P}/prs/57/gate", *answers)

    def test_with_gate_source_console_the_console_gate_is_the_gate(self):
        self.serve_gate((200, gate_dto(), {}))
        code, out, err, gh = self.gate([])  # no GitHub review at all: GitHub is not asked
        self.assertEqual(code, 0, err)
        self.assertEqual(out, gate_dto())
        self.assertTrue(out["passed"])
        gh["view"].assert_not_called()
        gh["reviews"].assert_not_called()
        self.assertEqual(self.posts(self.EVENTS), [])
        self.assertNotIn("gate-shadow", err)
        self.assertEqual(set(PR_GATE["keys"]) - set(out), set())  # the keys `pr gate` always printed

    def test_github_source_agreeing_shadow_prints_agree_and_posts_an_info_notice(self):
        self.serve_gate((200, gate_dto("github"), {}))
        code, out, err, _ = self.gate(approved("QA", "REVIEW"))
        self.assertEqual(code, 0, err)
        self.assertTrue(out["passed"], out["missing"])
        self.assertEqual(out["gate_shadow"], "agree")
        self.assertIn("gate-shadow: agree\n", err)
        event = self.posts(self.EVENTS)[0]
        self.assertEqual(event["body"], {"events": [{"level": "info", "kind": "notice", "payload": {
            "gate_shadow": "agree", "keys": [], "pr": 57, "head_sha": HEAD_57, "passed": True}}]})

    def test_a_mismatch_never_passes_a_pr(self):
        # GitHub approves; the console holds a changes-requested verdict row.
        self.serve_gate((200, gate_dto("github", passed=False), {}))
        code, out, err, _ = self.gate(approved("QA", "REVIEW"))
        self.assertEqual(code, 0)
        self.assertFalse(out["passed"])
        self.assertEqual(out["gate_shadow"], "mismatch(passed,verdicts)")
        self.assertIn("gate-shadow: mismatch(passed,verdicts)", err)
        self.assertIn("gate-shadow: mismatch(passed,verdicts): the GitHub and console gates disagree", out["missing"])
        payload = self.posts(self.EVENTS)[0]["body"]["events"][0]
        self.assertEqual((payload["level"], payload["payload"]["gate_shadow"], payload["payload"]["keys"]),
                         ("warn", "mismatch", ["passed", "verdicts"]))
        # The other way round: GitHub fails, the console passes — still no pass.
        self.reset()
        self.serve_gate((200, gate_dto("github"), {}))
        code, out, err, _ = self.gate(approved("QA"))
        self.assertFalse(out["passed"])
        self.assertEqual(out["gate_shadow"], "mismatch(passed,verdicts)")
        for change, key in (({"base": "main"}, "base"), ({"head_sha": HEAD}, "head_sha"),
                            ({"ci": {"state": "unknown"}, "passed": False, "missing": ["CI: unknown"]}, "ci")):
            with self.subTest(key=key):
                self.reset()
                self.serve_gate((200, gate_dto("github", **change), {}))
                _, out, _, _ = self.gate(approved("QA", "REVIEW"))
                self.assertFalse(out["passed"])
                self.assertIn(key, out["gate_shadow"])

    def test_a_notice_that_cannot_be_posted_changes_nothing(self):
        self.serve_gate((200, gate_dto("github"), {}))
        self.fake.routes = [r for r in self.fake.routes if r[0][1] != self.EVENTS]
        self.fake.on("POST", self.EVENTS, problem(403, "proxy-runner-route"))
        code, out, err, _ = self.gate(approved("QA", "REVIEW"))
        self.assertEqual(code, 0)
        self.assertTrue(out["passed"])
        self.assertIn("gate-shadow: the notice was not posted (403", err)

    def test_a_project_still_on_github_issues_keeps_the_github_gate(self):
        fx = fixture("gate.not-cut-over")
        self.serve_gate((fx["response"]["status"], fx["response"]["body"], {}))
        code, out, err, _ = self.gate(approved("QA", "REVIEW"))
        self.assertEqual(code, 0)
        self.assertTrue(out["passed"])
        self.assertEqual(out["gate_shadow"], "unavailable(tracker-not-cut-over)")
        self.assertEqual(self.posts(self.EVENTS), [])

    def test_an_unreadable_console_gate_passes_nothing(self):
        fx = fixture("gate.not-found")
        answers = {"gate.not-found": (fx["response"]["status"], fx["response"]["body"], {}),
                   "503": problem(503, "unavailable"),
                   "another source": (200, gate_dto("vcs"), {}),
                   "passed with a blocker": (200, gate_dto(missing=["SECURITY: no verdict"]), {}),
                   "passed on failing CI": (200, gate_dto(ci={"state": "fail"}), {}),
                   "a short head": (200, gate_dto(head="abc"), {}),
                   "an unknown role": (200, gate_dto(required=["QA", "DEV"]), {}),
                   "not the console's": (200, gate_dto(source="github"), {})}
        for name, answer in answers.items():
            with self.subTest(answer=name):
                self.reset()
                self.serve_gate(answer)
                code, out, err, gh = self.gate(approved("QA", "REVIEW"))
                self.assertEqual(code, 0)
                self.assertFalse(out["passed"])
                self.assertEqual(len(out["missing"]), 1)
                self.assertIn("the console gate of PR #57 could not be read", out["missing"][0])
                self.assertIn("so it does not pass", out["missing"][0])
                gh["reviews"].assert_not_called()
        self.assertIn("pull-request-not-found", console.gate_refusal(console.ConsoleError(
            "d", status=404, type="pull-request-not-found")))

    def test_console_text_in_the_gate_stays_one_line(self):
        self.serve_gate((200, gate_dto(passed=False, missing=["REVIEW: changes\nrequested x"]), {}))
        _, out, _, _ = self.gate([])
        self.assertEqual(out["missing"], ["REVIEW: changes requested x"])


class MergeTest(SocketJobTestCase):
    """`pr merge` obeys the authoritative gate and keeps #745's base and head pin."""

    def setUp(self):
        super().setUp()
        self.serve_kind()
        self.serve_team_config()
        self.fake.on("POST", f"/api/v1/runner/jobs/{JOB}/events", (200, {"lastSeq": 1, "capped": False}, {}))

    def merge(self, reviews, **kwargs):
        with github(reviews, **kwargs) as gh:
            code, out, err = self.run_cli(pr, "merge", "57", "--method", "squash")
        puts = [c for c in gh["api"].call_args_list if c.args[1:2] == ("PUT",)]
        return code, out, err, puts

    def test_a_changes_requested_verdict_row_blocks_the_merge(self):
        self.fake.on("GET", f"{P}/prs/57/gate", (200, gate_dto(passed=False), {}))
        code, _, err, puts = self.merge(approved("QA", "REVIEW"))  # GitHub alone would pass
        self.assertEqual(code, 1)
        self.assertIn("refusing to merge #57: REVIEW: changes requested", err)
        self.assertEqual(puts, [])

    def test_with_gate_source_github_a_changes_requested_row_blocks_through_the_shadow(self):
        self.fake.on("GET", f"{P}/prs/57/gate", (200, gate_dto("github", passed=False), {}))
        code, _, err, puts = self.merge(approved("QA", "REVIEW"))
        self.assertEqual(code, 1)
        self.assertIn("gate-shadow: mismatch(passed,verdicts)", err)
        self.assertEqual(puts, [])

    def test_the_console_gate_passed_merges_the_judged_head(self):
        self.fake.on("GET", f"{P}/prs/57/gate", (200, gate_dto(), {}))
        code, out, err, puts = self.merge([])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["merged"], True)
        self.assertEqual([c.args for c in puts], [(f"repos/{REPO}/pulls/57/merge", "PUT",
                                                   {"merge_method": "squash", "sha": HEAD_57,
                                                    "commit_title": "Pull request (#57)", "commit_message": pr.mergetext.MESSAGE})])

    def test_the_base_and_head_the_console_judged_are_pinned(self):
        for moved, words in (({"base": "main"}, "the base changed from 'dev' to 'main'"),
                             ({"head_sha": HEAD}, f"the head moved from {HEAD_57} to {HEAD}")):
            with self.subTest(moved=moved):
                self.fake.routes = []
                self.serve_kind()
                self.serve_team_config()
                self.fake.on("GET", f"{P}/prs/57/gate", (200, gate_dto(), {}))
                code, _, err, puts = self.merge([], moved=moved)
                self.assertEqual(code, 1)
                self.assertIn(words, err)
                self.assertEqual(puts, [])
        # The console judged another base than GitHub shows now: the pin refuses as well.
        self.fake.routes = []
        self.serve_kind()
        self.fake.on("GET", f"{P}/prs/57/gate", (200, gate_dto(base="stage"), {}))
        code, _, err, puts = self.merge([])
        self.assertEqual(code, 1)
        self.assertIn("the base changed from 'stage' to 'dev'", err)
        self.assertEqual(puts, [])


if __name__ == "__main__":
    unittest.main()
