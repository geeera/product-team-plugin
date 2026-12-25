"""The console gate's golden fixtures, replayed here (team-console#1105).

`tests/contract/fixtures/gate/{review,pr-gate}.json` are byte copies of team-console's
`libs/worker/gate/fixtures` at `tests/contract/console.lock` (CI diffs them). team-console produced them from this
plugin (`generate.py`, #1103) and golden-tests its TypeScript port (`@worker/gate`) against them. This test replays
the same inputs against the plugin's own `ptlib/review.py`, `ptlib/project.py`, `ptlib/teamconfig.py` and `pr gate`:
when a change here makes the plugin and the console's port part, it fails, and the fixtures are regenerated on the
console's side and re-vendored with a lock bump.
"""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
    from .test_console_reads import load
    from .test_pr import reviews_as_posted
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    from test_console_reads import load
    from test_pr import reviews_as_posted
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from ptlib import console, project, review, teamconfig

pr = load("pr")
GATE_FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures" / "gate"
REVIEW = json.loads((GATE_FIXTURES / "review.json").read_text(encoding="utf-8"))
PR_GATE = json.loads((GATE_FIXTURES / "pr-gate.json").read_text(encoding="utf-8"))


def as_json(value):
    """What the fixture holds for `value`: tuples become lists, as the generator's json.dump made them."""
    return json.loads(json.dumps(value))


def outcome(fn, *args, **kwargs):
    try:
        return {"result": as_json(fn(*args, **kwargs))}
    except ValueError as exc:
        return {"error": str(exc)}


def paths_of(value):
    """The generator writes a long path list as `{"runs": [[path, count], …]}`."""
    if isinstance(value, dict):
        return [path for path, count in value["runs"] for _ in range(count)]
    return list(value)


def expected_outcome(entry):
    return {k: entry[k] for k in ("result", "error") if k in entry}


class ReviewParityTest(unittest.TestCase):
    """`ptlib/review.py` and its helpers against `review.json`, one subtest per recorded case."""

    def test_fixtures_name_the_plugin_they_came_from(self):
        for doc in (REVIEW, PR_GATE):
            self.assertEqual(doc["source"]["repo"], "geeera/product-team-plugin")
            self.assertRegex(doc["source"]["commit"], r"^[0-9a-f]{40}$")

    def test_security_reasons(self):
        for case in REVIEW["security_reasons"]:
            with self.subTest(paths=case["paths"][:2], labels=case["labels"], globs=case["security_paths"]):
                self.assertEqual(outcome(review.security_reasons, case["paths"], case["labels"],
                                         case["security_paths"]), expected_outcome(case))

    def test_glob_regex(self):
        for case in REVIEW["glob_regex"]:
            with self.subTest(pattern=case["pattern"], path=case["path"], what=case["what"]):
                args = (case["pattern"], case["what"]) if case["what"] else (case["pattern"],)
                self.assertEqual(outcome(lambda: bool(review.glob_regex(*args).match(case["path"]))),
                                 expected_outcome(case))

    def test_code_changes_and_constants(self):
        self.assertEqual(REVIEW["default_code_paths"], list(project.DEFAULT_CODE_PATHS))
        self.assertEqual(REVIEW["pr_files_limit"], review.PR_FILES_LIMIT)
        for case in REVIEW["code_changes"]:
            with self.subTest(paths=case["paths"][:2], code_paths=case["code_paths"][:2]):
                self.assertEqual(outcome(review.code_changes, case["paths"], case["code_paths"]),
                                 expected_outcome(case))

    def test_required_verdicts(self):
        for case in REVIEW["required_verdicts"]:
            paths = paths_of(case["paths"])
            with self.subTest(policy=case["policy"], paths=paths[:2], security=case["security"]):
                try:
                    roles, why = review.required_verdicts(case["policy"], paths, case["security"])
                    actual = {"result": as_json({"roles": roles, "why": why})}
                except ValueError as exc:
                    actual = {"error": str(exc)}
                self.assertEqual(actual, expected_outcome(case))

    def test_policy_from_gates(self):
        for case in REVIEW["policy_from_gates"]:
            with self.subTest(revision=case["revision"]):
                try:
                    actual = {"result": as_json(teamconfig.review_policy({"revision": case["revision"],
                                                                          "gates": case["gates"]}))}
                except teamconfig.TeamConfigInvalid as exc:
                    actual = {"error": {"field": exc.field, "detail": exc.detail, "message": str(exc)}}
                self.assertEqual(actual, expected_outcome(case))

    def test_verdict(self):
        for case in REVIEW["verdict"]:
            with self.subTest(line=case["line"]):
                found = review.verdict(case["line"])
                self.assertEqual(list(found) if found else None, case["result"])

    def test_gate_and_latest_verdicts(self):
        for number, case in enumerate(REVIEW["gate"]):
            with self.subTest(case=number):
                self.assertEqual(as_json(review.gate(case["reviews"], case["head_sha"], case["security_required"],
                                                     case["reviewers"], case["roles"])), case["result"])
                self.assertEqual(as_json(review.latest_verdicts(case["reviews"], case["head_sha"],
                                                                case["reviewers"])), case["latest"])

    def test_ci_only_allowed(self):
        for case in REVIEW["ci_only_allowed"]:
            with self.subTest(head=case["head"], base=case["base"]):
                self.assertEqual(review.ci_only_allowed(case["head"], case["base"], case["files"]), case["result"])

    def test_security_paths_from_text(self):
        for case in REVIEW["security_paths_from_text"]:
            with self.subTest(text=case["text"]):
                self.assertEqual(outcome(project.security_paths_from_text, case["text"]), expected_outcome(case))

    def test_item_references(self):
        for case in REVIEW["item_refs"]:
            with self.subTest(head=case["head"], title=case["title"]):
                self.assertEqual(as_json(review.item_refs(case["head"], case["title"], case["body"],
                                                          branch_only=case["branch_only"])), case["result"])
        for case in REVIEW["names_item"]:
            with self.subTest(refs=case["refs"], key=case["key"]):
                self.assertEqual(review.names_item(case["refs"], case["key"]), case["result"])
        for case in REVIEW["item_ref"]:
            with self.subTest(raw=case["raw"]):
                self.assertEqual(review.item_ref(case["raw"]), case["result"])


