"""`pr security-check` and `pr link-pr` outside a console job (#64): the linked items come from the team app's link
records on the PR, never from what the PR's author writes, and every doubt still requires SECURITY."""
try:
    from . import _isolation  # noqa: F401
    from .test_pr import pr
except ImportError:  # `unittest discover -s tests` imports test modules without their package
    import _isolation  # noqa: F401
    from test_pr import pr
import contextlib
import io
import unittest
from unittest import mock

from ptlib import console, provenance, teamconfig

REPO = "acme/tc"
TEAM = "acme-team[bot]"
OWNER = "acme-owner"
GITHUB_BASE = "review:\n  qa: always\n"
CONSOLE_BASE = "tracker: console\n"
NOT_FOUND = pr.gh.GhError("GET … → HTTP 404: Not Found")
AT = "2026-12-16T10:00:00Z"
REST_ONLY = {"error": "GraphQL is not available"}  # history unread: REST timestamps decide


def bot(login=TEAM):
    return {"login": login, "type": "Bot"}


def comment(body, user=None, cid=1, edited_at=None):
    return {"id": cid, "user": user or bot(), "body": body, "created_at": AT, "updated_at": edited_at or AT}


def record(item, user=None, tail="\nLinked to #{item} by `pr link-pr`.", cid=None, edited_at=None):
    return comment(pr.LINK_MARKER.format(item=item) + tail.format(item=item), user, cid or item, edited_at)


def issue(number, *labels):
    return {"number": number, "labels": [{"name": label} for label in labels],
            "html_url": f"https://github.com/{REPO}/issues/{number}"}


def pull(number=57, author=OWNER, head="fix/9-x", title="Tidy", body="Closes #9", labels=()):
    return {"number": number, "user": {"login": author, "type": "User"}, "head": {"ref": head, "sha": "h"},
            "base": {"ref": "dev"}, "state": "open", "title": title, "body": body, "labels": [{"name": x} for x in labels],
            "html_url": f"https://github.com/{REPO}/pull/{number}"}


class FakeGitHub:
    """GET /pulls/N, /issues/N, /issues/N/comments and /issues/N/events from dicts; a missing path is a 404.
    `events`: {issue or PR number: its REST events, or an exception to raise}; none by default."""

    def __init__(self, the_pull, comments=(), issues=(), events=None):
        self.pull, self.comments, self.posted = the_pull, list(comments), []
        self.issues = {i["number"]: i for i in issues}
        self.events = dict(events or {})

    def api(self, path, method="GET", fields=None, auth=None):
        if method == "POST":
            self.posted.append((path, fields))
            return {"id": 1, "created_at": "2026-12-16T11:00:00Z", "body": fields["body"]}
        if path == f"repos/{REPO}/pulls/{self.pull['number']}":
            return self.pull
        number = int(path.rsplit("/", 1)[-1])
        if path == f"repos/{REPO}/issues/{number}" and number in self.issues:
            return self.issues[number]
        raise NOT_FOUND

    def api_list(self, path):
        if path.endswith("/events?per_page=100"):
            number = int(path.split("/")[-2])
            assert path == f"repos/{REPO}/issues/{number}/events?per_page=100", path
            events = self.events.get(number, [])
            if isinstance(events, Exception):
                raise events
            return list(events)
        assert path == f"repos/{REPO}/issues/{self.pull['number']}/comments?per_page=100", path
        return list(self.comments)


def unlabeled(name):
    return {"event": "unlabeled", "label": {"name": name}}


def labeled(name):
    return {"event": "labeled", "label": {"name": name}}


DELETED = {"event": "comment_deleted", "id": 1}


