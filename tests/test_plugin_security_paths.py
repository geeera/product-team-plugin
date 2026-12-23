"""The plugin's own repository marks the review gate and the identities it trusts as security paths (#66)."""
try:
    from . import _isolation  # noqa: F401
    from .test_pr import pr
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    from test_pr import pr
import unittest
from pathlib import Path
from unittest import mock

from ptlib import project

CONFIG = (Path(__file__).resolve().parents[1] / project.PROJECT_FILE).read_text(encoding="utf-8")


class PluginSecurityPathsTest(unittest.TestCase):
    def check(self, *paths):
        """`pr security-check` with this repository's project.yml as the base branch, on an unlabelled link."""
        with mock.patch.object(pr, "linked_labels", return_value=(["type:chore"], [])):
            return pr.security_check("geeera/product-team-plugin", 66, paths=list(paths), config=CONFIG)

    def test_the_gate_and_identity_helpers_require_security_by_path(self):
        for path in ("scripts/pr", "scripts/ptlib/review.py", "scripts/ptlib/lightgate.py",
                     "scripts/ptlib/provenance.py", "scripts/ptlib/gh.py",
                     "scripts/ptlib/ghapp.py", "scripts/ptlib/project.py", "scripts/ptlib/teamconfig.py",
                     "scripts/ptlib/console.py", "scripts/ptlib/checks.py", "scripts/ptlib/transport.py",
                     "scripts/vendor", "scripts/ptlib/vendoring.py", "reference/qa-checklists.md"):
            with self.subTest(path=path):
                self.assertEqual(self.check(path), [f"project security path ({path}): {path}"])

    def test_the_security_reviewers_instructions_are_a_built_in_sensitive_path(self):
        self.assertEqual(self.check("agents/security.md"), ["sensitive path: agents/security.md"])

    def test_other_scripts_and_docs_do_not(self):
        self.assertEqual(self.check("scripts/ptlib/demo.py", "scripts/backlog", "reference/workflow.md",
                                    "tests/test_pr.py"), [])

    def test_the_file_changes_nothing_else(self):
        # Only the gate reads it here: the tracker and the review policy stay the defaults of a repo without one.
        self.assertEqual(project.tracker_from_text(CONFIG), project.tracker_from_text(""))
        self.assertEqual(project.review_policy_from_text(CONFIG), project.review_policy_from_text(""))


if __name__ == "__main__":
    unittest.main()
