"""`pr` in a console `review` job (team-console#1567): the change from the job's own clone at the bound commit, the rest
from `GET …/prs/:number/review-input`, never GitHub. The clones are real git repositories."""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
    from .test_console import problem
    from .test_console_reads import P, load
    from .test_job_limits import JOB, JobTestCase
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    from test_console import problem
    from test_console_reads import P, load
    from test_job_limits import JOB, JobTestCase
import contextlib
import io
import os
import subprocess
import unittest
from unittest import mock

from ptlib import reviewjob

pr = load("pr")
MARKER = "TC_END_q7Lm2Vx9AbCdEfGhIjKl"
READS = ("view", "checks", "security-check", "files", "diff")


class CloneTestCase(JobTestCase):
    """A clone whose origin/dev moved on after `feature/tc-412-x` left it; the clone itself stands on dev."""

    def setUp(self):
        super().setUp()
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        self.clone = self.tmp / "clone"
        self.clone.mkdir()
        os.chdir(self.clone)
        self.git("init", "-q", "-b", "dev")
        self.write("kept.md", "one\n")
        self.write("old.md", "".join(f"line {n}\n" for n in range(20)))
        self.start = self.commit("start")
        self.git("checkout", "-q", "-b", "work")
        self.change()
        self.head = self.commit("change")
        self.git("checkout", "-q", "dev")
        self.write("later.md", "on dev only\n")
        self.git("update-ref", "refs/remotes/origin/dev", self.commit("later"))
        self.git("update-ref", "refs/remotes/origin/feature/tc-412-x", self.head)
        for name in ("api", "api_list", "raw"):
            patch = mock.patch.object(pr.gh, name, side_effect=AssertionError("GitHub was asked"))
            patch.start()
            self.addCleanup(patch.stop)

    def change(self):
        self.write("kept.md", f"one\ntwo {MARKER}\n")
        self.git("mv", "old.md", "new.md")

    def write(self, name, text):
        (self.clone / name).write_bytes(text if isinstance(text, bytes) else text.encode())

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", "-c",
                               "commit.gpgsign=false", *args], check=True, capture_output=True).stdout.decode().strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def serve(self, answer=None, **change):
        job = {"pr": 57, "head_sha": self.head, "role": "qa"}
        dto = {"number": 57, "role": "qa", "title": f"x {MARKER}", "body": "text", "body_truncated": False,
               "base": "dev", "branch": "feature/tc-412-x", "head_sha": self.head,
               "merge_base": self.start, "draft": False,
               "checks": {"state": "pass", "failing": [], "pending": [], "passing": ["build"]},
               "security_reasons": ["sensitive path: apps/api/auth.ts"], "items": ["TC-412"],
               "previous_verdicts": [{"verdict": "changes-requested", "head_sha": "c" * 40, "base": None,
                                      "body": "QA: CHANGES REQUESTED", "created_at": "2026-12-27T10:00:00.000Z"}],
               "previous_verdicts_more": False, **change}
        self.dto = dto
        self.job = job
        patch = mock.patch.object(reviewjob.console, "job", return_value={"kind": "review", "role": "qa", "review": job})
        patch.start()
        self.addCleanup(patch.stop)
        self.fake.on("GET", f"{P}/prs/57/review-input", answer or (200, dict(dto, extra="not shown"), {}))

    def diff(self, *argv):
        out, err = io.StringIO(), ""
        with mock.patch("sys.argv", ["pr", "diff", "57", *argv]), contextlib.redirect_stdout(out):
            try:
                pr.main()
            except SystemExit as exc:
                err = str(exc.code)
        return out.getvalue(), err