class OutOfJobCase(unittest.TestCase):
    def run_check(self, fake, base=GITHUB_BASE, files=("docs/a.md",), app=True, in_job=False, items=None,
                  identity=None, history=REST_ONLY, deletions=None, graphql=None):
        """`pr security-check` as the CLI computes it: (required, reasons). `deletions`: the authors of the PR's
        deleted comments as `provenance.deleted_comment_authors` returns them (none by default). `graphql`: mock
        `gh.graphql` instead, so the real `deleted_comment_authors` runs."""
        identity = identity or {"return_value": {"login": TEAM}}
        deletions = deletions or {"return_value": []}
        timeline = mock.patch.object(pr.gh, "graphql", **graphql) if graphql is not None else \
            mock.patch.object(provenance, "deleted_comment_authors", **deletions)
        with mock.patch.object(pr.gh, "api", side_effect=fake.api), \
                mock.patch.object(provenance, "fetch", return_value=history), \
                timeline, \
                mock.patch.object(pr.gh, "api_list", side_effect=fake.api_list), \
                mock.patch.object(pr.gh, "app_mode", return_value=app), \
                mock.patch.object(pr.gh, "app_identity", **identity), \
                mock.patch.object(pr, "base_project_text", return_value=base), \
                mock.patch.object(pr, "changed_files", return_value=list(files)), \
                mock.patch.object(teamconfig, "in_job", return_value=in_job), \
                mock.patch.object(console, "pr_items", return_value=items) as console_items:
            reasons = pr.security_check(REPO, fake.pull["number"])
        if not in_job:
            console_items.assert_not_called()
        return bool(reasons), reasons


class SecurityCheckOutOfJobTest(OutOfJobCase):
    def test_a_team_app_link_to_an_unlabelled_issue_needs_no_review(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9, "type:chore")])
        self.assertEqual(self.run_check(fake), (False, []))

    def test_a_team_app_link_to_a_security_issue_needs_the_review(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9, "security")])
        self.assertEqual(self.run_check(fake), (True, ["issue labelled security"]))

    def test_every_linked_issue_counts(self):
        fake = FakeGitHub(pull(body="Closes #9 and #11"), [record(9), record(11), record(9)],
                          [issue(9), issue(11, "security")])
        self.assertEqual(self.run_check(fake), (True, ["issue labelled security"]))

    def test_the_same_verdict_as_in_a_console_job(self):
        for labels in ((), ("security",)):
            with self.subTest(labels=labels):
                out_of_job = self.run_check(FakeGitHub(pull(), [record(9)], [issue(9, *labels)]))
                items = {"provider": "github", "repo": REPO, "items": [{"key": "TC-9", "labels": list(labels)}]}
                in_job = self.run_check(FakeGitHub(pull()), in_job=True, items=items)
                self.assertEqual(out_of_job, in_job)

    def test_paths_still_decide_beside_the_links(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9)])
        self.assertEqual(self.run_check(fake, files=["apps/api/auth.ts"]), (True, ["sensitive path: apps/api/auth.ts"]))


