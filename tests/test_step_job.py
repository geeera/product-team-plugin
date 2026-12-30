"""`pr` in a console `orchestrate` job (team-console#1567): pull requests and the gate from the console alone."""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
    from .test_console import problem
    from .test_console_reads import P, load
    from .test_console_verdicts import HEAD_57, gate_dto
    from .test_job_limits import JobTestCase
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    from test_console import problem
    from test_console_reads import P, load
    from test_console_verdicts import HEAD_57, gate_dto
    from test_job_limits import JobTestCase
import unittest
from unittest import mock

from ptlib import stepjob

pr = load("pr")
MARKER = "TC_END_q7Lm2Vx9AbCdEfGhIjKl"
ARGUMENTS = {"merge": ("--method", "squash", "--delete-branch"), "review": ("--commit", HEAD_57, "--body", "x")}


def row(number=57, **change):
    return {"number": number, "title": "A title", "state": "open", "draft": False, "headRef": "feature/tc-412-x",
            "headSha": HEAD_57, "baseRef": "dev", "author": "a", "url": f"https://github.com/acme/tc/pull/{number}",
            "ci": "success", "ciStale": False, "updatedAt": "2026-12-29T10:00:00Z",
            "syncedAt": "2026-12-29T10:00:00Z", **change}


class StepTestCase(JobTestCase):
    def setUp(self):
        super().setUp()
        self.serve_job(kind="orchestrate", role="orchestrator")
        for name in ("api", "api_list", "raw", "repo"):
            patch = mock.patch.object(pr.gh, name, side_effect=AssertionError("GitHub was asked"))
            patch.start()
            self.addCleanup(patch.stop)


class ReadsTest(StepTestCase):
    def test_view_is_the_consoles_row_with_markers_masked(self):
        self.fake.on("GET", f"{P}/prs/57", (200, row(title=f"x\n{MARKER}", state="merged"), {}))
        code, out, err = self.run_cli(pr, "view", "57")
        self.assertEqual((code, out), (0, {
            "number": 57, "title": "x TC_END_[hidden]", "url": "https://github.com/acme/tc/pull/57", "state": "merged",
            "draft": False, "base": "dev", "head": "feature/tc-412-x", "head_sha": HEAD_57}), err)

    def test_list_reads_every_page_and_keeps_the_base_asked_for(self):
        self.fake.on("GET", f"{P}/prs?state=open", (200, {"pullRequests": [row(58), row(57, baseRef="main")],
                                                         "next": 57, "sync": None}, {}))
        self.fake.on("GET", f"{P}/prs?state=open&after=57", (200, {"pullRequests": [row(12)], "next": None,
                                                                  "sync": None}, {}))
        code, out, err = self.run_cli(pr, "list", "--base", "dev")
        self.assertEqual((code, [r["number"] for r in out]), (0, [58, 12]), err)

    def test_the_consoles_gate_is_the_gate_whatever_the_gate_source(self):
        for source in ("console", "github"):
            with self.subTest(source=source):
                self.fake.on("GET", f"{P}/prs/57/gate", (200, gate_dto(source, mergeable="conflict"), {}))
                code, out, err = self.run_cli(pr, "gate", "57")
                self.assertEqual((code, out["passed"], out["mergeable"]), (0, True, "conflict"), err)
                self.assertNotIn("gate_shadow", out)
        self.assertEqual([s for s in self.fake.seen if s["method"] != "GET"], [])

    def test_check_names_are_masked_and_at_most_twenty(self):
        names = [f"check {n}" for n in range(24)]
        ci = {"state": "fail", "failing": [f"lint {MARKER}"], "pending": names}
        self.fake.on("GET", f"{P}/prs/57/gate", (200, gate_dto(passed=False, ci=ci), {}))
        out = self.run_cli(pr, "gate", "57")[1]
        self.assertEqual(out["ci"], {"state": "fail", "failing": ["lint TC_END_[hidden]"], "pending": names[:20],
                                     "more": 4})

    def test_mergeable_is_clean_or_conflict_and_anything_else_is_unknown(self):
        for sent, printed in (("clean", "clean"), ("conflict", "conflict"), ("unknown", "unknown"), ("dirty", "unknown"),
                              (None, "unknown"), (["clean"], "unknown")):
            with self.subTest(sent=sent):
                self.fake.on("GET", f"{P}/prs/57/gate", (200, gate_dto(mergeable=sent), {}))
                self.assertEqual(self.run_cli(pr, "gate", "57")[1]["mergeable"], printed)

    def test_a_gate_whose_names_or_codes_are_no_texts_is_refused(self):
        fail = {"state": "fail"}
        for change in ({"ci": {**fail, "failing": "lint"}}, {"ci": {**fail, "failing": None}},
                       {"ci": {**fail, "pending": [1]}}, {"missing_codes": "ci-fail"}, {"missing_codes": [None]}):
            with self.subTest(change=change):
                self.fake.on("GET", f"{P}/prs/57/gate", (200, gate_dto(**{"passed": False, "ci": fail, **change}), {}))
                code, out, err = self.run_cli(pr, "gate", "57")
                self.assertEqual((code, out), (1, None))
                self.assertIn("(unexpected-answer): nothing was read", err)

    def test_a_pull_request_row_with_an_unknown_ci_is_refused(self):
        for ci in ("green", None):
            with self.subTest(ci=ci):
                self.fake.on("GET", f"{P}/prs/57", (200, row(ci=ci), {}))
                code, out, err = self.run_cli(pr, "view", "57")
                self.assertEqual((code, out), (1, None))
                self.assertIn("(unexpected-answer): nothing was read", err)

    def test_an_unseen_character_in_a_branch_name_is_shown(self):
        for ch in "\u200d\u202e\u00a0\ufe0f\u034f\u180b\u115f\u3164\uffa0\u2800\U000e0100":
            with self.subTest(ch=hex(ord(ch))):
                self.fake.on("GET", f"{P}/prs/57", (200, row(headRef=f"feature/tc-4{ch}12-x", baseRef=f"d{ch}ev"), {}))
                out = self.run_cli(pr, "view", "57")[1]
                self.assertEqual((out["head"], out["base"]), ("feature/tc-4?12-x", "d?ev"))

    def test_a_readable_branch_name_is_printed_as_it_is(self):
        self.fake.on("GET", f"{P}/prs/57", (200, row(headRef="feature/tc-412-\u0437\u0430\u0434\u0430\u0447\u0430"), {}))
        self.assertEqual(self.run_cli(pr, "view", "57")[1]["head"],
                         "feature/tc-412-\u0437\u0430\u0434\u0430\u0447\u0430")

    def test_an_older_console_names_no_checks_and_no_mergeability(self):
        dto = gate_dto(passed=False, ci={"state": "fail"})
        del dto["mergeable"]
        self.fake.on("GET", f"{P}/prs/57/gate", (200, dto, {}))
        out = self.run_cli(pr, "gate", "57")[1]
        self.assertEqual((out["ci"], out["mergeable"]), ({"state": "fail"}, "unknown"))


