"""project.agent_models: the pinned model of each project agent, for the picker's Fable guard (#80)."""
from __future__ import annotations

try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from ptlib import project  # noqa: E402


class AgentModelFromTextTest(unittest.TestCase):
    def test_reads_the_model_line(self):
        text = "---\nname: flutter-dev\nmodel: claude-fable-5-1\ntools: Read\n---\nbody\n"
        self.assertEqual(project.agent_model_from_text(text), "claude-fable-5-1")

    def test_quoted_and_commented_values(self):
        self.assertEqual(project.agent_model_from_text('---\nmodel: "opus"  # pinned\n---\n'), "opus")

    def test_crlf_and_single_quotes(self):
        self.assertEqual(project.agent_model_from_text("---\r\nmodel: 'claude-opus-5-5'\r\n---\r\n"), "claude-opus-5-5")

    def test_values_the_picker_cannot_trust(self):
        for text in ("---\nname: x\n---\nmodel: fable\n", "model: fable\n", "", "---\nmodel:\n---\n",
                     "---\nmodel: inherit\n---\n", "---\nmodel: >-\n  claude-fable-5-1\n---\n",
                     "---\nmodel: |\n  fable\n---\n", "---\nmodel: *pinned\n---\n",
                     "---\nmodel: opus\nmodel: claude-fable-5-1\n---\n", "---\nmodel: opus\n",
                     "---\nmodel: \"claude fable\"\n---\n", "---\nmodel: [fable]\n---\n"):
            with self.subTest(text=text):
                self.assertIsNone(project.agent_model_from_text(text))


class AgentModelsTest(unittest.TestCase):
    def test_maps_each_agent_file(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "flutter-dev.md").write_text("---\nmodel: claude-fable-5-1\n---\n", encoding="utf-8")
            Path(d, "ios-dev.md").write_text("---\nname: ios-dev\n---\n", encoding="utf-8")
            Path(d, "notes.txt").write_text("model: x\n", encoding="utf-8")
            Path(d, "broken.md").write_bytes(b"\xff\xfe---")
            self.assertEqual(project.agent_models(d),
                             {"flutter-dev": "claude-fable-5-1", "ios-dev": None, "broken": None})

    def test_symlinks_and_oversized_files_are_not_read(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d, "real.txt")
            target.write_text("---\nmodel: claude-opus-5-5\n---\n", encoding="utf-8")
            os.symlink(target, Path(d, "linked-dev.md"))
            Path(d, "big-dev.md").write_text("---\nmodel: claude-opus-5-5\n---\n" + "x" * (64 * 1024), encoding="utf-8")
            self.assertEqual(project.agent_models(d), {"linked-dev": None, "big-dev": None})

    def test_missing_directory(self):
        self.assertIsNone(project.agent_models(os.path.join(tempfile.gettempdir(), "no-such-agents-dir-80")))


if __name__ == "__main__":
    unittest.main()