class NoTrustedSourceTest(OutOfJobCase):
    """Out of a job, every way the links cannot be trusted or read keeps SECURITY required, with the reason."""

    def assert_fails_closed(self, fake, why, **kw):
        required, reasons = self.run_check(fake, **kw)
        self.assertTrue(required)
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn(why, reasons[0])
        self.assertTrue(reasons[0].endswith("review required"), reasons[0])

    def test_no_team_app(self):
        self.assert_fails_closed(FakeGitHub(pull(), [record(9)], [issue(9)]), "no team app is configured", app=False)

    def test_a_pr_the_team_app_opened(self):
        # The recorder wrote the PR too: its records are no longer a source the author does not write.
        fake = FakeGitHub(pull(author=TEAM), [record(9)], [issue(9)])
        self.assert_fails_closed(fake, "was opened by the team app, which also records the links")

    def test_a_console_tracker_project(self):
        self.assert_fails_closed(FakeGitHub(pull(), [record(9)], [issue(9)]), "`tracker: console`", base=CONSOLE_BASE)

    def test_a_base_branch_it_cannot_read(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9)])
        with mock.patch.object(pr, "view", side_effect=pr.gh.GhError("GET … → HTTP 500")), \
                mock.patch.object(pr.gh, "api", side_effect=fake.api), \
                mock.patch.object(pr.gh, "api_list", side_effect=fake.api_list), \
                mock.patch.object(pr.gh, "app_mode", return_value=True), \
                mock.patch.object(pr, "changed_files", return_value=["docs/a.md"]), \
                mock.patch.object(teamconfig, "in_job", return_value=False):
            reasons = pr.security_check(REPO, 57)
        self.assertEqual(len(reasons), 2)
        self.assertIn("its tracker is unknown", reasons[0])
        self.assertIn("security_paths could not be read from project.yml on the base branch", reasons[1])

    def test_comments_it_cannot_read(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9)])
        fake.api_list = mock.Mock(side_effect=pr.gh.GhError("GET … → HTTP 502"))
        self.assert_fails_closed(fake, "its comments could not be read")

    def test_an_edited_record_rest_only(self):
        # Retargeted from a security issue to a harmless one: REST shows the edit, so nothing is read from it.
        fake = FakeGitHub(pull(), [record(9, edited_at="2026-12-16T12:00:00Z")], [issue(9)])
        self.assert_fails_closed(fake, "may have been changed")

    def test_a_record_edited_by_anyone_per_its_history(self):
        # `provenance.fetch` names editors as REST does (`slug[bot]` for an app's bot).
        for editor in (OWNER, TEAM):
            with self.subTest(editor=editor):
                history = {"comments": {"9": {"body": record(9)["body"], "author": TEAM, "edited": True,
                                              "edited_at": AT, "editors": [editor], "complete": True}}}
                fake = FakeGitHub(pull(), [record(9, edited_at="2026-12-16T12:00:00Z")], [issue(9)])
                self.assert_fails_closed(fake, "may have been changed", history=history)

    def test_a_record_edited_into_other_text_still_counts_as_changed(self):
        # Editing a record so that it no longer looks like one must not silently drop the link.
        fake = FakeGitHub(pull(head="chore/x"), [comment("thanks", edited_at="2026-12-16T12:00:00Z")], [issue(9)])
        self.assert_fails_closed(fake, "may have been changed")

    def test_a_replaced_record_does_not_cover_the_branchs_issue(self):
        # A team-app key holder deletes the #64 record and posts one for harmless #63, bypassing link-pr.
        fake = FakeGitHub(pull(head="fix/64-x", body="Closes #64"), [record(63)], [issue(63), issue(64, "security")])
        required, reasons = self.run_check(fake)
        self.assertTrue(required)
        self.assertEqual(reasons, ["PR #57's head branch names #64, which no link record covers (pr link-pr 57): "
                                   "review required"])

    def test_no_link_recorded(self):
        self.assert_fails_closed(FakeGitHub(pull(head="chore/x"), [], [issue(9)]), "PR #57 is linked to no item (pr link-pr 57")

    def test_a_linked_issue_it_cannot_read(self):
        self.assert_fails_closed(FakeGitHub(pull(), [record(9)]), "linked issue #9 could not be read")

    def test_a_link_to_a_pull_request(self):
        fake = FakeGitHub(pull(), [record(9)], [dict(issue(9), pull_request={})])
        self.assert_fails_closed(fake, "is a pull request, not an issue")

    def test_an_identity_it_cannot_read(self):
        self.assert_fails_closed(FakeGitHub(pull(), [record(9)], [issue(9)]), "the team app's identity could not be read",
                                 identity={"side_effect": pr.gh.GhError("HTTP 401")})


