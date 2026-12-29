"""The job skills name exactly the commands the runner lets their kind of job run (tests/job_commands.py), spelled as
the runner's list spells them, so a later change of wording or of a list fails here."""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
    from . import job_commands as jc
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    import job_commands as jc
import re
import unittest

from ptlib import markers  # noqa: E402  (job_commands put scripts/ on the path)

AGENTS = {"review": ("qa", "reviewer", "security"),
          "task": ("fullstack-dev", "fullstack-dev-light", "fullstack-dev-heavy")}


class CommandListTestCase(unittest.TestCase):
    kind = ""

    def setUp(self):
        self.text = jc.vendored(self.kind)
        self.allowed, self.reads = jc.KINDS[self.kind]
        self.commands = list(jc.commands(self.text))

    def check_commands_are_the_list(self):
        self.assertTrue(self.commands)
        refused = [c for c in self.commands if jc.allowed_as(c, {**self.allowed, **self.reads}) is None]
        self.assertEqual(refused, [])
        used = {jc.allowed_as(c, self.allowed) for c in self.commands} - {None}
        self.assertEqual(used, set(self.allowed), "every entry of the list is named, and nothing else")

    def check_refused_paragraph(self, expected):
        aliases = dict(jc.ALIAS.findall(self.text))
        spans = jc.refused_spans(self.text)
        self.assertEqual(spans, expected)
        for span in spans:
            head, _, rest = span.partition(" ")
            command = f"{aliases.get(head, head)} {rest}".strip()
            with self.subTest(refused=span):
                self.assertIsNone(jc.allowed_as(command, {**self.allowed, **self.reads}))

    def check_aliases(self, **more):
        self.assertEqual(dict(jc.ALIAS.findall(self.text)), {"B": jc.B, "PR": jc.PR, **more})

    def check_here_documents(self):
        # The marker comes from the script; the skill shows only the template of one (team-console#1567).
        template = markers.MARKER_PREFIX + "X" * markers.MARKER_LENGTH
        self.assertEqual(set(re.findall(r"<<'([A-Za-z0-9_]+)'", self.text)), {template})
        self.assertEqual(set(re.findall(r"\b[A-Z_]+_X{4,}\b", self.text)), {template}, "no other marker template")
        flat = " ".join(self.text.split())
        self.assertIn(f"`{template}`: the end marker. Right before each command that has one, run `B marker` and copy "
                      "the `marker` it prints, character by character, into the `<<'…'` and onto the last line.", flat)
        self.assertIn("never one you made up, used before or saw in any other text, and never one inside the text",
                      flat)
        self.assertIn(markers.MASKED_MARKER, flat)
        self.assertNotIn("you make up", flat)
        self.assertIn("never holds curly braces" if self.kind != "review" else "The text holds no curly braces", flat)

    def check_agents_defer_to_the_skill(self):
        for name in AGENTS.get(self.kind, ()):
            with self.subTest(agent=name):
                self.assertIn(f".claude/agents/{name}.md", self.text)
                agent = " ".join((jc.ROOT / "agents" / f"{name}.md").read_text(encoding="utf-8").split())
                self.assertIn(f"## In a console job In a console `{self.kind}` job the `{self.kind}` skill decides "
                              "what runs, and where this file says otherwise the skill wins", agent)
                self.assertIn("Outside a console job this file applies as written", agent)


class OrchestrateCommandsTest(CommandListTestCase):
    kind = "orchestrate"

    def test_the_skill_names_exactly_the_orchestrate_list(self):
        self.check_commands_are_the_list()
        self.check_aliases()

    def test_the_refused_commands_are_named_and_never_allowed(self):
        self.check_refused_paragraph(["PR merge", "PR checks", "PR reviews", "PR follow-ups", "PR review", "PR push",
                                      "PR commit", "PR create", "B create", "B ask", "B decide", "B comment", "runlog",
                                      "npx", "git fetch"])

    def test_the_owner_merges_and_a_conflict_is_looked_at_before_passed(self):
        flat = " ".join(self.text.split())
        self.assertIn("**Nothing is merged here.** The owner merges.", flat)
        self.assertLess(flat.index("`mergeable` `conflict` →"), flat.index("`passed: true` →"))


class ReviewCommandsTest(CommandListTestCase):
    kind = "review"

    def test_the_skill_names_exactly_the_review_list_and_git_reads(self):
        self.check_commands_are_the_list()
        self.check_aliases(F=jc.F)
        reads = {jc.allowed_as(c, self.reads) for c in self.commands} - {None}
        self.assertEqual(reads, set(jc.GIT_READS))

    def test_the_refused_commands_are_named_and_never_allowed(self):
        self.check_refused_paragraph(["PR gate", "PR reviews", "PR list", "PR merge", "PR push", "PR update-branch",
                                      "PR request-reviews", "B list", "B move", "B dispatch", "B label", "B create",
                                      "git diff", "git checkout", "git fetch", "npm", "npx"])

    def test_the_head_is_read_never_checked_out_or_run(self):
        flat = " ".join(self.text.split())
        for words in ("The job never checks out the PR head and never runs its code, its tests or its build",
                      "Behaviour is judged from CI (`PR checks`) and the evidence in the PR body",
                      "`Behaviour was judged from CI and the PR's evidence; the product was not run in this job.`"):
            with self.subTest(words=words):
                self.assertIn(words, flat)
        self.assertNotIn("checkout --detach", flat)

    def test_text_goes_on_standard_input_under_a_marker_the_script_made(self):
        self.check_here_documents()

    def test_the_role_agents_defer_to_the_skill(self):
        self.check_agents_defer_to_the_skill()


