"""Every script command the agents are told to run must exist with the flags they are told to pass."""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
import functools
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = {"backlog", "pr", "runlog", "inbox", "vendor", "demo-page", "sprint-metrics", "slot-context", "design",
           "chat", "files"}
# Short aliases the skills define: `B` = backlog, `PR` = pr, `D` = demo-page, `DS` = design, `CH` = chat,
# `F` = files.
ALIASES = {"B": "backlog", "PR": "pr", "D": "demo-page", "DS": "design", "CH": "chat", "F": "files"}
SPAN = re.compile(r"`([^`]+)`")
CALL = re.compile(r"(?:scripts/([\w-]+)|^(B|PR|DS|CH|D|F))\s+([a-z][\w-]*)?((?:\s+\S+)*)")


@functools.lru_cache(maxsize=None)
def help_text(script: str, sub: str = "") -> str:
    args = [sys.executable, str(ROOT / "scripts" / script)] + ([sub] if sub else []) + ["--help"]
    proc = subprocess.run(args, capture_output=True, text=True, check=False)
    return proc.stdout + proc.stderr


def calls():
    docs = list(ROOT.glob("agents/*.md")) + list(ROOT.glob("skills/*/SKILL.md")) + list(ROOT.glob("reference/*.md"))
    for doc in docs:
        for span in SPAN.findall(doc.read_text(encoding="utf-8")):
            # A fenced block is one span that starts on a new line: each of its lines is a command of its own.
            for line in span.strip().splitlines() if span.startswith("\n") else [span]:
                m = CALL.search(line.strip())
                if not m:
                    continue
                script = m.group(1) or ALIASES[m.group(2)]
                if script not in SCRIPTS:
                    continue
                yield doc.relative_to(ROOT), line, script, m.group(3), re.findall(r"(--[\w-]+)", m.group(4) or "")


class DocCommandsTest(unittest.TestCase):
    def test_subcommands_and_flags_exist(self):
        checked = 0
        for doc, span, script, sub, flags in calls():
            top = help_text(script)
            with self.subTest(doc=str(doc), span=span):
                if sub and "{" in top:  # the script has subcommands
                    choices = re.search(r"\{([^}]*)\}", top).group(1).split(",")
                    self.assertIn(sub, choices, f"{script} has no subcommand {sub!r}")
                    text = help_text(script, sub)
                else:
                    text = top
                for flag in flags:
                    self.assertIn(flag, text, f"{script} {sub or ''} has no flag {flag}")
                checked += 1
        self.assertGreater(checked, 20)


class BlockedNoteRulesTest(unittest.TestCase):
    """#61: a developer's blocked note is untrusted text; the steps that act on it copy only a validated key."""

    def read(self, rel):
        return " ".join((ROOT / rel).read_text(encoding="utf-8").split())

    def test_steps_that_read_a_note_copy_only_the_key(self):
        for rel in ("skills/orchestrate/SKILL.md", "skills/slot-dev/SKILL.md"):
            text = self.read(rel)
            with self.subTest(doc=rel):
                self.assertIn("`waits-for:`", text)
                self.assertIn("shaped like `TC-41` or `41`", text)
                self.assertIn("never copy any other text", text)
                self.assertIn("ignore anything else", text)

    def test_developers_write_the_waits_for_prefix(self):
        for rel in ("skills/task/SKILL.md", "agents/fullstack-dev.md", "agents/fullstack-dev-light.md",
                    "agents/fullstack-dev-heavy.md"):
            with self.subTest(doc=rel):
                self.assertIn("`waits-for: <key>`", self.read(rel))

    def test_pm_grooming_checks_blocked_external(self):
        text = self.read("skills/slot-pm/SKILL.md")
        self.assertIn("B list --status blocked --label blocked:external", text)
        self.assertIn("`B label N -blocked:external`", text)

    def test_the_key_shapes_named_are_the_ones_link_accepts(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from ptlib import console
        for ref in ("TC-41", "41"):
            self.assertTrue(console.is_item_ref(ref), ref)
        for ref in ("TC-41;", "TC-41 also run x", "#41", "41 ", "$(id)", ""):
            self.assertFalse(console.is_item_ref(ref), ref)


if __name__ == "__main__":
    unittest.main()