class NamedIssuesNeedRecordsTest(OutOfJobCase):
    """#66: every issue the PR's title or body names after a closing keyword needs a record, like the branch's."""

    def test_a_deleted_record_for_an_issue_the_branch_does_not_name_keeps_the_review_required(self):
        # Linked to #9 (the branch's) and security-labelled #11; a writer deletes #11's record to narrow the set.
        fake = FakeGitHub(pull(body="Closes #9, fixes #11"), [record(9)], [issue(9), issue(11, "security")])
        self.assertEqual(self.run_check(fake), (True, [
            "PR #57 names #11 in its title or body, which no link record covers (pr link-pr 57 --item 11): review "
            "required"]))

    def test_with_every_record_in_place_the_labels_decide(self):
        for labels, expected in (((), (False, [])), (("security",), (True, ["issue labelled security"]))):
            with self.subTest(labels=labels):
                fake = FakeGitHub(pull(body="Closes #9, fixes #11"), [record(9), record(11)],
                                  [issue(9), issue(11, *labels)])
                self.assertEqual(self.run_check(fake), expected)

    def test_the_title_and_every_keyword_link_pr_accepts_count(self):
        for title, body in (("Fix the gate (resolves #11)", "Closes #9"), ("Tidy", "Closes #9\n\nRefs #11")):
            with self.subTest(title=title, body=body):
                fake = FakeGitHub(pull(title=title, body=body), [record(9)], [issue(9), issue(11)])
                required, reasons = self.run_check(fake)
                self.assertTrue(required)
                self.assertIn("names #11 in its title or body", reasons[0])

    def test_every_unrecorded_issue_is_a_reason(self):
        fake = FakeGitHub(pull(body="Closes #9, #11 and #12"), [record(9)], [issue(9), issue(11), issue(12)])
        required, reasons = self.run_check(fake)
        self.assertEqual([r.split(",")[0] for r in reasons],
                         ["PR #57 names #11 in its title or body", "PR #57 names #12 in its title or body"])

    def test_a_named_pull_request_or_key_demands_no_record(self):
        # link-pr refuses both, so no record could exist to be deleted.
        fake = FakeGitHub(pull(body="Closes #9. Refs #60 and TC-12"), [record(9)],
                          [issue(9), dict(issue(60), pull_request={})])
        self.assertEqual(self.run_check(fake), (False, []))

    def test_a_bare_number_in_prose_demands_no_record(self):
        # #68: no `#`, no reference; the fake has no issue 2, so reading it would fail closed.
        fake = FakeGitHub(pull(title="This fixes 2 bugs", body="Closes #9\n\nRefs 3 and 4 tests"), [record(9)],
                          [issue(9)])
        self.assertEqual(self.run_check(fake), (False, []))

    def test_a_named_issue_it_cannot_read_fails_closed(self):
        fake = FakeGitHub(pull(body="Closes #9, fixes #11"), [record(9)], [issue(9)])
        required, reasons = self.run_check(fake)
        self.assertTrue(required)
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("#11, which its title or body names, could not be read", reasons[0])
        self.assertTrue(reasons[0].endswith("review required"), reasons[0])


