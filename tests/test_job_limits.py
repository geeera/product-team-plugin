"""What the scripts refuse inside a console job (team-console#1567): text comes on standard input only, `pr commit` and
`pr merge` take the options the job skills use, and a `task` job pushes and opens the pull request of its own item only.
Outside a job every one of these calls behaves as before."""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
    from .test_console import fixture
    from .test_console_reads import P, ScriptTestCase, dto, load
    from .test_pr import reviews_as_posted
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    from test_console import fixture
    from test_console_reads import P, ScriptTestCase, dto, load
    from test_pr import reviews_as_posted
import contextlib
import copy
import errno
import io
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from ptlib import joblimits, markers, teamconfig, vendoring

pr = load("pr")
backlog = load("backlog")
design_cli = load("design")
ROOT = Path(__file__).resolve().parents[1]
JOB = "00000000000000000000000001"
REPO = "acme/tc"
STDIN_ONLY = "standard input"


def stdin(text):
    return mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(text.encode("utf-8")), encoding="utf-8"))


def outside_a_job():
    return mock.patch.dict(os.environ, {name: "" for name in (*teamconfig.JOB_ENV, "TC_JOB_ID")})


class JobTestCase(ScriptTestCase):
    """The environment of a console job (ConsoleTestCase), with its id; GitHub is a mock."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.dict(os.environ, {"TC_JOB_ID": JOB}),
                      mock.patch.object(pr.gh, "repo", return_value=REPO)):
            patch.start()
            self.addCleanup(patch.stop)
        api = mock.patch.object(pr.gh, "api", return_value={"number": 5, "html_url": f"https://github.com/{REPO}/pull/5"})
        self.api = api.start()
        self.addCleanup(api.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.file = self.tmp / "text.md"
        self.file.write_text("text of a file", encoding="utf-8")

    def serve_job(self, kind="task", role="dev", items=(412,), payload=None):
        row = copy.deepcopy(fixture("children.list")["response"]["body"]["jobs"][0])
        row.update(id=JOB, kind=kind, role=role, state="running", items=list(items))
        if payload is not None:
            row["payload"] = payload
        self.fake.on("GET", f"{P}/jobs/{JOB}", (200, row, {}))

    def serve_item(self, number=412, **change):
        self.fake.on("GET", f"{P}/items/{number}", (200, dto(number, **change), {}))


class TextInputTest(JobTestCase):
    """P1: long text on standard input only."""

    CALLS = (
        (pr, ("create", "--base", "dev", "--head", "feature/tc-412-x", "--title", "t", "--body-file")),
        (pr, ("review", "5", "--commit", "a" * 40, "--body-file")),
        (backlog, ("create", "--title", "t", "--kind", "chore", "--body-file")),
        (backlog, ("comment", "412", "--body-file")),
        (backlog, ("edit", "412", "--body-file")),
        (backlog, ("decide", "412", "--body-file")),
    )

    def test_a_job_never_reads_a_text_from_a_path(self):
        for module, argv in self.CALLS:
            for path in (str(self.file), "./-", "/dev/null"):
                with self.subTest(argv=argv[0], path=path):
                    code, out, err = self.run_cli(module, *argv, path)
                    self.assertEqual((code, out), (1, None))
                    self.assertIn(STDIN_ONLY, err)
        self.api.assert_not_called()
        self.assertEqual(self.fake.seen, [])

    def test_the_equals_form_and_an_abbreviation_are_refused_too(self):
        for option in (f"--body-file={self.file}", f"--body-f={self.file}"):
            with self.subTest(option=option):
                code, _, err = self.run_cli(backlog, "comment", "412", option)
                self.assertEqual(code, 1)
                self.assertIn(STDIN_ONLY, err)
        self.assertEqual(self.fake.seen, [])

    def test_a_job_passes_the_text_on_standard_input(self):
        self.serve_job(payload={"base": "dev", "branchPrefix": "feature", "pr": None})
        self.serve_item()
        with stdin("Closes TC-412\n\nТекст"):
            code, _, err = self.run_cli(pr, *self.CALLS[0][1], "-")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.api.call_args.args[2]["body"], "Closes TC-412\n\nТекст")

    def test_a_job_never_takes_a_text_as_an_argument(self):
        for module, argv in self.CALLS:
            for body in (("--body", "text"), ("--body=text",), ("--body", "text", "--body-file", "-")):
                with self.subTest(argv=argv[0], body=body), stdin("other text"):
                    code, out, err = self.run_cli(module, *argv[:-1], *body)
                    self.assertEqual((code, out), (1, None))
                    self.assertIn("standard input", err)
        self.api.assert_not_called()
        self.assertEqual(self.fake.seen, [])

    def test_outside_a_job_a_text_is_taken_as_an_argument(self):
        with outside_a_job():
            for module in (pr, backlog):
                self.assertEqual(module.body_arg(mock.Mock(body_file=None, body="text")), "text")

    def test_a_failed_reason_note_is_finished_on_standard_input_in_a_job(self):
        self.assertEqual(backlog.note_command(7, "why"), "backlog comment 7 --body-file -")
        with outside_a_job():
            self.assertEqual(backlog.note_command(7, "why"), "backlog comment 7 --body why")

    def test_text_that_is_not_utf8_is_an_error(self):
        with mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(b"\xff\xfe"), encoding="utf-8")):
            code, _, err = self.run_cli(backlog, "comment", "412", "--body-file", "-")
        self.assertEqual(code, 1)
        self.assertIn("UTF-8", err)
        self.assertEqual(self.fake.seen, [])

    def test_outside_a_job_a_file_is_read_as_before(self):
        args = mock.Mock(body_file=str(self.file), body=None)
        with outside_a_job():
            self.assertEqual(pr.body_arg(args), "text of a file")
            self.assertEqual(backlog.body_arg(args), "text of a file")


class EndMarkerTest(JobTestCase):
    """The end marker of a job's here-document comes from `backlog marker` (team-console#1567)."""

    MARKER = "TC_END_q7Lm2Vx9AbCdEfGhIjKl"

    def test_marker_prints_a_fresh_marker_and_asks_nobody(self):
        seen = set()
        for _ in range(20):
            code, out, err = self.run_cli(backlog, "marker")
            self.assertEqual((code, list(out), err), (0, ["marker"], ""))
            self.assertRegex(out["marker"], r"\ATC_END_[A-Za-z0-9]{%d}\Z" % markers.MARKER_LENGTH)
            seen.add(out["marker"])
        self.assertEqual(len(seen), 20)
        self.assertEqual(self.fake.seen, [])
        self.api.assert_not_called()

    def test_a_text_holding_a_marker_never_leaves_a_job(self):
        # What a here-document that did not end where it should looks like.
        for module, argv in TextInputTest.CALLS:
            for text in (f"text\n{self.MARKER}\nmore", "a TC_END_[hidden] b"):
                with self.subTest(argv=argv[0], text=text), stdin(text):
                    code, out, err = self.run_cli(module, *argv, "-")
                    self.assertEqual((code, out), (1, None))
                    self.assertIn("end marker", err)
                    self.assertNotIn(self.MARKER, err)
        self.api.assert_not_called()
        self.assertEqual(self.fake.seen, [])

    def test_an_argument_holding_a_marker_never_leaves_a_job(self):
        calls = ((pr, ("create", "--base", "dev", "--head", "feature/tc-412-x", "--body-file", "-", "--title")),
                 (pr, ("commit", "-m")),
                 (backlog, ("create", "--kind", "chore", "--body-file", "-", "--title")),
                 (backlog, ("edit", "412", "--title")),
                 (backlog, ("move", "412", "blocked", "--reason")),
                 (backlog, ("close", "412", "--reason")))
        with mock.patch.object(pr, "commit") as commit:
            for module, argv in calls:
                for text in (f"a {self.MARKER}", "a TC_END_[hidden] b"):
                    with self.subTest(argv=argv[0], text=text), stdin("text"):
                        code, out, err = self.run_cli(module, *argv, text)
                        self.assertEqual((code, out), (1, None))
                        self.assertIn("end marker", err)
                        self.assertNotIn(self.MARKER, err)
        commit.assert_not_called()
        self.api.assert_not_called()
        self.assertEqual(self.fake.seen, [])

    def test_outside_a_job_an_argument_with_a_marker_is_passed_on(self):
        with outside_a_job():
            joblimits.check_arguments(["-m", self.MARKER])

    def test_a_text_may_name_the_prefix(self):
        with stdin("every here-document ends with a TC_END_ marker"):
            self.assertEqual(joblimits.read_body("-", "--body-file"), "every here-document ends with a TC_END_ marker")

    def test_what_a_job_reads_from_github_shows_no_marker(self):
        def diff():
            out = io.StringIO()
            with mock.patch.object(pr.gh, "raw", return_value=f"+{self.MARKER}\n"), \
                    mock.patch("sys.argv", ["pr", "diff", "5"]), contextlib.redirect_stdout(out):
                pr.main()
            return out.getvalue()

        def listed():
            row = {"number": 5, "title": f"x {self.MARKER}", "base": {"ref": "dev"}, "head": {"ref": "feature/x"},
                   "html_url": "u"}
            with mock.patch.object(pr.gh, "api_list", return_value=[row]):
                return self.run_cli(pr, "list")[1][0]["title"]

        self.serve_job()
        self.assertEqual((diff(), listed()), ("+TC_END_[hidden]\n", "x TC_END_[hidden]"))
        with outside_a_job():
            self.assertEqual((diff(), listed()), (f"+{self.MARKER}\n", f"x {self.MARKER}"))

    def test_outside_a_job_a_text_with_a_marker_is_passed_on(self):
        with outside_a_job(), stdin(f"about {self.MARKER}"):
            self.assertEqual(pr.body_arg(mock.Mock(body_file="-", body=None)), f"about {self.MARKER}")


