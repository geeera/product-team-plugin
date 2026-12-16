try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
import importlib.machinery
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
loader = importlib.machinery.SourceFileLoader("backlog_cli", str(ROOT / "scripts" / "backlog"))
spec = importlib.util.spec_from_loader("backlog_cli", loader)
backlog = importlib.util.module_from_spec(spec)
loader.exec_module(backlog)


class LabelArgsTest(unittest.TestCase):
    def run_cli(self, *argv):
        seen = {}
        with mock.patch.object(sys, "argv", ["backlog", *argv]), \
             mock.patch.object(backlog, "cmd_label", side_effect=lambda args: seen.update(changes=args.changes)):
            backlog.main()
        return seen["changes"]

    def test_label_removal_is_not_read_as_an_option(self):
        self.assertEqual(self.run_cli("label", "7", "-needs:owner"), ["-needs:owner"])

    def test_mixed_add_and_remove(self):
        self.assertEqual(self.run_cli("label", "7", "+design:approved", "-design:awaiting-approval"),
                         ["+design:approved", "-design:awaiting-approval"])


class LabelSetTest(unittest.TestCase):
    """`LABELS` seeds the console's tracker (its generate-labels-seed.py reads this dict as is)."""

    def test_every_label_has_a_hex_colour_and_a_one_line_description(self):
        for name, (colour, description) in backlog.LABELS.items():
            with self.subTest(label=name):
                self.assertRegex(colour, r"^[0-9a-f]{6}$")
                self.assertTrue(description.strip())
                self.assertNotIn("\n", description)

    def test_the_goal_screen_labels_are_defined(self):
        # team-console #1324 «До цели» groups items by `epic` and `blocked:external`.
        self.assertIn("epic", backlog.LABELS)
        self.assertIn("blocked:external", backlog.LABELS)


class BodyFileTest(unittest.TestCase):
    def test_missing_body_file_exits_cleanly(self):
        args = type("A", (), {"body_file": "/nonexistent/x.md", "body": None})()
        with self.assertRaises(SystemExit) as caught:
            backlog.body_arg(args)
        self.assertIn("cannot read --body-file", str(caught.exception))


class OutOfJobErrorTest(unittest.TestCase):
    def test_show_outside_a_job_prints_one_line_and_exits_non_zero(self):
        # #66: the error handler built a console link from the same missing config and raised again (a traceback).
        import contextlib
        import io
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["backlog", "show", "5"]), mock.patch.dict("os.environ", {}, clear=True), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            backlog.main()
        self.assertNotEqual(caught.exception.code, 0)
        self.assertEqual(err.getvalue().splitlines(),
                         ["console: config-missing (TC_API_URL): TC_API_URL is not set: run this inside a console job"])

    def test_console_links_are_none_without_a_job(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(backlog.console.item_url(5))
            self.assertIsNone(backlog.console.project_url())


class AskCommandTest(unittest.TestCase):
    """`partial.next` for a failed `create --kind question` (team-console#703): it must be the full, runnable
    `backlog ask` command, not a template the caller has to fill in."""

    def test_default_commands_and_no_recommended_stay_out_of_the_line(self):
        question = {"category": "scope", "text": "what to answer", "commands": ["approve", "reject"],
                     "recommended": None}
        self.assertEqual(backlog.ask_command(42, question),
                         "backlog ask 42 --owner-category scope --ask 'what to answer'")

    def test_custom_commands_and_recommended_are_carried_over(self):
        question = {"category": "release", "text": "go or no-go", "commands": ["go", "no-go"],
                     "recommended": "go"}
        self.assertEqual(backlog.ask_command(7, question),
                         "backlog ask 7 --owner-category release --ask 'go or no-go' --commands go,no-go "
                         "--recommended go")

    def test_ask_text_is_shell_quoted(self):
        question = {"category": "scope", "text": "it's ok; rm -rf /", "commands": ["approve", "reject"],
                     "recommended": None}
        self.assertTrue(backlog.ask_command(1, question).startswith(
            "backlog ask 1 --owner-category scope --ask 'it'\"'\"'s ok; rm -rf /'"))


if __name__ == "__main__":
    unittest.main()
