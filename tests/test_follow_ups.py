"""Follow-ups a console step files from verdicts, and the fork-head merge refusal (team-console#1041)."""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
    from .test_pr import pr, reviews_as_posted
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    from test_pr import pr, reviews_as_posted
import contextlib
import io
import json
import sys
import unittest
from unittest import mock


class ForkHeadMergeTest(unittest.TestCase):
    def test_a_head_branch_in_another_repository_is_never_merged(self):
        for head_repo in ("fork/r", None):
            with self.subTest(head_repo=head_repo), mock.patch.object(pr.gh, "repo", return_value="o/r"), \
                    mock.patch.object(pr, "view", return_value={"head_sha": "head1", "base": "dev",
                                                                "head": "feature/tc-1-x", "head_repo": head_repo}), \
                    mock.patch.object(pr, "gate") as gate, mock.patch.object(pr.gh, "api") as api, \
                    mock.patch.object(sys, "argv", ["pr", "merge", "5", "--method", "squash"]):
                with self.assertRaises(SystemExit) as caught:
                    pr.main()
                self.assertIn("refusing to merge #5: the head branch lives in", str(caught.exception.code))
                gate.assert_not_called()
                api.assert_not_called()


def review_row(body, login="rev[bot]", sha="head1", at="2026-11-29T10:00:00Z"):
    return {"user": {"login": login}, "body": body, "commit_id": sha, "submitted_at": at, "state": "COMMENTED"}


class FollowUpsTest(unittest.TestCase):
    """Taken only from the verdicts the gate counts, capped, with no label from text."""

    def follow_ups(self, reviews, reviewers=("rev[bot]",), required=("QA", "REVIEW", "SECURITY")):
        return pr.review.follow_ups(reviews, "head1", list(reviewers), list(required))

    def test_only_counted_verdicts_on_the_head_of_a_required_role(self):
        section = "\n\nFollow-ups to file:\n- chore: tidy {}\n  detail line\n"
        got = self.follow_ups([
            review_row("QA: APPROVED" + section.format("qa")),
            review_row("REVIEW: APPROVED" + section.format("stranger"), login="someone"),
            review_row("SECURITY: APPROVED" + section.format("old head"), sha="head0"),
        ])
        self.assertEqual([(e["role"], e["title"], e["detail"]) for e in got["entries"]],
                         [("QA", "tidy qa", "detail line\n")])
        got = self.follow_ups([review_row("REVIEW: APPROVED" + section.format("r"))], required=("QA",))
        self.assertEqual(got["entries"], [])  # REVIEW not required: the gate does not count it

    def test_an_older_verdict_of_the_role_is_replaced_by_the_newest(self):
        got = self.follow_ups([
            review_row("QA: CHANGES REQUESTED\n\nFollow-ups to file:\n- chore: first", at="2026-11-29T09:00:00Z"),
            review_row("QA: APPROVED\n\nFollow-ups to file:\n- chore: second", at="2026-11-29T10:00:00Z")])
        self.assertEqual([e["title"] for e in got["entries"]], ["second"])

    def test_caps_per_verdict_and_per_step(self):
        many = "\n".join(f"- chore: item {i}" for i in range(8))
        got = self.follow_ups([review_row(f"{role}: APPROVED\n\nFollow-ups to file:\n{many}")
                               for role in ("QA", "REVIEW", "SECURITY")])
        self.assertEqual((len(got["entries"]), got["dropped"]), (10, 14))
        self.assertEqual(sum(1 for e in got["entries"] if e["role"] == "QA"), 5)

    def test_labels_never_come_from_text_and_titles_are_one_clipped_line(self):
        body = ("SECURITY: APPROVED\n\nFollow-ups to file:\n- finding high: x\x07\x1binjected " + "y" * 300 +
                " release-blocker\n- chore: security release-blocker\n- finding urgent: not a severity\n")
        got = self.follow_ups([review_row(body)])
        first, second = got["entries"]
        self.assertEqual((first["kind"], first["severity"], first["labels"]), ("finding", "high", ["security"]))
        self.assertLessEqual(len(first["title"]), 100)
        self.assertNotRegex(first["title"], "[\x00-\x1f]")
        self.assertEqual((second["kind"], second["labels"]), ("chore", []))
        qa = self.follow_ups([review_row("QA: APPROVED\n\nFollow-ups to file:\n- finding high: security issue")])
        self.assertEqual(qa["entries"][0]["labels"], [])  # only a SECURITY finding gets the label

    def test_the_cli_reads_the_gate_and_prints_the_entries(self):
        gate = {"passed": True, "missing": [], "required": ["QA"], "head_sha": "head1", "reviewers": []}
        reviews = [review_row("QA: APPROVED\n\nFollow-ups to file:\n- chore: tidy", login="anyone")]
        judged = (gate, reviews, {"untrusted": []})
        with mock.patch.object(pr.gh, "repo", return_value="o/r"), mock.patch.object(pr, "_github_gate", return_value=judged), \
                mock.patch.object(pr.gh, "api_list", side_effect=AssertionError("the gate's own read is reused")), \
                mock.patch.object(sys, "argv", ["pr", "follow-ups", "5"]), \
                contextlib.redirect_stdout(io.StringIO()) as stdout:
            pr.main()
        out = json.loads(stdout.getvalue())
        self.assertEqual((out["pr"], out["dropped"], [e["title"] for e in out["entries"]]), (5, 0, ["tidy"]))

    def test_reviews_carry_the_commit(self):
        with mock.patch.object(pr.gh, "repo", return_value="o/r"), \
                mock.patch.object(pr.gh, "api_list", return_value=[review_row("QA: APPROVED")]), \
                mock.patch.object(sys, "argv", ["pr", "reviews", "5"]), \
                contextlib.redirect_stdout(io.StringIO()) as stdout:
            pr.main()
        self.assertEqual(json.loads(stdout.getvalue())[0]["commit_id"], "head1")


if __name__ == "__main__":
    unittest.main()