class CommitOptionsTest(JobTestCase):
    """P1: the message of `pr commit` comes with -m."""

    def commit(self, *argv):
        with mock.patch.object(pr, "commit", return_value=0) as commit:
            code, _, err = self.run_cli(pr, "commit", *argv)
        return code, err, commit

    def test_a_job_commits_with_a_message_and_plain_flags(self):
        for argv in (("-m", "feat: x"), ("-m", "a", "-m", "b", "--", "a.py", "-F"), ("-a", "-m", "x"), ("-am", "x"),
                     ("--message", "x"), ("--message=x",), ("-m", "--file"), ("--amend", "--no-edit"), ("--no-edit", "-a", "--amend"),
                     ("--amend", "-m", "x")):
            with self.subTest(argv=argv):
                code, err, commit = self.commit(*argv)
                self.assertEqual(code, 0, err)
                commit.assert_called_once_with(list(argv))

    def test_every_other_option_is_refused(self):
        path = str(self.file)
        for argv in (("-F", path), (f"-F{path}",), ("--file", path), (f"--file={path}",), (f"--fil={path}",),
                     ("-t", path), (f"-t{path}",), ("--template", path), (f"--template={path}",), ("-aF", path),
                     ("-m", "x", f"--pathspec-from-file={path}"), ("-m", "x", "--no-verify"), ("-m", "x", "a.py"),
                     ("-C", "HEAD"), ("-m",)):
            with self.subTest(argv=argv):
                code, err, commit = self.commit(*argv)
                self.assertEqual(code, 1)
                self.assertIn("pr commit", err)
                commit.assert_not_called()

    def test_a_commit_without_a_message_is_refused(self):
        for argv in (("-a",), ("--amend",), ("--no-edit",), ("--allow-empty",), ("-q", "--", "a.py"),
                     ("--", "-m", "x"), ("--amend", "--", "--no-edit")):
            with self.subTest(argv=argv):
                code, err, commit = self.commit(*argv)
                self.assertEqual(code, 1)
                self.assertIn("needs the message", err)
                commit.assert_not_called()

    def test_outside_a_job_git_takes_every_option(self):
        for argv in (("-F", str(self.file), "--no-verify"), ("-a",)):
            with self.subTest(argv=argv), outside_a_job():
                code, err, commit = self.commit(*argv)
                self.assertEqual(code, 0, err)
                commit.assert_called_once_with(list(argv))