class PrGateParityTest(unittest.TestCase):
    """`pr gate` inside a console job, GitHub and the console stubbed exactly as the generator stubs them, against
    `pr-gate.json`: the keys the console's GateDto shares must hold the recorded values. The console gate itself is
    the shadow here (`gate_source: github`), answering what the fixture recorded, so every case must also agree.

    The fixture's reviews carry no ids and no edit history (they were recorded before the gate read one): here each
    gets the id REST always gives it and GraphQL reports every review unedited, which must change nothing."""

    def run_case(self, case, shadow, history=None):
        given = case["input"]
        view = {"revision": given["revision"], "gates": given["gates"]}
        info = {"number": given["number"], "base": given["base"], "head": "feature/tc-412-x",
                "head_sha": given["head_sha"], "head_repo": "geeera/fixture-product"}
        items = {"provider": "github", "repo": "geeera/fixture-product", "items": given["items"]}
        stderr = io.StringIO()
        with mock.patch.object(pr, "view", return_value=info), \
                mock.patch.object(pr, "base_project_text", return_value=given["base_yml"]), \
                mock.patch.object(pr, "changed_files", return_value=paths_of(given["files"])), \
                mock.patch.object(pr, "ci", return_value=dict(given["ci"])), \
                mock.patch.object(pr.gh, "api", return_value={"labels": []}), \
                mock.patch.object(pr.gh, "api_list", return_value=list(given["reviews"])), \
                mock.patch.object(pr.gh, "app_mode", return_value=False), \
                mock.patch.object(pr.gh, "review_login", return_value="acme-review[bot]"), \
                mock.patch.object(pr.gh, "acts_as_owner", return_value=False), \
                mock.patch.object(console, "pr_items", return_value=items), \
                mock.patch.object(console, "pr_gate", **shadow), \
                mock.patch.object(console, "post_notice") as notice, \
                mock.patch.object(teamconfig, "in_job", return_value=True), \
                mock.patch.object(teamconfig, "load", return_value=view), \
                mock.patch.object(teamconfig, "drift", return_value=[]), \
                mock.patch.object(teamconfig, "summary", return_value={}), \
                reviews_as_posted(**(history or {})), \
                contextlib.redirect_stderr(stderr):
            result = pr.gate("geeera/fixture-product", given["number"])
        return result, notice, stderr.getvalue()

    def test_every_scenario_matches_the_console_port(self):
        self.assertEqual(len(PR_GATE["cases"]), 14)
        for case in PR_GATE["cases"]:
            expected = case["output"]
            shadows = {
                "agreeing shadow": {"return_value": dict(expected, source="console", gate_source="github")},
                "not cut over": {"side_effect": console.ConsoleError("d", status=409, type=console.NOT_CUT_OVER)},
            }
            for name, shadow in shadows.items():
                with self.subTest(scenario=case["name"], shadow=name):
                    result, notice, err = self.run_case(case, shadow)
                    self.assertEqual({k: result[k] for k in PR_GATE["keys"] if k in result}, expected)
                    if "head_sha" not in expected:  # the GitHub-era gate refused to judge: nothing to compare
                        self.assertFalse(result["passed"])
                        self.assertNotIn("gate_shadow", result)
                        notice.assert_not_called()
                    elif name == "agreeing shadow":
                        self.assertEqual(result["gate_shadow"], "agree")
                        self.assertIn("gate-shadow: agree", err)
                        notice.assert_called_once()
                    else:
                        self.assertEqual(result["gate_shadow"], "unavailable(tracker-not-cut-over)")
                        notice.assert_not_called()

    def test_no_scenario_passes_when_its_reviews_cannot_be_checked_as_posted(self):
        """The same scenarios, GraphQL failing, or every review edited after it was posted: no verdict counts."""
        shadow = {"side_effect": console.ConsoleError("d", status=409, type=console.NOT_CUT_OVER)}
        histories = {"graphql unavailable": {"unavailable": pr.gh.GraphqlUnavailable("GraphQL is unavailable")},
                     "every review edited": None}
        for case in PR_GATE["cases"]:
            expected, given = case["output"], case["input"]
            if "head_sha" not in expected or not given["reviews"]:
                continue  # refused to judge, or nothing to check: the recorded outcome holds as it is
            histories["every review edited"] = {"edited": [r["body"] for r in given["reviews"]]}
            for name, history in histories.items():
                with self.subTest(scenario=case["name"], history=name):
                    result, _, _ = self.run_case(case, shadow, history)
                    self.assertFalse(result["passed"])
                    self.assertEqual(result["required"], expected["required"])
                    self.assertEqual(result["verdicts"], {})
                    for role in expected["required"]:
                        self.assertTrue(any(m.startswith(f"{role}: no verdict that can be checked as posted")
                                            for m in result["missing"]), result["missing"])


if __name__ == "__main__":
    unittest.main()