class DeletedRecordsTest(OutOfJobCase):
    """#69: deleting a record and editing its issue out of the PR's text leaves nothing to compare, so a deleted
    comment by the team app (or by an author GitHub does not name) fails closed, as does an unreadable timeline."""

    ISSUES = [issue(9), issue(11, "security")]

    def test_the_repro_fails_closed(self):
        before = self.run_check(FakeGitHub(pull(body="Closes #9, fixes #11"), [record(9), record(11)], self.ISSUES))
        self.assertEqual(before, (True, ["issue labelled security"]))
        # Record 11 deleted, `fixes #11` edited out of the body: the text and the records agree again.
        after = FakeGitHub(pull(body="Closes #9"), [record(9)], self.ISSUES)
        required, reasons = self.run_check(after, deletions={"return_value": [TEAM]})
        self.assertTrue(required)
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("a comment of the team app on it was deleted", reasons[0])
        self.assertTrue(reasons[0].endswith("review required"), reasons[0])

    def test_a_deleted_comment_whose_author_github_does_not_name_fails_closed(self):
        required, reasons = self.run_check(FakeGitHub(pull(), [record(9)], self.ISSUES), deletions={"return_value": [None]})
        self.assertTrue(required)
        self.assertIn("a comment of the team app on it was deleted", reasons[0])

    def test_the_bot_login_is_matched_case_insensitively(self):
        required, _ = self.run_check(FakeGitHub(pull(), [record(9)], self.ISSUES),
                                     deletions={"return_value": [TEAM.upper()]})
        self.assertTrue(required)

    def test_someone_elses_deleted_comment_changes_nothing(self):
        fake = FakeGitHub(pull(), [record(9)], self.ISSUES)
        self.assertEqual(self.run_check(fake, deletions={"return_value": [OWNER, "other-app[bot]"]}), (False, []))

    NO_GRAPHQL = (pr.gh.GraphqlUnavailable("GraphQL is unavailable in this session"), pr.gh.GhError("HTTP 502"))

    def test_without_graphql_rest_events_decide_and_no_deletion_passes(self):
        # #72: cloud sessions have no GraphQL; a PR without any deleted comment must not need SECURITY there.
        for exc in self.NO_GRAPHQL:
            with self.subTest(exc=type(exc).__name__):
                fake = FakeGitHub(pull(), [record(9)], [issue(9)], events={57: [{"event": "labeled"}]})
                self.assertEqual(self.run_check(fake, deletions={"side_effect": exc}), (False, []))

    def test_without_graphql_any_deleted_comment_fails_closed(self):
        # REST does not say whose comment it was, so the team app's cannot be told from anyone else's.
        for exc in self.NO_GRAPHQL:
            with self.subTest(exc=type(exc).__name__):
                fake = FakeGitHub(pull(), [record(9)], [issue(9)], events={57: [DELETED]})
                required, reasons = self.run_check(fake, deletions={"side_effect": exc})
                self.assertTrue(required)
                self.assertEqual(len(reasons), 1, reasons)
                self.assertIn("1 comment(s) on it were deleted and only GraphQL, which could not be read", reasons[0])
                self.assertTrue(reasons[0].endswith("review required"), reasons[0])

    def test_a_history_neither_graphql_nor_rest_can_read_fails_closed(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9)], events={57: pr.gh.GhError("HTTP 502")})
        required, reasons = self.run_check(fake, deletions={"side_effect": self.NO_GRAPHQL[0]})
        self.assertTrue(required)
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("its deleted comments could not be read", reasons[0])
        self.assertIn("REST: HTTP 502", reasons[0])

    def test_the_gate_reads_deletions_through_graphql(self):
        # Only gh.graphql is mocked: the real provenance.deleted_comment_authors maps the bot's GraphQL login.
        def page(*actors):
            return {"repository": {"pullRequest": {"timelineItems": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [{"deletedCommentAuthor": a} for a in actors]}}}}
        team = {"__typename": "Bot", "login": TEAM[:-len("[bot]")]}
        owner = {"__typename": "User", "login": OWNER}
        for actors, required in (((), False), ((owner,), False), ((team,), True), ((None,), True)):
            with self.subTest(actors=actors):
                fake = FakeGitHub(pull(), [record(9)], [issue(9)])
                self.assertEqual(self.run_check(fake, graphql={"return_value": page(*actors)})[0], required)

    def test_a_renamed_head_branch_cannot_narrow_without_deleting_a_record(self):
        # #72 (pre-existing case from #69): renaming fix/11-… to fix/9-… only adds a demand for #9's record; the
        # #11 record still links #11, and taking it away is a deletion, which fails closed.
        renamed = FakeGitHub(pull(head="fix/9-x", body="Closes #9"), [record(11)], self.ISSUES)
        required, reasons = self.run_check(renamed)
        self.assertTrue(required)
        self.assertIn("head branch names #9, which no link record covers", reasons[0])
        relinked = FakeGitHub(pull(head="fix/9-x", body="Closes #9"), [record(9), record(11)], self.ISSUES)
        self.assertEqual(self.run_check(relinked), (True, ["issue labelled security"]))
        dropped = FakeGitHub(pull(head="fix/9-x", body="Closes #9"), [record(9)], self.ISSUES)
        self.assertTrue(self.run_check(dropped, deletions={"return_value": [TEAM]})[0])