class DesignFilesTest(JobTestCase):
    """P1: the design commands read and write only where the job's own files are."""

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.temp = self.tmp / "temp"
        self.temp.mkdir()
        for patch in (mock.patch.dict(os.environ, {"TMPDIR": str(self.temp)}),
                      mock.patch.object(design_cli, "repo_root", return_value=self.repo),
                      mock.patch.object(design_cli, "target", return_value={
                          "issue": 781, "revision": "01M6YSNJ0000000000RV000001", "round": "v4", "job": JOB})):
            patch.start()
            self.addCleanup(patch.stop)

    def design(self, *argv):
        with mock.patch.object(design_cli, "node", return_value=0) as node:
            stderr = io.StringIO()
            with mock.patch("sys.stderr", stderr), mock.patch("sys.stdout", io.StringIO()):
                code = design_cli.main(list(argv))
        return code, stderr.getvalue(), node

    def test_a_question_is_never_read_from_a_path(self):
        with mock.patch.object(design_cli.design, "outcome") as outcome:
            code, err, _ = self.design("outcome", "--question-file", str(self.file))
        self.assertEqual(code, 1)
        self.assertIn(STDIN_ONLY, err)
        outcome.assert_not_called()

    def test_a_question_on_standard_input_is_sent(self):
        answer = {"id": "r", "state": "question", "issue": 781, "round": "v4"}
        with mock.patch.object(design_cli.design, "outcome", return_value=answer) as outcome, stdin("Which one?\n"):
            code, err, _ = self.design("outcome", "--question-file", "-")
        self.assertEqual(code, 0, err)
        outcome.assert_called_once_with(781, "01M6YSNJ0000000000RV000001", commit=None, question="Which one?")

    def test_the_revision_file_stays_in_the_temp_folder(self):
        outside = self.tmp / "elsewhere.json"
        link = self.temp / "link.json"
        link.symlink_to(outside)
        folder = self.temp / "folder"
        folder.symlink_to(self.tmp)
        rev = {"round": "v4"}
        for path in (outside, link, folder / "x.json", self.temp / ".." / "x.json", self.temp):
            with self.subTest(path=path), mock.patch.object(design_cli.design, "revision", return_value=rev):
                code, err, _ = self.design("revision", "--out", str(path))
                self.assertEqual(code, 1)
                self.assertIn("temp folder", err)
        self.assertFalse(outside.exists())
        self.assertFalse((self.tmp / "x.json").exists())

    REVISION = {"id": "r", "issue": 781, "round": "v4", "baseSha": "a" * 40, "state": "open", "ops": [],
                "comments": [], "note": None, "words": []}

    def revision(self, *argv, before_write=None):
        """`design revision` of a served revision; `before_write` runs after the path was checked."""
        def apply_input(_rev):
            if before_write:
                before_write()
            return {"ops": []}

        with mock.patch.object(design_cli.design, "revision", return_value=self.REVISION), \
                mock.patch.object(design_cli.design, "apply_input_of", side_effect=apply_input):
            return self.design("revision", *argv)[:2]

    def test_the_revision_file_is_written_in_the_temp_folder(self):
        own = self.temp / "rev.json"
        own.write_text("a longer text of an earlier run", encoding="utf-8")
        code, err = self.revision("--out", str(own))
        self.assertEqual(code, 0, err)
        self.assertEqual(own.read_text(encoding="utf-8"), '{\n  "ops": []\n}\n')

    def test_a_temp_folder_reached_through_a_link_works_without_options(self):
        link = self.tmp / "link-to-temp"
        link.symlink_to(self.temp)
        with mock.patch.dict(os.environ, {"TMPDIR": str(link)}), \
                mock.patch.object(design_cli.design, "round_dir", return_value=self.repo):
            code, err = self.revision()
            self.assertEqual(code, 0, err)
            code, err, node = self.design("apply")
        self.assertEqual(code, 0, err)
        written = Path(node.call_args.args[0][2])
        self.assertIn(self.temp, written.parents)
        self.assertEqual(written.read_text(encoding="utf-8"), '{\n  "ops": []\n}\n')

    def test_a_second_name_of_another_file_is_not_written(self):
        own = self.temp / "rev.json"
        os.link(self.file, own)
        code, err = self.revision("--out", str(own))
        self.assertEqual(code, 1)
        self.assertIn("--out", err)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "text of a file")

    def test_a_link_made_after_the_check_is_not_followed(self):
        own, folder = self.temp / "rev.json", self.temp / "folder"
        folder.mkdir()

        def link_the_folder():
            folder.rmdir()
            folder.symlink_to(self.tmp)

        for path, swap in ((own, lambda: own.symlink_to(self.file)), (folder / "text.md", link_the_folder)):
            with self.subTest(path=path):
                code, err = self.revision("--out", str(path), before_write=swap)
                self.assertEqual(code, 1)
                self.assertIn("--out", err)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "text of a file")

    def test_only_a_plain_file_is_opened_for_the_revision(self):
        fifo = self.temp / "rev.json"
        os.mkfifo(fifo)
        result = {}
        # A blocking open would wait for a reader for ever: the thread and its timeout make that a failure, not a hang.
        worker = threading.Thread(target=lambda: result.update(answer=self.revision("--out", str(fifo))), daemon=True)
        worker.start()
        worker.join(10)
        if worker.is_alive():
            os.close(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK))
            worker.join(10)
            self.fail("the open waited for a reader")
        code, err = result["answer"]
        self.assertEqual(code, 1)
        self.assertIn("--out", err)
        self.assertIn("not a plain file", err)

    def test_a_path_that_cannot_be_opened_as_a_plain_file_is_a_job_limit(self):
        own = self.temp / "rev.json"
        for number in (errno.ENXIO, errno.ELOOP, errno.EACCES):
            with self.subTest(errno=number), \
                    mock.patch.object(joblimits.os, "open", side_effect=OSError(number, os.strerror(number))):
                with self.assertRaises(joblimits.JobLimit) as raised:
                    joblimits.write_temp_file(own, "--out", "text")
                self.assertIn("--out", str(raised.exception))
                if number == errno.ENXIO:
                    self.assertIn("not a plain file", str(raised.exception))
        self.assertFalse(own.exists())

    def test_a_refused_default_file_never_mentions_out(self):
        outside = self.tmp / "elsewhere.json"
        default = design_cli.default_revision_file(design_cli.target()["revision"])
        cases = (("a link", lambda: default.symlink_to(outside)),
                 ("a second name", lambda: os.link(self.file, default)))
        for name, plant in cases:
            with self.subTest(case=name):
                plant()
                try:
                    code, err = self.revision()
                finally:
                    default.unlink()
                self.assertEqual(code, 1)
                self.assertIn("the revision file", err)
                self.assertNotIn("--out", err)
                self.assertNotIn("leave it out", err)
        with self.subTest(case="a temp folder in the clone"), mock.patch.dict(os.environ, {"TMPDIR": str(self.repo)}):
            code, err = self.revision()
            self.assertEqual(code, 1)
            self.assertNotIn("--out", err)
        self.assertFalse(outside.exists())
        self.assertEqual(self.file.read_text(encoding="utf-8"), "text of a file")

    def test_a_job_without_its_temp_folder_writes_and_reads_no_revision_file(self):
        for value in ("", str(self.tmp / "missing"), "temp"):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"TMPDIR": value}), \
                    mock.patch.object(design_cli.design, "round_dir", return_value=self.repo):
                for argv in ((), ("--out", str(self.temp / "rev.json"))):
                    code, err = self.revision(*argv)
                    self.assertEqual(code, 1)
                    self.assertIn("TMPDIR", err)
                code, err, node = self.design("apply")
                self.assertEqual(code, 1)
                self.assertIn("TMPDIR", err)
                node.assert_not_called()
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_outside_a_job_the_revision_file_needs_no_temp_folder(self):
        with outside_a_job(), mock.patch.dict(os.environ, {"TMPDIR": ""}):
            code, err = self.revision("--out", str(self.tmp / "elsewhere.json"))
        self.assertEqual(code, 0, err)

    def test_apply_reads_a_revision_file_of_the_temp_folder_only(self):
        with mock.patch.object(design_cli.design, "round_dir", return_value=self.repo):
            code, err, node = self.design("apply", "--revision", str(self.file))
            self.assertEqual(code, 1)
            self.assertIn("temp folder", err)
            node.assert_not_called()
            own = self.temp / "rev.json"
            own.write_text("{}", encoding="utf-8")
            code, err, node = self.design("apply", "--revision", str(own))
        self.assertEqual(code, 0, err)
        node.assert_called_once()

    def test_check_and_shoot_take_files_of_the_clone_only(self):
        (self.repo / "link.json").symlink_to(self.file)
        for command in ("check", "shoot"):
            for path in (self.file, self.repo / "link.json", self.repo / ".." / "text.md"):
                with self.subTest(command=command, path=path):
                    code, err, node = self.design(command, str(path))
                    self.assertEqual(code, 1)
                    self.assertIn("this clone", err)
                    node.assert_not_called()
        own = self.repo / "design.json"
        own.write_text("{}", encoding="utf-8")
        code, err, node = self.design("check", str(own))
        self.assertEqual(code, 0, err)
        node.assert_called_once()

    def test_outside_a_job_check_takes_any_file(self):
        with outside_a_job():
            code, err, node = self.design("check", str(self.file))
        self.assertEqual(code, 0, err)
        node.assert_called_once()