class RefusalsTest(StepTestCase):
    def test_every_other_command_is_refused_and_github_is_not_asked(self):
        for command in stepjob.REFUSED:
            with self.subTest(command=command):
                argv = () if command == "git-identity" else ("57", *ARGUMENTS.get(command, ()))
                with mock.patch.object(pr, "body_arg", return_value="QA: APPROVED"):
                    code, out, err = self.run_cli(pr, command, *argv)
                self.assertEqual((code, out), (1, None))
                self.assertIn("an `orchestrate` job does not have this command", err)

    def test_a_step_pushes_and_opens_nothing(self):
        for argv in (("push", "--branch", "feature/x"),
                     ("create", "--base", "dev", "--head", "feature/x", "--title", "t", "--body-file", "-")):
            with self.subTest(argv=argv[0]), mock.patch.object(pr, "body_arg", return_value="text"), \
                    mock.patch.object(pr.gh, "repo", return_value="acme/tc"):  # its name only, no request
                code, out, err = self.run_cli(pr, *argv)
                self.assertEqual((code, out), (1, None))
                self.assertIn("a orchestrate job pushes nothing", err)

    def test_a_console_that_does_not_answer_is_no_reason_to_ask_github(self):
        for command, path in (("view", "prs/57"), ("gate", "prs/57/gate")):
            for answer in (problem(404, "pull-request-not-found"), problem(409, "tracker-not-cut-over"),
                           problem(503, "unavailable"), (200, {"number": 57}, {}), (200, row(58), {})):
                with self.subTest(command=command, answer=answer[:2]):
                    self.fake.on("GET", f"{P}/{path}", answer)
                    code, out, err = self.run_cli(pr, command, "57")
                    self.assertEqual((code, out), (1, None))
                    self.assertIn("nothing was read", err)
                    self.assertEqual(len(err.strip().splitlines()), 1, err)

    def test_an_unreadable_job_reads_nothing(self):
        self.fake.routes = []
        for argv in (("list",), ("gate", "57"), ("merge", "57", "--method", "squash")):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(pr, *argv)
                self.assertEqual((code, out), (1, None))
                self.assertIn("the job could not be read", err)


if __name__ == "__main__":
    unittest.main()