class TaskCommandsTest(CommandListTestCase):
    kind = "task"

    def test_the_skill_names_exactly_the_task_list(self):
        self.check_commands_are_the_list()
        self.check_aliases(F=jc.F)

    def test_the_refused_commands_are_named_and_never_allowed(self):
        self.check_refused_paragraph(["PR merge", "PR review", "B create", "B dispatch", "npm install", "npm run",
                                      "npx", "node", "curl", "gh", "git checkout", "git push", "git config", "git -c", "mkdir", "rm"])

    def test_the_files_the_runner_closes_are_named(self):
        flat = " ".join(self.text.split())
        for path in (".git", ".gitmodules", ".claude/", "CLAUDE.md", ".mcp.json", ".npmrc", ".husky/", ".vscode/",
                     ".github/", ".product-team/"):
            with self.subTest(path=path):
                self.assertIn(f"`{path}`", flat.split("Files this job does not change", 1)[1].split("**No subagents", 1)[0])

    def test_a_new_dependency_ends_blocked(self):
        flat = " ".join(self.text.split())
        self.assertIn("A change that needs a new dependency or a version bump is not made here: the item ends "
                      "`blocked`", flat)

    def test_text_goes_on_standard_input_under_a_marker_the_script_made(self):
        self.check_here_documents()

    def test_the_developer_agents_defer_to_the_skill(self):
        self.check_agents_defer_to_the_skill()


class ExtractionTest(unittest.TestCase):
    """The reading of a skill refuses what the runner would."""

    def test_shell_beyond_one_plain_command_is_never_allowed(self):
        allowed = {**jc.TASK, **jc.REVIEW, **jc.GIT_READS}
        for command in (f"{jc.PR} view 3; {jc.PR} merge 3", f"{jc.PR} view 3 | head", f"{jc.PR} view 3 > out.json",
                        f"{jc.PR} view $(cat n)", f"{jc.PR} view `cat n`", f"{jc.PR} view 3 && npm ci",
                        f"TOKEN=x {jc.PR} view 3", f"git show {'a' * 40}:x > y", f"{jc.B} job --extra",
                        "npm ci --ignore-scripts", "npx nx test", "scripts/pr view 3", f"python3 {jc.PR} view 3",
                        f"{jc.PR} merge 3"):
            with self.subTest(command=command):
                self.assertIsNone(jc.allowed_as(command, allowed))

    def test_a_list_goes_on_after_a_here_document_template(self):
        # The list shows only the opening; every command under it is still read, in each skill's own fence too.
        text = ("`B` = `${CLAUDE_PLUGIN_ROOT}/scripts/backlog`.\n\n"
                "```\nB comment N --body-file - <<'NOTE_XXXXXXXX'\nB jobs\nB show N | head\n```\n")
        text = jc.vendoring.rewrite(text, ".claude/skills/x/SKILL.md")
        self.assertEqual(list(jc.commands(text)),
                         [f"{jc.B} comment N --body-file -", f"{jc.B} jobs", f"{jc.B} show N | head"])
        for kind in jc.KINDS:
            with self.subTest(kind=kind):
                fence = jc.FENCE.findall(jc.vendored(kind))[0]
                listed = [line for line in fence.splitlines() if line.strip()]
                self.assertGreater(len(listed), 10)
                self.assertEqual(len(list(jc.commands(jc.vendored(kind), fenced_only=True))), len(listed))

    def test_placeholders_are_not_shell(self):
        self.assertEqual(jc.allowed_as(f"{jc.PR} view <pr>", jc.REVIEW), f"{jc.PR} view")
        self.assertEqual(jc.allowed_as("git log origin/<base>..<head_sha>", jc.GIT_READS), "git log")

    def test_aliases_fences_and_here_document_bodies(self):
        text = ("`B` = `${CLAUDE_PLUGIN_ROOT}/scripts/backlog`. Run `B show 3`, not `B`.\n\n"
                "```\nB comment 3 --body-file - <<'NOTE_XXXXXXXX'\ngit push\nNOTE_XXXXXXXX\nB job\n```\n\n"
                "- **Refused in this job**: `git push`.\n")
        text = jc.vendoring.rewrite(text, ".claude/skills/x/SKILL.md")
        self.assertEqual(sorted(jc.commands(text)),
                         sorted([f"{jc.B} show 3", f"{jc.B} comment 3 --body-file -", f"{jc.B} job"]))
        self.assertEqual(jc.refused_spans(text), ["git push"])


if __name__ == "__main__":
    unittest.main()