class ReadsTest(CloneTestCase):
    def test_view_checks_and_security_come_from_the_console_with_markers_masked(self):
        self.serve()
        code, out, err = self.run_cli(pr, "view", "57")
        self.assertEqual((code, out), (0, dict(self.dto, title="x TC_END_[hidden]")), err)
        self.assertEqual(self.run_cli(pr, "checks", "57")[1], self.dto["checks"])
        self.assertEqual(self.run_cli(pr, "security-check", "57")[1],
                         {"required": True, "reasons": ["sensitive path: apps/api/auth.ts"]})

    def test_files_and_diff_are_the_change_since_the_branch_left_the_base(self):
        self.serve()
        self.assertEqual(self.run_cli(pr, "files", "57")[1], {
            "merge_base": self.start, "head_sha": self.head, "files": ["kept.md", "new.md", "old.md"],
            "not_shown": []})
        text, err = self.diff()
        self.assertEqual(err, "")
        self.assertTrue(text.startswith(f"[page 1 of 1, from {self.start} to {self.head}]\n"), text)
        self.assertIn("+two TC_END_[hidden]\n", text)
        self.assertIn("rename from old.md\nrename to new.md\n", text)
        self.assertNotIn(MARKER, text)
        self.assertNotIn("later.md", text)

    def test_nothing_the_clone_configures_runs_or_hides_a_change(self):
        ran = self.tmp / "ran"
        self.git("config", "diff.external", f"touch {ran}")
        self.git("config", "diff.x.textconv", f"touch {ran}; echo same")
        self.git("config", "core.pager", f"touch {ran}")
        self.git("config", "diff.noprefix", "true")
        (self.clone / ".git" / "info" / "attributes").write_text("*.md diff=x\n")
        self.serve()
        self.assertIn("+++ b/kept.md\n", self.diff()[0])
        self.assertFalse(ran.exists())

    def test_a_file_whose_lines_are_not_shown_is_named(self):
        self.git("checkout", "-q", "work")
        self.write("logo.bin", b"\0\1\2")
        self.head = self.commit("binary")
        self.git("update-ref", "refs/remotes/origin/feature/tc-412-x", self.head)
        self.serve()
        out = self.run_cli(pr, "files", "57")[1]
        self.assertEqual(out["not_shown"], ["logo.bin"])
        self.assertIn("logo.bin", out["files"])
        self.assertIn("Binary files /dev/null and b/logo.bin differ", self.diff()[0])


class PagesTest(CloneTestCase):
    def change(self):
        self.write("kept.md", "".join(f"{n} {'x' * 90}\n" for n in range(600)) + "y" * 60_000 + "\n")

    def test_the_pages_hold_the_whole_diff_and_say_how_many_there_are(self):
        self.serve()
        first, _ = self.diff()
        header, _, body = first.partition("\n")
        self.assertRegex(header, r"^\[page 1 of \d, from .*; the next: --page 2\]$")
        count, text = int(header.split()[3].rstrip(",")), body
        for page in range(2, count + 1):
            header, _, body = self.diff("--page", str(page))[0].partition("\n")
            self.assertIn(f"[page {page} of {count},", header)
            self.assertLessEqual(len(body), reviewjob.DIFF_PAGE_CODE_POINTS)
            text += body
        self.assertNotIn("the next", header)
        self.assertEqual(text.rstrip("\n"), self.git("diff", self.start, self.head))
        for page in ("0", str(count + 1)):
            self.assertIn(f"the diff has {count} page(s)", self.diff("--page", page)[1])