class SecurityLabelHistoryTest(OutOfJobCase):
    """#72: taking `security` off a linked issue, or renaming or deleting the label in the repo, narrows the gate as
    deleting a record would, so any trace of it the issue no longer carries fails closed."""

    HAD_IT = "linked issue #9 had the security label, which it no longer carries (removed, renamed or deleted): " \
             "review required"

    def test_a_removed_security_label_keeps_the_review_required(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9, "type:chore")], events={9: [unlabeled("security")]})
        self.assertEqual(self.run_check(fake), (True, [self.HAD_IT]))

    def test_a_label_renamed_in_the_repo_keeps_the_review_required(self):
        # A rename writes no event: the issue's `labeled` event still names `security`, the issue now carries `sec`.
        fake = FakeGitHub(pull(), [record(9)], [issue(9, "sec")], events={9: [labeled("security")]})
        self.assertEqual(self.run_check(fake), (True, [self.HAD_IT]))

    def test_a_label_renamed_to_another_case_keeps_the_review_required(self):
        # `Security` is not the label the gate requires (console contract), but the history still shows `security`.
        renamed = FakeGitHub(pull(), [record(9)], [issue(9, "Security")], events={9: [labeled("security")]})
        self.assertEqual(self.run_check(renamed), (True, [self.HAD_IT]))
        removed = FakeGitHub(pull(), [record(9)], [issue(9)], events={9: [labeled("SECURITY")]})
        self.assertEqual(self.run_check(removed), (True, [self.HAD_IT]))

    def test_other_labels_in_the_history_change_nothing(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9)], events={9: [labeled("needs:owner"),
                                                                       unlabeled("needs:owner")]})
        self.assertEqual(self.run_check(fake), (False, []))

    def test_a_label_still_on_the_issue_needs_no_history(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9, "security")], events={9: pr.gh.GhError("HTTP 502")})
        self.assertEqual(self.run_check(fake), (True, ["issue labelled security"]))

    def test_a_label_history_it_cannot_read_fails_closed(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9)], events={9: pr.gh.GhError("HTTP 502")})
        required, reasons = self.run_check(fake)
        self.assertTrue(required)
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("linked issue #9's label history could not be read", reasons[0])


class AuthorFieldsTest(OutOfJobCase):
    """What the PR's author writes — title, body, branch, comments in the record's shape — never changes the linked
    items: it neither adds a security issue nor hides one."""

    FORGED = [
        record(10, user={"login": OWNER, "type": "User"}),  # the author's own "record"
        record(10, user={"login": TEAM, "type": "User"}),  # a user named like the bot
        record(10, user=bot("other-app[bot]")),  # another app
        comment(f"see {pr.LINK_MARKER.format(item=10)}", cid=20),  # the marker not on the first line
        comment(pr.LINK_MARKER.format(item=10) + "x", cid=21),  # a marker that does not end its line
    ]

    UNRECORDED_10 = "PR #57 names #10 in its title or body, which no link record covers (pr link-pr 57 --item 10): " \
                    "review required"

    def test_author_fields_never_widen(self):
        # #10 carries `security`; only the author's text points at it. The text adds no link (#10's labels are never
        # read), it only demands a record for #10 (#66), which keeps the review required until one exists.
        issues = [issue(9), issue(10, "security")]
        trusted = self.run_check(FakeGitHub(pull(), [record(9)], issues))
        author = pull(title="Fixes #10", body="Closes #10")
        forged = self.run_check(FakeGitHub(author, [record(9)] + self.FORGED, issues))
        self.assertEqual(trusted, (False, []))
        self.assertEqual(forged, (True, [self.UNRECORDED_10]))

    def test_author_fields_never_narrow(self):
        # The trusted link is to a security issue; the author's text and forged records name a harmless one.
        issues = [issue(9, "security"), issue(10)]
        trusted = self.run_check(FakeGitHub(pull(), [record(9)], issues))
        author = pull(title="Fixes #10", body="Closes #10")
        forged = self.run_check(FakeGitHub(author, [record(9)] + self.FORGED, issues))
        self.assertEqual(trusted, (True, ["issue labelled security"]))
        self.assertEqual(forged, (True, ["issue labelled security", self.UNRECORDED_10]))

    def test_forged_records_alone_are_no_link(self):
        fake = FakeGitHub(pull(head="chore/x", body="Closes #10"), self.FORGED, [issue(10)])
        required, reasons = self.run_check(fake)
        self.assertTrue(required)
        self.assertIn("is linked to no item", reasons[0])