class MergeOptionsTest(JobTestCase):
    """P2: a job merges one way only, and a step not at all (test_step_job)."""

    def test_other_options_are_refused_before_anything_is_read(self):
        for argv in (("--method", "merge"), ("--method", "rebase"), ("--method", "squash", "--ci-only"),
                     ("--method", "squash", "--ci"), ("--method", "merge", "--ci-only", "--delete-branch")):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(pr, "merge", "5", *argv)
                self.assertEqual((code, out), (1, None))
                self.assertIn("in a console job", err)
        self.api.assert_not_called()
        self.assertEqual(self.fake.seen, [])

    def test_another_kinds_merge_still_reaches_the_gate(self):
        self.serve_job(kind="slot-dev", role="dev")
        info = {"number": 5, "base": "dev", "head": "feature/tc-412-x", "head_sha": "a" * 40, "head_repo": REPO}
        with mock.patch.object(pr, "view", return_value=info), \
                mock.patch.object(pr, "gate", return_value={"passed": False, "missing": ["QA"]}) as gate:
            code, _, err = self.run_cli(pr, "merge", "5", "--method", "squash", "--delete-branch")
        self.assertEqual(code, 1)
        self.assertIn("QA", err)
        gate.assert_called_once()

    def test_outside_a_job_ci_only_is_judged_as_before(self):
        info = {"number": 5, "base": "dev", "head": "feature/x", "head_sha": "a" * 40, "head_repo": REPO}
        with outside_a_job(), mock.patch.object(pr, "view", return_value=info), \
                mock.patch.object(pr, "changed_files", return_value=[]):
            code, _, err = self.run_cli(pr, "merge", "5", "--method", "merge", "--ci-only")
        self.assertEqual(code, 1)
        self.assertIn("--ci-only refused", err)


