"""The gate counts a verdict only as it was posted: review edit history, read by GraphQL after the REST list.

A review of a counted reviewer that is no longer as it was posted (edited by anyone, its author too; no record; an
author the two reads disagree on) voids every verdict submitted up to and including it, of every role and commit.
A history that cannot be read voids them all.
"""
try:  # first: no test may read real credentials or run `gh auth token` (tests/_isolation.py)
    from . import _isolation  # noqa: F401
    from .test_pr import pr, review_node, reviews_as_posted, reviews_page
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    from test_pr import pr, review_node, reviews_as_posted, reviews_page
import contextlib
import io
import json
import sys
import unittest
from unittest import mock

from ptlib import gh, provenance, review

BOT, OTHER, HEAD = "acme-review[bot]", "outsider", "head1"


def row(rid, body, at="2026-12-25T10:00:00Z", login=BOT, sha=HEAD, state="COMMENTED"):
    return {"id": rid, "html_url": f"https://github.com/o/r/pull/5#pullrequestreview-{rid}", "body": body,
            "commit_id": sha, "submitted_at": at, "state": state, "user": {"login": login} if login else None}


def history(rows, edited=(), drop=(), extra=()):
    """review_edits as GitHub would answer for `rows`: ids in `edited` edited, in `drop` missing; `extra` nodes too."""
    nodes = [review_node(r, r["id"] in edited) for r in rows if r["id"] not in drop] + list(extra)
    with mock.patch.object(gh, "graphql", return_value=reviews_page(nodes)):
        return provenance.review_edits("o/r", 5)


def screen(rows, reviewers=(BOT,), **kwargs):
    return provenance.screen_reviews(rows, history(rows, **kwargs), reviewers)


def judge(rows, roles=("QA", "REVIEW"), reviewers=(BOT,), security=False, **kwargs):
    return review.gate(rows, HEAD, security, list(reviewers), roles, screen(rows, reviewers, **kwargs))


class ReviewEditsTest(unittest.TestCase):
    def test_reads_every_page_and_keys_records_by_the_rest_id_and_url(self):
        first, second = row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED")
        pages = [reviews_page([review_node(first)], has_next=True, cursor="c1"),
                 reviews_page([review_node(second, True)])]
        with mock.patch.object(gh, "graphql", side_effect=pages) as called:
            got = provenance.review_edits("o/r", 5)
        self.assertEqual([c.args[1]["after"] for c in called.call_args_list], [None, "c1"])
        self.assertIn("first: 100", called.call_args_list[0].args[0])
        self.assertFalse(provenance.review_record(got, first)["edited"])
        self.assertTrue(provenance.review_record(got, second)["edited"])
        self.assertEqual(provenance.review_record(got, first)["author"], BOT)  # `slug` → `slug[bot]`
        self.assertIs(provenance.review_record(got, {"html_url": first["html_url"]}), got["reviews"]["1"])

    def test_each_edit_mark_alone_is_an_edit(self):
        base = review_node(row(1, "QA: APPROVED"))
        for mark in ({"lastEditedAt": "2026-12-25T11:00:00Z"}, {"includesCreatedEdit": True},
                     {"userContentEdits": {"totalCount": 1}}, {"userContentEdits": None}):
            answer = reviews_page([dict(base, **mark)])
            with self.subTest(mark=mark), mock.patch.object(gh, "graphql", return_value=answer):
                self.assertTrue(provenance.review_edits("o/r", 5)["reviews"]["1"]["edited"])

    def test_a_server_without_full_database_ids_falls_back_to_url_keys(self):
        node = review_node(row(1, "QA: APPROVED"))
        node.pop("fullDatabaseId")
        answers = [gh.GhError("GraphQL: Field 'fullDatabaseId' doesn't exist on type 'PullRequestReview'"),
                   reviews_page([node])]
        with mock.patch.object(gh, "graphql", side_effect=answers) as called:
            got = provenance.review_edits("o/r", 5)
        self.assertNotIn("fullDatabaseId", called.call_args_list[1].args[0])
        self.assertIsNotNone(provenance.review_record(got, row(1, "QA: APPROVED")))

    def test_failures_are_errors_not_exceptions(self):
        for name, behaviour in (
                ("unavailable", {"side_effect": gh.GraphqlUnavailable("GraphQL is unavailable in this session")}),
                ("outage", {"side_effect": gh.GhError("POST graphql → HTTP 502")}),
                ("no pull request", {"return_value": {"repository": {"pullRequest": None}}}),
                ("next page without a cursor", {"return_value": reviews_page([], has_next=True)})):
            with self.subTest(name), mock.patch.object(gh, "graphql", **behaviour):
                self.assertTrue(provenance.review_edits("o/r", 5).get("error"))