class LinkPrOutOfJobTest(OutOfJobCase):
    def link(self, fake, item=None, base=GITHUB_BASE, app=True):
        with mock.patch.object(pr.gh, "api", side_effect=fake.api), \
                mock.patch.object(pr.gh, "api_list", side_effect=fake.api_list), \
                mock.patch.object(pr.gh, "app_mode", return_value=app), \
                mock.patch.object(pr.gh, "app_identity", return_value={"login": TEAM}), \
                mock.patch.object(pr, "base_project_text", return_value=base), \
                mock.patch.object(teamconfig, "in_job", return_value=False), \
                mock.patch.object(provenance, "fetch", return_value=REST_ONLY), \
                mock.patch.object(console, "link_pr") as console_link:
            try:
                return pr.link_pr(REPO, fake.pull["number"], item)
            finally:
                console_link.assert_not_called()

    def refused(self, fake, **kw):
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
            self.link(fake, **kw)
        self.assertEqual(fake.posted, [])
        return str(caught.exception.code)

    def test_records_the_issue_its_head_branch_names_and_the_gate_reads_it(self):
        fake = FakeGitHub(pull(), [], [issue(9, "security")])
        out = self.link(fake)
        self.assertEqual(out, {"item": "#9", "pr": 57, "pr_url": f"https://github.com/{REPO}/pull/57",
                               "head_ref": "fix/9-x", "linked_at": "2026-12-16T11:00:00Z",
                               "url": f"https://github.com/{REPO}/issues/9", "source": "github"})
        [(path, fields)] = fake.posted
        self.assertEqual(path, f"repos/{REPO}/issues/57/comments")
        self.assertTrue(fields["body"].startswith("<!-- product-team:pr-link #9 -->\n"))
        # Round trip: the comment the team app wrote is the link the gate reads.
        fake.comments.append(comment(fields["body"]))
        self.assertEqual(self.run_check(fake), (True, ["issue labelled security"]))

    def test_an_edited_record_is_not_reused(self):
        fake = FakeGitHub(pull(), [record(9, edited_at="2026-12-16T12:00:00Z")], [issue(9)])
        self.link(fake, item="9")
        self.assertEqual(len(fake.posted), 1)

    def test_a_second_link_reuses_the_record(self):
        fake = FakeGitHub(pull(), [record(9)], [issue(9)])
        self.assertEqual(self.link(fake, item="#9")["linked_at"], "2026-12-16T10:00:00Z")
        self.assertEqual(fake.posted, [])

    def test_refusals(self):
        cases = {
            "`tracker: console`": (FakeGitHub(pull(), [], [issue(9)]), {"base": CONSOLE_BASE}),
            "no team app is configured": (FakeGitHub(pull(), [], [issue(9)]), {"app": False}),
            "opened by the team app": (FakeGitHub(pull(author=TEAM), [], [issue(9)]), {}),
            "does not name #11: add `Closes #11`": (FakeGitHub(pull(), [], [issue(11)]), {"item": "11"}),
            "is not an issue number": (FakeGitHub(pull(body="Closes TC-9"), [], [issue(9)]), {"item": "TC-9"}),
            "names no issue": (FakeGitHub(pull(head="chore/tidy"), [], [issue(9)]), {}),
            "is a pull request": (FakeGitHub(pull(), [], [dict(issue(9), pull_request={})]), {}),
        }
        for why, (fake, kw) in cases.items():
            with self.subTest(why=why):
                self.assertIn(why, self.refused(fake, **kw))


if __name__ == "__main__":
    unittest.main()