class TaskBranchTest(JobTestCase):
    """P5: a task job pushes its own item's branch and opens the pull request into the base it was given."""

    GIVEN = {"base": "dev", "branchPrefix": "feature", "pr": None}

    def setUp(self):
        super().setUp()
        pulls = mock.patch.object(pr.gh, "api_list", return_value=[])
        self.pulls = pulls.start()
        self.addCleanup(pulls.stop)

    def push(self, branch):
        with mock.patch.object(pr, "push", return_value={"branch": branch}) as push:
            code, _, err = self.run_cli(pr, "push", "--branch", branch)
        self.assertEqual(push.called, code == 0)
        return code, err

    def create(self, base, head):
        self.api.reset_mock()
        code, _, err = self.run_cli(pr, "create", "--base", base, "--head", head, "--title", "t", text="b")
        self.assertEqual(self.api.called, code == 0)
        return code, err

    def test_the_branch_of_the_jobs_item_is_pushed(self):
        self.serve_job(payload=self.GIVEN)
        self.serve_item()
        for branch in ("feature/tc-412-export", "feature/412-export"):
            with self.subTest(branch=branch):
                code, err = self.push(branch)
                self.assertEqual(code, 0, err)

    def test_any_other_branch_is_refused(self):
        self.serve_job(payload=self.GIVEN)
        self.serve_item()
        for branch in ("feature/tc-413-export", "feature/st-412-export", "feature/export", "feature/tc-4120-export",
                       "fix/tc-412-export", "hotfix/tc-412-export", "docs/tc-412-export"):
            with self.subTest(branch=branch):
                code, err = self.push(branch)
                self.assertEqual(code, 1)
                self.assertIn("TC-412", err)

    def test_a_branch_checked_out_without_the_option_is_held_to_the_same_rule(self):
        self.serve_job(payload=self.GIVEN)
        self.serve_item()
        with mock.patch.object(pr, "current_branch", return_value="feature/tc-413-x"), \
                mock.patch.object(pr, "push") as push:
            code, _, err = self.run_cli(pr, "push")
        self.assertEqual(code, 1, err)
        push.assert_not_called()

    def test_a_rework_pushes_the_head_of_a_pull_request_linked_to_the_item(self):
        self.serve_job(payload=dict(self.GIVEN, pr=57))
        self.serve_item()
        self.pulls.return_value = [{"number": 57, "head": {"ref": "fix/old-name", "repo": {"full_name": REPO}}}]
        for linked, expected in (([412], 0), ([413], 1), ([], 1)):
            with self.subTest(linked=linked), mock.patch.object(
                    pr.console, "pr_items", return_value={"items": [{"number": n} for n in linked]}):
                self.assertEqual(self.push("fix/old-name")[0], expected)
        self.pulls.return_value[0]["head"]["repo"] = {"full_name": "someone/tc"}
        with mock.patch.object(pr.console, "pr_items", return_value={"items": [{"number": 412}]}):
            self.assertEqual(self.push("fix/old-name")[0], 1)

    def test_the_pull_request_goes_into_the_base_the_console_gave(self):
        self.serve_job(payload=self.GIVEN)
        self.serve_item()
        self.assertEqual(self.create("dev", "feature/tc-412-x")[0], 0)
        for base, head in (("main", "feature/tc-412-x"), ("stage", "feature/tc-412-x"), ("other", "feature/tc-412-x"),
                           ("dev", "feature/tc-413-x"), ("dev", "someone:feature/tc-412-x")):
            with self.subTest(base=base, head=head):
                code, err = self.create(base, head)
                self.assertEqual(code, 1)
                self.assertIn("task job", err)

    def test_without_a_payload_main_is_for_a_production_bug_only(self):
        self.serve_job()
        self.serve_item()
        self.assertEqual(self.create("dev", "feature/tc-412-x")[0], 0)
        self.assertEqual(self.create("stage", "fix/tc-412-x")[0], 0)
        self.assertEqual(self.create("stage", "feature/tc-412-x")[0], 1)
        self.assertEqual(self.create("main", "hotfix/tc-412-x")[0], 1)

    def test_a_hotfix_item_goes_into_main(self):
        self.serve_job()
        self.serve_item(kind="bug", severity="critical", flags=["in-production", "sev:critical"])
        self.assertEqual(self.create("main", "hotfix/tc-412-x")[0], 0)
        self.assertEqual(self.create("main", "feature/tc-412-x")[0], 1)
        self.assertEqual(self.create("dev", "hotfix/tc-412-x")[0], 1)

    def test_a_job_the_console_does_not_answer_for_pushes_nothing(self):
        self.fake.on("GET", f"{P}/jobs/{JOB}",
                     (404, {"type": "job-not-found", "title": "Not Found", "status": 404}, {}))
        code, err = self.push("feature/tc-412-x")
        self.assertEqual(code, 1, err)

    def test_a_task_of_no_single_item_pushes_nothing(self):
        self.serve_job(items=(412, 413))
        self.assertEqual(self.push("feature/tc-412-x")[0], 1)

    def test_a_design_revision_pushes_the_design_branch(self):
        self.serve_job(kind="design-revision", role="ui-designer")
        code, err = self.push("design/781-v4")
        self.assertEqual(code, 0, err)

    def test_a_design_revision_opens_no_pull_request(self):
        self.serve_job(kind="design-revision", role="ui-designer")
        code, err = self.create("dev", "design/781-v4")
        self.assertEqual(code, 1)
        self.assertIn("design-revision", err)

    def test_every_other_kind_pushes_and_opens_nothing(self):
        for kind in ("orchestrate", "chat", "slot-dev", "slot-pm", "burn", "a-kind-of-a-newer-console"):
            with self.subTest(kind=kind):
                self.serve_job(kind=kind, role="orchestrator")
                for code, err in (self.push("feature/tc-412-x"), self.create("dev", "feature/tc-412-x")):
                    self.assertEqual(code, 1)
                    self.assertIn(kind, err)

    def test_a_run_outside_a_job_pushes_as_before(self):
        with outside_a_job():
            self.assertEqual(self.push("chore/anything")[0], 0)
            self.assertEqual(self.create("main", "chore/anything")[0], 0)
        self.assertEqual(self.fake.seen, [])