class ScreenReviewsTest(unittest.TestCase):
    def test_unedited_reviews_are_trusted(self):
        rows = [row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED")]
        self.assertEqual(screen(rows), {"untrusted": []})

    def test_an_edit_by_anyone_its_author_included_makes_a_review_untrusted(self):
        rows = [row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED")]
        got = screen(rows, edited={2})["untrusted"]
        self.assertEqual([(u["id"], u["author"]) for u in got], [(2, BOT)])
        self.assertIn("edited after it was posted", got[0]["reason"])

    def test_a_review_without_a_record_or_with_another_author_is_untrusted(self):
        rows = [row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED")]
        self.assertEqual([u["id"] for u in screen(rows, drop={1})["untrusted"]], [1])
        mismatched = dict(review_node(rows[1]), author={"__typename": "User", "login": "someone"})
        got = provenance.screen_reviews(rows, history(rows, drop={2}, extra=[mismatched]), [BOT])["untrusted"]
        self.assertEqual([u["id"] for u in got], [2])
        self.assertIn("two authors", got[0]["reason"])
        no_id = dict(rows[0], id=None, html_url=None)
        self.assertEqual(len(provenance.screen_reviews([no_id], history(rows), [BOT])["untrusted"]), 1)

    def test_reviews_of_logins_that_do_not_count_are_ignored_even_when_edited(self):
        rows = [row(1, "QA: APPROVED"), row(2, "QA: CHANGES REQUESTED", login=OTHER)]
        self.assertEqual(screen(rows, edited={2}, drop=set()), {"untrusted": []})
        self.assertEqual(screen(rows, drop={2}), {"untrusted": []})

    def test_with_no_reviewer_configured_every_login_counts_a_deleted_account_too(self):
        rows = [row(1, "QA: APPROVED", login=OTHER), row(2, "QA: APPROVED", login=None)]
        self.assertEqual([u["id"] for u in screen(rows, reviewers=(), edited={1, 2})["untrusted"]], [1, 2])
        self.assertEqual(screen(rows, reviewers=()), {"untrusted": []})

    def test_pending_reviews_are_skipped_and_dismissed_ones_screened(self):
        rows = [row(1, "QA: APPROVED", state="PENDING"), row(2, "QA: APPROVED", state="DISMISSED")]
        self.assertEqual([u["id"] for u in screen(rows, edited={1, 2})["untrusted"]], [2])

    def test_an_edited_review_only_graphql_lists_counts_too(self):
        listed, later = row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED", at="2026-12-25T10:05:00Z")
        got = provenance.screen_reviews([listed], history([listed, later], edited={2}), [BOT])["untrusted"]
        self.assertEqual([(u["id"], u["at"]) for u in got], [(None, "2026-12-25T10:05:00Z")])
        self.assertEqual(provenance.screen_reviews([listed], history([listed, later]), [BOT]), {"untrusted": []})
        stranger = row(3, "QA: APPROVED", login=OTHER)
        self.assertEqual(provenance.screen_reviews([listed], history([listed, stranger], edited={3}), [BOT]),
                         {"untrusted": []})

    def test_no_history_is_an_error(self):
        rows = [row(1, "QA: APPROVED")]
        self.assertTrue(provenance.screen_reviews(rows, None, [BOT])["error"])
        self.assertEqual(provenance.screen_reviews(rows, {"error": "boom"}, [BOT]), {"error": "boom"})


class VoidingTest(unittest.TestCase):
    def test_an_untrusted_review_voids_every_role_and_commit_up_to_and_including_it(self):
        rows = [row(1, "QA: APPROVED", "2026-12-25T10:00:00Z"), row(2, "SECURITY: APPROVED", "2026-12-25T10:01:00Z"),
                row(3, "REVIEW: APPROVED", "2026-12-25T10:02:00Z", sha="old"),
                row(4, "REVIEW: APPROVED", "2026-12-25T10:03:00Z")]
        result = judge(rows, security=True, edited={3})
        self.assertFalse(result["passed"])
        self.assertEqual(result["verdicts"], {"REVIEW": {"verdict": "APPROVED", "current": True,
                                                         "at": "2026-12-25T10:03:00Z"}})
        self.assertEqual([m.split(":")[0] for m in result["missing"]], ["QA", "SECURITY"])
        self.assertIn("no verdict that can be checked as posted (review 3 by acme-review[bot]", result["missing"][0])
        self.assertTrue(result["missing"][0].endswith("post a new one"))
        self.assertEqual([u["id"] for u in result["unchecked_reviews"]["reviews"]], [3])

    def test_its_own_verdict_does_not_count_and_a_later_one_does(self):
        rows = [row(1, "QA: APPROVED", "2026-12-25T10:00:00Z"), row(2, "REVIEW: APPROVED", "2026-12-25T10:01:00Z")]
        self.assertEqual(judge(rows, edited={2})["verdicts"], {})
        rows.append(row(3, "QA: APPROVED", "2026-12-25T10:02:00Z"))
        rows.append(row(4, "REVIEW: APPROVED", "2026-12-25T10:03:00Z"))
        self.assertTrue(judge(rows, edited={2})["passed"])

    def test_it_voids_even_when_its_text_no_longer_has_a_verdict_line(self):
        rows = [row(1, "QA: APPROVED", "2026-12-25T10:00:00Z"), row(2, "looks fine", "2026-12-25T10:01:00Z")]
        result = judge(rows, roles=("QA",), edited={2})
        self.assertFalse(result["passed"])
        self.assertIn("QA: no verdict that can be checked as posted", result["missing"][0])

    def test_a_verdict_of_the_same_second_is_not_after_it_whatever_the_ids(self):
        rows = [row(5, "QA: CHANGES REQUESTED", "2026-12-25T10:00:00Z"), row(9, "QA: APPROVED", "2026-12-25T10:00:00Z")]
        self.assertEqual(judge(rows, roles=("QA",), edited={5})["verdicts"], {})

    def test_an_untrusted_review_without_a_submission_time_voids_everything(self):
        rows = [row(1, "QA: APPROVED", None), row(2, "QA: APPROVED", "2099-01-01T00:00:00Z")]
        self.assertEqual(judge(rows, roles=("QA",), edited={1})["verdicts"], {})

    def test_an_edited_outsider_review_blocks_nothing(self):
        rows = [row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED"),
                row(3, "QA: CHANGES REQUESTED", "2026-12-25T11:00:00Z", login=OTHER)]
        result = judge(rows, edited={3})
        self.assertTrue(result["passed"], result["missing"])
        self.assertEqual(result["unchecked_reviews"], {"error": None, "reviews": []})

    def test_a_history_that_cannot_be_read_counts_no_verdict(self):
        rows = [row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED")]
        screened = provenance.screen_reviews(rows, {"error": "GraphQL is unavailable in this session"}, [BOT])
        result = review.gate(rows, HEAD, False, [BOT], ("QA", "REVIEW"), screened)
        self.assertFalse(result["passed"])
        self.assertEqual(result["verdicts"], {})
        self.assertEqual(result["missing"], [
            f"{role}: no verdict that can be checked as posted (the reviews' edit history could not be read: GraphQL "
            "is unavailable in this session): try again, and if it keeps failing run the gate where "
            "GitHub's GraphQL API is reachable"
            for role in ("QA", "REVIEW")])
        self.assertEqual(result["unchecked_reviews"]["error"], "GraphQL is unavailable in this session")
        # What the orchestrate skill tells apart: never the bare entry it requests a review for.
        self.assertFalse(any(entry in ("QA: no verdict", "REVIEW: no verdict") for entry in result["missing"]))

    def test_follow_ups_come_only_from_verdicts_after_the_cutoff(self):
        section = "\n\nFollow-ups to file:\n- chore: tidy {}"
        rows = [row(1, "QA: APPROVED" + section.format("one"), "2026-12-25T10:00:00Z"),
                row(2, "REVIEW: APPROVED" + section.format("two"), "2026-12-25T10:01:00Z"),
                row(3, "REVIEW: APPROVED" + section.format("three"), "2026-12-25T10:02:00Z")]
        got = review.follow_ups(rows, HEAD, [BOT], ["QA", "REVIEW"], screen(rows, edited={2}))
        self.assertEqual([e["title"] for e in got["entries"]], ["tidy three"])
        self.assertEqual(review.follow_ups(rows, HEAD, [BOT], ["QA", "REVIEW"], {"error": "x"})["entries"], [])


class PrGateTest(unittest.TestCase):
    """`pr gate` end to end: REST first, then GraphQL, one query per 100 reviews, none without a counted review."""

    def gate(self, rows, **history):
        events = []
        listed = [dict(r) for r in rows]

        def api_list(path):
            events.append("rest")
            return listed

        with mock.patch.object(pr.teamconfig, "in_job", return_value=False), \
                mock.patch.object(pr, "view", return_value={"head_sha": HEAD, "base": "dev"}), \
                mock.patch.object(pr, "changed_files", return_value=["apps/a.ts"]), \
                mock.patch.object(pr, "security_check", return_value=[]), \
                mock.patch.object(pr, "ci", return_value={"state": "pass", "failing": [], "pending": []}), \
                mock.patch.object(pr, "base_project_text", return_value=f"team:\n  reviewer_logins: ['{BOT}']\n"), \
                mock.patch.object(pr.gh, "api_list", side_effect=api_list), \
                mock.patch.object(pr.gh, "review_login", return_value=None), \
                mock.patch.object(pr.gh, "app_mode", return_value=False), \
                mock.patch.object(pr.gh, "acts_as_owner", return_value=False), \
                reviews_as_posted(**history) as graphql:
            graphql.side_effect = self.logged(graphql.side_effect, events)
            result = pr.gate("o/r", 5)
        return result, events

    @staticmethod
    def logged(answer, events):
        def call(query, variables):
            events.append("graphql")
            return answer(query, variables)
        return call

    def test_rest_is_read_before_graphql_and_live_verdicts_count(self):
        result, events = self.gate([row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED")])
        self.assertTrue(result["passed"], result["missing"])
        self.assertEqual(events[:2], ["rest", "graphql"])  # (the stub's own answer reads the rows again after)
        self.assertEqual(events.count("graphql"), 1)
        self.assertEqual(result["unchecked_reviews"], {"error": None, "reviews": []})

    def test_an_edited_verdict_fails_the_gate(self):
        result, _ = self.gate([row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED")], edited=["QA: APPROVED"])
        self.assertFalse(result["passed"])
        self.assertTrue(all("no verdict that can be checked as posted" in m for m in result["missing"]))

    def test_graphql_unavailable_fails_every_required_role(self):
        result, _ = self.gate([row(1, "QA: APPROVED"), row(2, "REVIEW: APPROVED")],
                              unavailable=gh.GraphqlUnavailable("GraphQL is unavailable in this session"))
        self.assertFalse(result["passed"])
        self.assertEqual([m.split(":")[0] for m in result["missing"]], ["QA", "REVIEW"])

    def test_no_graphql_call_without_a_submitted_review_of_a_counted_reviewer(self):
        for rows in ([], [row(1, "QA: APPROVED", login=OTHER)], [row(2, "QA: APPROVED", state="PENDING")]):
            with self.subTest(rows=len(rows)):
                result, events = self.gate(rows)
                self.assertEqual(events, ["rest"])
                self.assertEqual(result["missing"], ["QA: no verdict", "REVIEW: no verdict"])

    def test_one_query_per_hundred_reviews(self):
        rows = [row(i, "QA: APPROVED") for i in range(1, 251)]
        nodes = [review_node(r) for r in rows]
        pages = [reviews_page(nodes[:100], True, "c1"), reviews_page(nodes[100:200], True, "c2"),
                 reviews_page(nodes[200:])]
        with mock.patch.object(gh, "api_list", return_value=rows), \
                mock.patch.object(gh, "graphql", side_effect=pages) as called:
            reviews, screened = pr.checked_reviews("o/r", 5, [BOT])
        self.assertEqual((len(reviews), screened, called.call_count), (250, {"untrusted": []}, 3))


class ReviewsShownInReworkTest(unittest.TestCase):
    """`pr reviews` in a rework task job shows the verdicts the gate would count, as they were posted."""

    def shown(self, rows, **history):
        with mock.patch.object(pr.joblimits, "rework_of", return_value={"pr": 5}), \
                mock.patch.object(pr, "view", return_value={"base": "dev"}), \
                mock.patch.object(pr, "base_project_text", return_value=f"team:\n  reviewer_logins: ['{BOT}']\n"), \
                mock.patch.object(pr.gh, "api_list", return_value=rows), \
                mock.patch.object(pr.gh, "review_login", return_value=None), \
                mock.patch.object(pr.gh, "app_mode", return_value=False), \
                reviews_as_posted(**history):
            return pr.reviews_shown("o/r", 5)

    def test_a_voided_verdict_is_not_shown(self):
        rows = [row(1, "QA: CHANGES REQUESTED\nold", "2026-12-25T10:00:00Z"),
                row(2, "REVIEW: CHANGES REQUESTED\nx", "2026-12-25T10:01:00Z"),
                row(3, "QA: CHANGES REQUESTED\nnew", "2026-12-25T10:02:00Z")]
        self.assertEqual([r["body"] for r in self.shown(rows)], ["REVIEW: CHANGES REQUESTED\nx",
                                                                 "QA: CHANGES REQUESTED\nnew"])
        self.assertEqual([r["body"] for r in self.shown(rows, edited=["REVIEW: CHANGES REQUESTED\nx"])],
                         ["QA: CHANGES REQUESTED\nnew"])

    def test_no_review_is_shown_when_the_history_cannot_be_read(self):
        with self.assertRaises(ValueError) as caught:
            self.shown([row(1, "QA: CHANGES REQUESTED\nx")], unavailable=gh.GhError("HTTP 502"))
        self.assertIn("no review can be checked as posted", str(caught.exception))


class FollowUpsCliTest(unittest.TestCase):
    def test_the_cli_reuses_the_reviews_and_screen_the_gate_judged(self):
        rows = [row(1, "QA: APPROVED\n\nFollow-ups to file:\n- chore: tidy", "2026-12-25T10:00:00Z"),
                row(2, "REVIEW: APPROVED", "2026-12-25T10:01:00Z")]
        gate = {"passed": False, "missing": [], "required": ["QA"], "head_sha": HEAD, "reviewers": [BOT]}
        for screened, titles in (({"untrusted": []}, ["tidy"]),
                                 (screen(rows, edited={2}), []), ({"error": "x"}, [])):
            with self.subTest(screened=screened), mock.patch.object(pr.gh, "repo", return_value="o/r"), \
                    mock.patch.object(pr, "_github_gate", return_value=(gate, rows, screened)), \
                    mock.patch.object(sys, "argv", ["pr", "follow-ups", "5"]), \
                    contextlib.redirect_stdout(io.StringIO()) as stdout:
                pr.main()
            self.assertEqual([e["title"] for e in json.loads(stdout.getvalue())["entries"]], titles)


if __name__ == "__main__":
    unittest.main()