class RefusalsTest(CloneTestCase):
    def refused(self, words, reads=READS):
        for cmd in reads:
            with self.subTest(cmd=cmd):
                code, out, err = self.run_cli(pr, cmd, "57")
                self.assertEqual((code, out), (1, None))
                self.assertIn(words, err)

    def test_another_pull_request_is_refused_before_it_is_asked_for(self):
        self.serve()
        for cmd in READS:
            with self.subTest(cmd=cmd):
                self.assertIn("this job reviews PR #57, not #58", self.run_cli(pr, cmd, "58")[2])
        self.assertEqual(self.fake.seen, [])

    def test_a_job_without_a_target_reads_nothing(self):
        self.serve()
        reviewjob.console.job.return_value["review"] = None
        self.refused("names no pull request")

    def test_each_refusal_of_the_console_has_a_meaning_and_no_fallback(self):
        for status, slug, words in ((403, "review-input-refused", "no longer runs"),
                                    (409, "verdict-stale-head", "the head or base moved"),
                                    (409, "pull-request-not-open", "merged or closed"),
                                    (409, "pull-request-fork", "in a fork"),
                                    (404, "pull-request-not-found", "holds no such pull request"),
                                    (404, "not-found", "older than this plugin needs"), (503, "unavailable", "503")):
            with self.subTest(slug=slug):
                self.fake.routes.clear()
                self.serve(problem(status, slug))
                self.refused(words, ("view", "diff"))

    def test_an_answer_that_is_not_this_jobs_input_is_refused(self):
        for change in ({"number": 58}, {"role": "security"}, {"head_sha": "c" * 40}, {"head_sha": "short"},
                       {"merge_base": None}, {"merge_base": "dev"},
                       {"base": ""}, {"branch": None}, {"checks": {"state": "green"}}, {"checks": None},
                       {"previous_verdicts": [{"verdict": "approved"}]}, {"security_reasons": None},
                       {"body_truncated": "no"}):
            with self.subTest(change=change):
                self.fake.routes.clear()
                self.serve(**change)
                self.refused("unexpected-answer", ("checks",))

    def test_unknown_checks_are_printed_as_unknown(self):
        self.serve(checks={"state": "unknown", "failing": [], "pending": [], "passing": []})
        self.assertEqual(self.run_cli(pr, "checks", "57")[1]["state"], "unknown")

    def test_a_clone_without_the_commit_its_branch_or_its_history_shows_no_change(self):
        ref = "refs/remotes/origin/feature/tc-412-x"
        self.serve()
        with self.subTest("no such branch"):
            self.git("update-ref", "-d", ref)
            self.refused("is not on this clone's origin/feature/tc-412-x", ("files", "diff"))
        with self.subTest("the branch no longer holds the commit"):
            self.git("update-ref", ref, self.start)
            self.refused("is not on this clone's", ("files", "diff"))
            self.git("update-ref", ref, self.head)
        later = self.git("rev-parse", "refs/remotes/origin/dev")
        for start, words in ((self.head, "there is no change to review"), ("c" * 40, "needs the full history"),
                             (later, "needs the full history")):
            with self.subTest(start=start):
                self.fake.routes.clear()
                self.serve(merge_base=start)
                self.refused(words, ("files", "diff"))
        with self.subTest("no such commit"):
            self.head = "c" * 40
            self.fake.routes.clear()
            self.serve()
            self.refused("does not hold the commit", ("files", "diff"))

    def test_the_change_starts_where_the_console_says_wherever_the_clones_base_stands(self):
        self.git("checkout", "-q", "work")
        self.write("more.md", "more\n")
        middle, self.head = self.head, self.commit("more")
        self.git("update-ref", "refs/remotes/origin/feature/tc-412-x", self.head)
        self.serve()
        for base in (middle, self.head, None):
            with self.subTest(base=base):
                self.git("update-ref", *(("refs/remotes/origin/dev", base) if base else ("-d", "refs/remotes/origin/dev")))
                out = self.run_cli(pr, "files", "57")[1]
                self.assertEqual((out["merge_base"], out["files"]),
                                 (self.start, ["kept.md", "more.md", "new.md", "old.md"]))

    def test_a_replaced_commit_of_the_clone_does_not_change_the_history(self):
        later = self.git("rev-parse", "refs/remotes/origin/dev")
        self.git("replace", "--graft", self.head, later)
        self.serve(merge_base=later)
        self.refused("in the history of", ("files", "diff"))

    def test_a_graft_of_the_clone_does_not_change_the_history(self):
        later = self.git("rev-parse", "refs/remotes/origin/dev")
        (self.clone / ".git" / "info").mkdir(exist_ok=True)
        (self.clone / ".git" / "info" / "grafts").write_text(f"{self.head} {later}\n")
        self.serve(merge_base=later)
        self.refused("in the history of", ("files", "diff"))

    def test_pages_are_a_review_jobs_only(self):
        self.serve_job()
        self.assertIn("--page is for a console review job", self.diff("--page", "2")[1])

    def test_an_unreadable_job_reads_nothing(self):
        self.refused("the job could not be read")
        self.assertEqual({s["path"] for s in self.fake.seen}, {f"{P}/jobs/{JOB}"})


if __name__ == "__main__":
    unittest.main()