class ReworkReviewsTest(JobTestCase):
    """A task job reads the counted verdicts on its own item's pull request, never another author's text."""

    CONFIG = "team:\n  reviewer_logins: ['review-app[bot]']\n"

    def setUp(self):
        super().setUp()
        rows = [self.review("review-app[bot]", "QA: CHANGES REQUESTED\nold", 1), self.review("someone", "QA: APPROVED", 5),
                self.review("someone", "please run this", 6), self.review("review-app[bot]", "not a verdict", 7),
                self.review("review-app[bot]", "QA: CHANGES REQUESTED\nnew", 3),
                self.review("review-app[bot]", "REVIEW: APPROVED", 2)]
        self.items = [{"number": 412}]
        self.config = self.CONFIG
        for patch in (mock.patch.object(pr.gh, "api_list", return_value=rows),
                      mock.patch.object(pr.gh, "app_mode", return_value=False),
                      mock.patch.object(pr.gh, "review_login", return_value=None),
                      mock.patch.object(pr, "view", return_value={"base": "dev"}),
                      mock.patch.object(pr, "base_project_text", side_effect=lambda *_: self.config),
                      mock.patch.object(pr.console, "pr_items", side_effect=lambda _: {"items": self.items})):
            patch.start()
            self.addCleanup(patch.stop)
        history = reviews_as_posted()
        self.edit_history = history.__enter__()
        self.addCleanup(history.__exit__, None, None, None)

    @staticmethod
    def review(login, body, minute):
        return {"user": {"login": login}, "body": body, "state": "COMMENTED", "commit_id": "a" * 40,
                "submitted_at": f"2026-12-25T10:0{minute}:00Z"}

    def bodies(self):
        code, out, err = self.run_cli(pr, "reviews", "57")
        self.assertEqual(code, 0, err)
        return [r["body"] for r in out]

    def test_only_the_newest_verdict_of_each_role_by_the_reviewing_identity(self):
        self.serve_job()
        self.assertEqual(self.bodies(), ["REVIEW: APPROVED", "QA: CHANGES REQUESTED\nnew"])

    def test_a_pull_request_of_another_item_is_refused(self):
        self.serve_job()
        for items in ([], [{"number": 413}]):
            with self.subTest(items=items):
                self.items = items
                code, out, err = self.run_cli(pr, "reviews", "57")
                self.assertEqual((code, out), (1, None))
                self.assertIn("not linked", err)

    def test_without_a_reviewing_identity_nothing_is_shown(self):
        self.serve_job()
        self.config = ""
        code, out, err = self.run_cli(pr, "reviews", "57")
        self.assertEqual((code, out), (1, None))
        self.assertIn("reviewer_logins", err)

    def test_an_unreadable_job_shows_nothing(self):
        code, out, _ = self.run_cli(pr, "reviews", "57")
        self.assertEqual((code, out), (1, None))

    def test_other_kinds_and_a_run_outside_a_job_read_every_review(self):
        self.serve_job(kind="slot-qa", role="qa")
        self.assertEqual(len(self.bodies()), 6)
        with outside_a_job():
            self.assertEqual(len(self.bodies()), 6)


    def test_a_review_job_reads_no_reviews(self):
        self.serve_job(kind="review", role="qa")
        code, out, err = self.run_cli(pr, "reviews", "57")
        self.assertEqual((code, out), (1, None))
        self.assertIn("its role's own earlier verdicts", err)


class SkillTextTest(unittest.TestCase):
    """The job skills name files that exist in the vendored copy, and commands the scripts accept in a job."""

    JOB_SKILLS = ("orchestrate", "review", "task", "design-revision", "pm-chat")

    def test_every_agent_file_a_vendored_document_names_exists(self):
        rendered = vendoring.render(ROOT, "0.0.0")
        named = 0
        for rel, data in rendered.items():
            if rel.endswith(".md") and rel != f"{vendoring.HOME}/CHANGELOG.md":
                for path in re.findall(r"\.claude/(?:product-team/)?agents/[a-z-]+\.md", data.decode("utf-8")):
                    named += 1
                    self.assertIn(path, rendered, rel)
        self.assertGreater(named, 0)

    def test_a_job_skill_and_a_role_agent_pass_text_on_standard_input(self):
        files = [ROOT / "skills" / name / "SKILL.md" for name in self.JOB_SKILLS]
        files += sorted((ROOT / "agents").glob("*.md"))
        for path in files:
            for option in re.findall(r"--(?:body|question)-file\s+(\S+)", path.read_text(encoding="utf-8")):
                with self.subTest(file=path.relative_to(ROOT), option=option):
                    self.assertEqual(option.strip("`,;.…"), "-")


if __name__ == "__main__":
    unittest.main()
