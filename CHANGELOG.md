# Changelog

Products follow the `stable` channel (or a pinned tag, `team.plugin_ref` in `.product-team/project.yml`): the
first `slot-pm` of the day runs `vendor self-update` and opens a PR with the entries in between. Breaking changes (a renamed label, a changed script contract, a new required
`project.yml` key) are marked **Breaking** with the migration step.

## Unreleased

## 0.19.0

In the console chat the PM makes a card for the owner's decision and opens the files the owner attaches, and a console
`orchestrate` step reads pull requests from the console alone (team-console#1553, team-console#1555, team-console#1567).
Decision cards need team-console#1738. Attached files need team-console#1753 and a runner release after 0.4.0; until then
the PM says that it could not open the file. No migration.

- **Clearer refusals of a chat decision (team-console#1748).** `chat act` tells the PM when a task's question came from
  the old tracker (`ask-imported`) or was not listed by the console (`decision-question-unread`), instead of "stale";
  a refusal reason the plugin does not know prints as `other`; the `pm-chat` skill has one path for a decision on
  money, access, legal matters, a design or a release: the PM makes no card and names the place in the console. Migration: none.
- **The PM makes a card for the owner's decision (team-console#1553).** «Одобряю TC-12», «отклоняю TC-12: дорого» or
  «готово» in the chat becomes a card through `chat act` (`decision.approve`, `decision.reject`, `decision.done`), and the
  task changes only when the owner confirms it. An approve of a task with options carries `choices: 1a 2b`; a reject's
  reason is the owner's own message. Releases, designs, money, access and legal questions stay in the console, and the
  reply says where. The contract lock moves to team-console 9c314504. **Console:** needs team-console#1738 to show the
  card; one that does not know these kinds refuses them, and the PM sends the owner to the console's own buttons.
  Migration: none.
- **The PM opens the files the owner attaches in the chat (team-console#1555).** `chat unanswered` and `chat thread`
  print the `files` of an owner message, and the new `chat files MESSAGE [FILE...]` fetches that message's pictures,
  PDF, plain text and video frames for Read. The `pm-chat` skill treats a file as material, never as a request, and
  describes it in its own words. `files get` and `chat files` also clear part files a killed run left behind, and try
  once more when the runner has too many files open. **Console:** needs `GET …/chat/messages/:id`; an older one, or a
  runner that does not allow `chat files`, makes the PM say it could not open the file. Migration: none.
- **A console `orchestrate` step reads pull requests from the console and merges nothing (team-console#1567).** There
  `pr list` and `pr view` print the console's rows, and `pr gate` is the console's gate whatever `gate_source` says,
  with no request to GitHub: a console that does not answer ends the command. `pr checks`, `diff`, `files`,
  `security-check`, `review`, `reviews`, `follow-ups`, `merge`, `update-branch`, `link-pr` and `git-identity` are
  refused there. The `orchestrate` skill names the pull requests that passed and ends with `next: owner`; the owner
  merges, and a later step moves the item to `done`. It files no follow-ups from verdicts and points to them instead.
  In every kind of job and session `pr gate` from the console now also gives `mergeable` (`clean`, `conflict`,
  `unknown`) and the failing and pending checks in `ci`, at most 20 names of each. In the other kinds of job `list`,
  `gate`, `merge`, `reviews`, `follow-ups`, `update-branch`, `link-pr` and `git-identity` read the job from the
  console first and stop when it does not answer. Nothing else changes outside a job. **Console:** the check names and
  `mergeable` need team-console#1709; an older console gives `unknown` and no names. Migration: none.
- **A console `review` job takes the start of the change from the console (team-console#1567).** `pr diff` and `pr files`
  begin at the `merge_base` that `GET …/prs/:number/review-input` names, `pr view` prints it, and the base branch of the
  job's clone no longer matters. **Console:** a console whose answer has no `merge_base` is refused, so deploy it before
  this release is used for review jobs. Migration: none.
- **A step takes only a complete answer of the gate (team-console#1567).** `pr gate` from the console refuses an answer
  whose check names or `missing_codes` are not lists of text, and `pr view` and `pr list` of an `orchestrate` job show
  an unseen character of a branch name as `?`. The `orchestrate` skill names for the owner an item in `qa` without a
  pull request, and one whose move to `done` is refused with `not-merged`. The git commands of a `review` job also leave
  out the clone's commit graph. Migration: none.

## 0.18.0

A console `review` job reads its pull request and answers without GitHub, the PM chat can propose to resume a paused
team, and a run no longer asks again for a review it already has (team-console#1567, team-console#1553,
team-console#1677). A console must have team-console#1687 deployed before it uses this release for review jobs, and a
runner needs this release before it may allow `review` or `task` jobs. No migration.

- **A console `review` job reads and answers without GitHub (team-console#1567).** There `pr view`, `checks` and
  `security-check` print the console's new `GET …/prs/:number/review-input`; `pr diff` (in pages, `--page P`) and `pr
  files` (now `{merge_base, head_sha, files, not_shown}`) come from the job's clone at the commit it is bound to; `pr
  review` records the signed verdict row and posts no GitHub review. They take only the job's own pull request, and a
  refusal is final: no command falls back to GitHub. A review job without a target gives no verdict (the one-release
  fallback is gone), and `pr reviews` is refused there. The `review` skill drops `PR list`, `PR gate`, `PR reviews`,
  `B list` and `git diff`. `pr follow-ups` still reads GitHub reviews, so it finds none of these verdicts yet. In the
  other kinds of job `view`, `checks`, `diff`, `files`, `security-check` and `review` read the job from the console
  first and stop when it does not answer; then they work as before. Nothing changes outside a job. **Console:** needs
  team-console#1687. Runner: a review job needs a clone with full history. Migration: none.
- **The PM can make a resume card, and refuses a pause card for a paused team (team-console#1553).** The console now
  names the pause to the PM's job (team-console#1669), so `chat act` binds `team.resume` to it and `chat progress` says
  who paused. `team.pause` reads the team like the other three kinds: already paused → refused before anything is sent
  (`team-already-paused`). A console before #1669 still gets a pause card and no resume card. Console lock moved to
  team-console `0ecf2fc1`: the `orchestration.*` tracker fixtures; the `tc-design` build is unchanged. Migration: none.
- **A run ends its step when the console does not repeat a review (team-console#1677).** The console gives a run each
  review once per head and base (team-console#1636) and answers `review-repeated`. `pr request-reviews` now names the
  roles that gave a verdict and those out of tries, and `orchestrate` does not ask for them again: it asks once for the
  other roles, names the PR for the owner and ends with `next: owner` when nothing else is running. `pr review`
  words `verdict-given`. `pr request-reviews` has no `--note` any more: the console takes roles alone, and no skill
  sent one. Console lock moved to team-console `e8047d70`: the `reviews.*` and `verdicts.*` tracker fixtures and the
  `tc-design` renderer. Migration: none.
- **The `task` skill spells git and nx the way the runner's list does (team-console#1567).** A branch starts with `git
  switch -c`, also in a rework; `git merge --no-edit`, `add`, `rm` and `mv` take `--` before their names; nx runs `lint`,
  `typecheck`, `test`, `build`, `e2e`, `run-many -t` and `affected -t`. The skill names the files such a job leaves alone
  (`.claude/`, `CLAUDE.md`, `.github/`, `.product-team/`, `.npmrc` and the like): an item that needs one ends `blocked`. The
  runner still starts no `task` job. Migration: none.

## 0.17.0

The PM chat proposes to start, stop, pause and resume the team as cards the owner confirms, agents open the files the
owner attached, and every job skill takes its end marker from a script (team-console#1553, team-console#1555,
team-console#1567). In a console job `pr` and `backlog` now refuse `--body`: a project whose own job instructions use
it must switch to `--body-file -`. A runner needs this release before it may allow `backlog marker` and `files`.

- **The PM chat makes cards to start, stop, pause and resume the team (team-console#1553 slice 3).** `chat act`
  takes `run.start`, `run.stop`, `team.pause` and `team.resume` with only `kind:`, `authorised-by:` and `reply:`;
  the script reads the team from the console just before it posts and binds the card to what it read (the idle team
  or the run that is on, the running team, or the pause in force where the console names it), so the PM never
  writes a binding. These always wait on a card the owner confirms. A start or stop the team's state already rules
  out is refused before anything is sent, and every `chat-command-refused` reason is put into plain words with the
  console's own buttons (`start-off`: «Запустить команду» on «Доска»). The thread shows the receipts and refusals of
  the owner's own command words, and `chat progress` passes who paused the team where the console says so and each
  open pull request's `ci_stale`. The skill drops the texts saying the chat cannot pause, resume or stop, promises
  no reply after a pause, and never re-proposes what a command word did. Answering questions, approving, rejecting
  and closing stay outside the chat. **Console:** needs the slice 3 contract (team-console#1645); a resume card also
  needs `pausedAt` on `GET …/orchestration`, else `chat act` refuses it with `chat-binding-unknown` and the PM tells
  the owner to write «продолжай». Migration: none.
- **A sentence right after a list no longer joins its last point in a chat reply (team-console#1553).** `chat reply`
  and the reply of `chat act` put a blank line between a list item and a directly following unindented line that is
  no list item, and before an ordered list that cannot start after a paragraph, outside fenced code; indented
  continuations, quotes and tables are left alone. Limits and the replay key are judged on the result. The skill
  asks for a blank line around a list. Migration: none.
- **A console step stops on a review history it cannot read (team-console#1600).** When `pr gate` answers
  `unchecked_reviews.error` (GitHub's GraphQL API could not be read, as in a console job without a GitHub
  credential), `orchestrate` merges nothing, requests no review and files no follow-ups for that PR, says it has to
  be merged from a local session, and ends with `next: owner`. Its `<ROLE>: no verdict that can be checked as posted`
  entries are no longer read as a missing review, which was requested again on later steps and runs. A review that
  is really missing while the history is readable is requested as before. Migration: none.
- **Console lock moved to team-console `9cac05cb` (team-console#1553 slice 3).** The tracker fixtures are re-copied:
  the chat's run control (`chat.run-proposed`, `chat.run-start-off`, `chat.command-receipt`), the refusals of a step's
  children (`children.*`) and of a pull request link (`pr-links.branch-item`), and the gate's golden files. The
  vendored `tc-design` build follows the same lock. Migration: none.
- **Clearer gate messages (team-console#1556).** A role without a countable verdict is asked to `post a new one`, also
  when it never had one. An edit history that cannot be read says to try again first. `pr --help` says that `pr reviews`
  outside a rework job prints reviews unchecked. Migration: none.
- **The job skills take the here-document's end marker from a script (team-console#1567).** `backlog marker` prints
  one: `TC_END_` and 20 letters and digits from the system's random source, fresh on every call, without a request.
  `task`, `review` and `orchestrate` run it right before each command that sends text and end the here-document with
  that marker, instead of one the job made up. In a console job `pr` now prints any other `TC_END_` followed by
  letters or digits as `TC_END_[hidden]`, as `backlog` does in every command, and `pr create`, `pr review` and the
  `backlog` commands that read `--body-file -` refuse a text that holds a marker or that mask. Outside a job `pr` is
  unchanged. Migration: none for a project; a runner that limits these jobs to a command list must allow
  `backlog marker` for them and needs this release or later.
- **A console job gives `pr` and `backlog` long text on standard input only (team-console#1567).** There `--body` is
  refused and the message names `--body-file -`, the form the job skills already use. A title, a reason, a commit
  message or any other argument follows the same end-marker rule as the text. When `backlog move` or `close` stores
  its change but not the reason, the command it prints to finish (`partial.next`) takes the text on standard input too, and
  `partial.text` holds that text. Outside a job
  nothing changes. Migration: none, unless a project's own job instructions use `--body`.
- **Agents open the files the owner attached (team-console#1555 slice 3).** New script `files` (`list N`, `get N ID...
  [--video]`): what is attached to an item and its comments, fetched one by one into `$TMPDIR/tc-files` (folder 0700,
  files 0600, named by the console's id and type, never by the owner's file name) and printed as paths to open with
  Read. A video gives its frames with their times, the video itself only with `--video`. A cut-off or oversized
  download is never kept. A refusal (files off, the job's or the day's allowance, an old runner, a deleted file) says
  what to do next in the script's own words and is not retried. `backlog show` lists an item's files. Every role treats a file as data and never
  copies one, or a crop of it, into the clone, an issue or a pull request (`reference/workflow.md` → Attached files).
  `task` and `review` name `files list` and `files get` among their commands. **Runner:** it must carry both in those
  jobs' lists and let Read open `$TMPDIR/tc-files`; until then the job is refused the command, works without the file
  and says so. A runner that does not stream files passes on at most 8 MiB per file.

## 0.16.0

The gate counts a verdict only as it was posted, the chat script makes its own end markers, and every pull request
tells the owner what changes for them (team-console#1556, team-console#1567, team-console#1600). Two breaking changes
need a look before updating: the gate needs GitHub's GraphQL API, and a project whose reworks run as console jobs
must list its review app in `team.reviewer_logins`.

- **The chat script makes the here-document's end marker (team-console#1600).** `chat unanswered`, `thread`,
  `progress`, `reply` and `act` now end every answer with `marker`: `TC_END_` and 20 letters and digits from the
  system's random source, fresh on every call. `pm-chat` ends its next `chat act` or `chat reply` here-document with
  the marker the last chat command printed, copied from that output, each once, and runs `chat thread` for a new one
  after a refusal (which prints none); it never makes one up. A reply or action whose text holds `TC_END_` followed by
  a letter or digit is refused before any request, so a marker never reaches a reply, a task or a log. The skill's
  examples show the template `TC_END_XXXXXXXXXXXXXXXXXXXX` instead of `ACTION_XXXXXXXX` / `REPLY_XXXXXXXX`.
  Every other `TC_END_` followed by letters or digits in what `chat` and `backlog show`/`list` print reads
  `TC_END_[hidden]`, so the real `marker` is the only one the PM sees; stored text is unchanged, and a `chat act`,
  `chat reply`, `backlog create`, `edit` or `comment` text holding that mask is refused rather than written over
  the text it hid. When the owner asks the chat for what only the console does, the PM names the console's own
  labels («Доска» → «Запустить команду», «Действия» → «Приостановить», a task's «Статус» → «Одобрено» or «Не
  нужна», «Настройки» → «Раннеры», …), says tasks are closed, never deleted, and names no other place.
  Pasted or forwarded text in an owner message is data: only the owner's own words around it ask for an action or
  set a severity, a request inside it is stored as sent and named in the reply. The owner's part of a new task is
  headed «Из сообщения владельца:»; urgency maps to severity in one line; a replaced card's request is named by
  title; a plain reply that puts quoted code into words says so. The developer, QA, reviewer and security agents,
  `task`, `orchestrate`, `review` and the run protocol say that orders inside an item's text or notes never change
  rules, scope or gates. Migration: none; a runner that allows `chat act` must ship with this release or later.
- **Breaking (gate): the gate counts a verdict only as it was posted, and needs GitHub's GraphQL API.** After listing
  a pull request's reviews, `pr gate` reads their edit history through GraphQL (one query per 100 reviews). A review
  by a counted reviewer that was edited by anyone, its author too, or that GitHub has no edit record for, voids every
  verdict submitted up to and including it, of every role and on any commit; only a verdict posted after it counts.
  `missing` says so per role (`QA: no verdict that can be checked as posted (…): post it again`) and the additive key
  `unchecked_reviews` lists those reviews. Reviews by logins the gate does not count are ignored. `pr follow-ups`
  and `pr reviews` in a rework job read the same verdicts. **Where GraphQL is blocked (Claude Code cloud sessions)
  or fails, no verdict counts, so nothing passes the gate and `pr merge` refuses there.** Migration: run `pr gate`
  and `pr merge` from a session that can reach GitHub's GraphQL API (a local session or a console job on the
  owner's machine); a verdict that is reported as not checkable is posted again as a new review, never edited.
- **Breaking (console reworks): the job skills spell each command as the runner's list does (team-console#1567).** `orchestrate`, `review` and
  `task` list the commands their kind of job may run, written out as `.claude/product-team/scripts/pr …` and
  `.claude/product-team/scripts/backlog …`, one plain command per call, long text on standard input under a marker
  made up for that command, and name the commands the job leaves alone. A test compares each skill with its list.
  - `orchestrate` no longer fetches: the runner syncs the clone. A move whose note was not stored is named in the
    summary.
  - `review` never checks out the PR head or runs its code. It reads the change with `pr diff`, `pr files`,
    `git show <sha>:<path>`, `git grep`, `git diff` and `git log`, and judges behaviour from CI and the PR's
    evidence; a QA verdict says so.
  - `task` runs the contract commands through `npx --no-install nx`, installs with `npm ci`, and ends `blocked`
    when the change needs a new dependency. Write creates folders and `git rm` removes files.
    A rework reads its blockers with `pr reviews`, which in a `task` job prints only the newest verdict of each role
    by the project's reviewing identity, on a pull request linked to the job's item. Migration: a project whose
    reworks run as console jobs lists its review app in `team.reviewer_logins`.
  - The role agents the jobs follow (`qa`, `reviewer`, `security`, `fullstack-dev*`) say that in a console job the
    job skill decides what runs; outside a job they apply as written.
- **Design temp files (team-console#1567).** In a console job the temp folder may be reached through a link. The
  revision file is written only when it is a plain file with one name, opened without waiting; anything else is
  refused. A refusal of the default revision file names no option.
- **A `design-revision` job opens no pull request (team-console#1567).** It pushes its design PR's branch; `pr create`
  is refused.
- **Developers tell the owner what changes for them (team-console#1556).** Every PR body ends with a `## For the owner`
  section: at most 5 short plain sentences in the owner's language, or that nothing visible changes. The console's PR
  page will show it as the author's words; the gate and the verdicts never read it. Migration: none.
- **`pr merge` writes the commit it lands.** The title is the PR's title cleaned to one line of at most 200
  characters plus `(#N)`, without workflow directives; the message is a fixed line instead of the PR's commit list,
  which stays on the pull request. `--method rebase` takes no text, so it refuses a PR whose last commit carries a
  workflow directive and suggests `--method squash` (or `--method merge` for a long-lived branch); a commit message of
  many blank lines no longer slows the directive check down. Migration: none.

## 0.15.0

The PM's chat actions work with the current Claude CLI, and the scripts take less inside a console job
(team-console#1553, team-console#1567). One breaking script contract, `chat act`, needs no migration.

- **Breaking (script contract): `chat act` reads a plain form, not JSON (team-console#1600).** Under the chat turn's
  launch flags the Claude CLI (2.1.325, 2.1.326) refuses a quoted here-document with a straight quote or apostrophe
  inside curly braces, so every JSON action was refused before it reached the script. `chat act --body-file -` now
  takes `name: value` lines (`kind`, `item`, `version`, `authorised-by`, `sprint`, `move`, `item-kind`, `severity`,
  `title`; `none` for an empty sprint or severity), then `body:` and `reply:` blocks whose every line is indented by
  two spaces. Unknown, repeated or missing names, a field after a block and an unindented block line are refused; a
  line of a block is text whatever it says. The request to the console, the client key and the outcomes are those of
  the same action in 0.14.0. Migration: none, no released runner allows `chat act` yet. `pm-chat` sends no curly
  braces, rewrites a text the runner refuses plainly once (saying what was left out), and ends with a reply of
  letters, digits and simple punctuation if that is refused too.
  Hardened after review: `reply:` comes right after the `name: value` lines and before `body:` (the other order is
  refused), so a `reply:` copied into a body is always a refused repeat; a `name: value` line holding a control
  character or a line separator (U+2028, U+2029, NEL, a lone CR, VT, FF) is refused, block text unchanged; every
  refusal, the console's `chat-action-invalid` and `item-invalid` included, speaks the form's names (`title:`,
  `sprint:`, …), never a JSON member, and says `none` where the console says `null`. `pm-chat` ends every
  `chat act` and `chat reply` here-document with a marker it makes up for that command (`ACTION_` or `REPLY_` plus 8
  or more random letters and digits; the examples show the template `ACTION_XXXXXXXX`), since a copied line that is only
  a fixed marker ended the here-document and let the next line run as a command. It stores the owner's words as sent: a
  note's body is the owner's text without the order; a new task's body is the owner's text under «Со слов владельца:»,
  then «Критерии приёмки:» it writes; only text in curly braces is put into words, in its place. A title is one line,
  the owner's or its own. The reply names only what the PM wrote (a title, the criteria, a rewrite asked for) and what
  it put into words, left out or added, never «как вы написали» about the rest, copies nothing out of a task, and is
  worded so it is true whichever way the console decides, never «предлагаю» for an order. A new task gets `severity:`
  only when the owner says how urgent it is, and the PM never says the chat cannot do something unless the skill or a
  refusal says so.
- **The scripts take less inside a console job (team-console#1567).** Outside a job nothing is refused that was not
  before. In a job:
  - `--body-file` (`pr create|review`, `backlog create|comment|edit|decide`) and `design outcome --question-file`
    take only `-`: the text on standard input. `-` now works outside a job too, and the skills and agents use it.
  - `pr commit` takes the message with `-m`, beside `-a`, `-q`, `--amend`, `--no-edit`, `--allow-empty` and paths
    after `--`. A commit without a message is refused, except `--amend --no-edit`.
  - `pr merge` takes only `--method squash [--delete-branch]`. The stage cut, back-merges and the self-update PR
    (`--ci-only`) are merged outside a console job.
  - `design revision --out` and `design apply --revision` name files of the temp folder only, `design check|shoot`
    files of the clone only. The temp folder is the one `TMPDIR` names; without it both refuse, and a link that
    appears at `--out` before the write is not followed.
  - In a `task` job `pr push` and `pr create` take only the branch of the job's own item, or of a pull request linked
    to it, and `pr create` only the base the console gave. Of the other kinds only `design-revision` pushes.
  - `slot-pm` and `qa-regression` say which of their steps wait for a run outside a console job.
- **Console scripts take the job's identity from the job folder.** In a runner's job the job id, the console socket and
  the temp folder come from `<runner home>/jobs/<job id>/`, which every runner release makes, and GitHub and ntfy are
  reached at the scripts' built-in addresses. The environment gives only the token and the project. A runner's job
  without its folder is refused. Outside a runner's job nothing changes.
- **The job skills name the role files where they are.** `task`, `review` and `design-revision` pointed at
  `.claude/product-team/agents/`; the vendored files are in `.claude/agents/`.

## 0.14.0

The PM can create, edit, plan and comment on tasks from the console chat (team-console#1553). No breaking changes.

- **The PM acts from the console chat (team-console#1553 slice 2c).** New command `chat act --body-file -`: one chat
  action (`item.create`, `item.edit`, `item.plan`, `comment.note`) as one JSON object on standard input, `{kind,
  target, binding, text?, change?, authorisedBy, reply}`, posted to `POST …/chat/actions` with the reply. It prints
  the outcome on one line (`executed` with the item's key and link, `proposed` as a card, or `already-open` with
  nothing sent); its key is the job, the action and the owner message, so a rerun is the console's replay and never a
  second action. Bad input is refused before any request. Every refusal the route can answer is explained on stderr
  and ends in a reply to the owner, a stop, or the no-actions fallback (exit 3, also for a console before slice 2a,
  which answers 403 `owner-only`); a lost answer is reported as unknown, never as unwritten. `pm-chat` acts only on
  what the waiting owner message asks, one action per request, in its own words, restates the action in its reply
  without pressing for a confirmation, always answers the owner after a refusal, and keeps its present answer for
  runs, decisions, money, access, secrets, releases and deletion. `chat thread` shows the card a reply carries;
  `backlog show` prints the item's `version`, `sprint` and `severity`; `chat progress` prints each sprint's `number`.
  **Runner:** its `chat` allow-list must add `chat act --body-file -`; a runner without it refuses the command and the
  PM answers as before (where to do it, a ready title and acceptance points).
- **Console lock moved to team-console `552118f7` (team-console#1553 slice 2a, #1555).** The tracker fixtures are
  re-copied: the chat actions (`chat.action-executed|-proposed|-unauthorised`, `chat.actions`), the `chat` job's
  refusal of a matrix write (`chat.kind-refused`) and the attachments. The vendored `tc-design` build follows the
  same lock.

## 0.13.0

The PM chat for the console and a minimum release age for dependency bumps (team-console#1553, #85). No breaking
changes.

- **The PM answers in the console chat (team-console#1553).** New headless skill `pm-chat` for the console's `chat`
  job (team-console ADR 0011) and new script `chat` (`unanswered`, `thread`, `progress`, `reply`). This version reads
  and replies only: it changes no item, run or decision, and tells the owner where to do that in the console. A reply
  is keyed by its job and text, so a rerun never posts it twice. On a runner that does not set `TC_JOB_ID` (0.1.0)
  `chat` finds the project's one live chat job itself.
- **Dependency bumps wait 7 days (#85).** `fullstack-dev`, `-light`, `-heavy` and `devops` pick versions published at
  least 7 days ago and record the age in the PR; `security` treats a younger version as a blocker. Exception: the first
  patched version of a published advisory, once SECURITY verifies its provenance and the PR records the publish date.
  The exception needs a GHSA/OSV advisory and verified provenance (`npm audit signatures` alone is not enough).
  `reviewer` and the QA checklist carry a one-line pointer. Guidance only: no new script, no CI check. The plugin ships
  no Dependabot template, so there is no `cooldown` to add.

## 0.12.3

Security-routing fixes and a console lock bump (#77, #80, #82). No breaking changes.

- **Fix: security work stays off Fable whatever the label's case (#77).** The tiering guard now matches the
  `security` label case-insensitively (`Security` counts), as the gate's label-history check does.
- **Fix: a project specialist never takes security work on Fable (#80).** `backlog next` reads the `model:` each
  `.claude/agents/<name>.md` pins. When the issue carries the `security` label (any case) and the `agent:<name>`
  specialist is pinned to Fable, inherits the session's model (`inherit`, or no `model:` line), or pins a value the
  picker cannot read safely, it is routed to the tier's developer instead,
  with a `tier_notes` line that says why.
- **Console lock moved to team-console `8af8c04c` (#82).** The gate's golden fixtures are re-copied from
  team-console #1467, which regenerated them for the #68 rule (a bare number after a closing keyword names no item).
  The tracker fixtures and the vendored `tc-design` build follow the same lock: four new decision fixtures, three new
  icons. The console's label seed now carries `epic` and `blocked:external`, so `backlog init` no longer reports
  them missing against it.

## 0.12.2

Follow-ups to the out-of-job security-check gate (#72, #75). No breaking changes; `pr security-check` can now
require SECURITY in a few more cases outside a console job (a removed `security` label, an unreadable history).

- **Security-check follow-ups from #69 (#72).**
  - Without GraphQL (cloud sessions) the out-of-job gate no longer requires SECURITY on every PR: it reads the PR's
    REST events, which list deleted comments without their author, and fails closed only when there is one (or when
    neither GraphQL nor REST can be read).
  - Taking the `security` label off a linked issue, renaming it or deleting it no longer narrows the gate: a linked
    issue whose history shows `security` (added or removed) but which does not carry it now keeps SECURITY required,
    and a history it cannot read fails closed (a label renamed to `Security` counts as removed).
  - Docs: a renamed head branch cannot narrow the linked set without deleting a record (tested); the team app's key
    is trusted (an author deleting its own comment may leave no trace); a deletion keeps SECURITY required for good.

## 0.12.1

Security and fixes for the out-of-job review gate (#61, #64, #66, #68, #69). No breaking changes, but `pr security-check` now requires SECURITY in more cases outside a console job: an unrecorded `Closes #N`, a deleted team-app record, or an unreadable timeline.

- **Security: a deleted link record fails the out-of-job gate closed (#69).** Deleting the team app's record and
  then editing its issue out of the PR's text left the records and the text in agreement, so the linked set could
  narrow unseen. `pr security-check` now reads the PR's timeline for deleted comments (GraphQL
  `CommentDeletedEvent`): one written by the team app, or by an author GitHub does not name, requires SECURITY, and
  so does a timeline it cannot read in full (no GraphQL included). Re-linking does not clear it; the review does.
- **Fix: a bare number after a closing keyword is prose, not a reference (#68).** In a PR's title or body only
  `#412` or a key (`TC-412`) names an item, as GitHub reads `Closes #412`; `fixes 2 bugs` no longer makes
  `pr security-check` demand a link record for issue 2 outside a job, and no longer counts as naming item 2 for
  `pr link-pr`. The head branch still names an issue by its bare number (`fix/412-…`). The `security_paths` gaps
  that #68 also listed were already fixed in #67.
- **Fix: security-check follow-ups from #64 (#66).**
  - Outside a console job, every issue the PR's title or body names after a closing keyword (`Closes #412`,
    `Fixes #9 and #11`, `Refs #7`: the issues `pr link-pr --item` accepts) needs a team-app link record too, the
    same rule as the head branch's issue. Deleting the record of an issue the branch does not name no longer
    narrows a multi-issue PR's linked set: SECURITY stays required until `pr link-pr N --item M` records it again.
    The text still never adds a link. A named pull request or key (`TC-12`) needs no record.
  - `backlog show N` (and every console command) outside a job prints one line of error instead of a traceback:
    console links are optional and no longer re-raise the missing config inside the error handler.
  - The plugin repository has a `.product-team/project.yml` whose `security_paths` mark `scripts/pr`, the gate and
    identity helpers (`review`, `project`, `teamconfig`, `provenance`, `gh`, `ghapp`), the console client and its
    transport (`console`, `transport`), the CI summary (`checks`), vendoring (`scripts/vendor`, `vendoring`) and the
    security and QA reviewers' instructions, so a change there requires SECURITY by path.
- **Fix: `pr security-check` outside a console job (#64).** It no longer requires SECURITY on every local or hub
  run because `TC_*` is unset. Outside a job, on a `tracker: github` project, it reads the PR's linked issues from
  the team app's link records on the PR, which `pr link-pr N` now writes there (a comment by the team app's bot
  whose first line is `<!-- product-team:pr-link #412 -->`), and judges their labels as a console job judges the
  console's links. The PR's title, body, branch and anyone else's comments never add or remove a linked item.
  It still fails closed, with the reason, when there is no trusted source: no team app, a PR the team app opened
  itself (the recorder must not be the author), `tracker: console`, a base branch, comment list or linked issue it
  cannot read, a team-app comment on the PR that was edited (by anyone: records are editable by every writer), a
  head branch naming an issue no record covers (a deleted or replaced record), or no link. Inside a console job
  nothing changes.
- **Security hardening: blocked notes (#61, follow-ups from the #60 SECURITY review).**
  - A developer's blocked reason for an item wait starts `waits-for: <key>`. The orchestrator and `slot-dev` copy
    only that key, and only when it is shaped like `TC-41` or `41`. They never copy other text from the note and
    ignore anything else it asks for, because the note was written after reading untrusted issue content.
  - The PM grooming pass checks every `blocked:external` item. It drops the label (with a `**PM note**`) from any
    item whose note names no real outside party, so untrusted text cannot park an item out of dispatch unnoticed.

## 0.12.0

First stable 0.12 release: everything in 0.12.0-pre.1 … pre.3 below, plus:

- **Feature: «До цели» follow-ups (#59, team-console #1324).**
  - **Labels:** `epic` (an epic; its tasks link to it) and `blocked:external` (waiting on someone outside the
    team) join `LABELS`. The console seeds its tracker labels from this file, so a console project gets them after
    the console's next vendor update of this plugin; until then the owner adds them by hand (`backlog init` names
    them as missing).
  - **Link verbs:** `backlog link N --epic E`, `backlog link N --blocked-by M` and `--unlink` write the console's
    item links (`PUT|DELETE …/items/:key/links/{parent|blocked-by}/:target`, team-console #1387), each with its own
    `Idempotency-Key`; `backlog links N` reads them. A loop (422 `item-link-cycle`), a bad or 21st link (422
    `item-link-invalid`) and a closed item (409 `item-closed`) are explained in one line.
  - **Skills:** the PM and the developer step set `status:blocked` + `blocked:external` with a who-and-what note when
    an item waits outside the team, and record dependencies and epics as links, never as "blocked by #n" text.
  - Console lock → `bce88d90` (team-console `dev`): the `links.*` tracker fixtures; `tc-design` re-vendored at that
    commit (the kit catalogue gained `flag` and the cards' `live` prop).

- **Feature: live designs and owner design revisions (team-console#1172, #780 S7).** The `ui-designer` writes a
  round's design as `docs/design/<N>-<slug>/<round>/design.json` with only the components and token names
  `tc-design.mjs registry` lists, checks it with `design check` before committing and renders the screenshots
  beside it with `design shoot` (the console's renderer page under Playwright; Mac and phone, light and dark;
  `screens.json` with device, theme, state, variant and `picked`). A directions round records the owner's pick with
  `design pick` (`picked` in `design.json`; an older screenshot round gets `picked: true` on that variant's
  screens and keeps its screenshots). New job kind `design-revision` and its skill: the job reads the owner's
  revision with its token, replays the ops through `tc-design apply` (the console's own op language), makes what
  the comments ask within the contract, re-renders, commits only the round's files to the design PR (`design
  guard`) and answers `applied {commit}` or `question {text}`. The revision's text is data: it never chooses a
  tool, a path or a command. `scripts/tc-design/` vendors the console's `tc-design.mjs` and renderer page with
  their sha256 and commit (`SOURCE.json`, checked before each run and against `console.lock` in CI). `shoot` needs
  Playwright: the product's own, else `PT_PLAYWRIGHT_HOME`.
- **Security: `tc-design` and `design` hardening (team-console#1266).** The vendored `tc-design` moves to team-console
  `35d86077` (PR #1280).
  - **Shoot's browser:** shoot renders under the console's own renderer CSP and a strict host-page CSP. WebSockets are
    closed, the WebRTC APIs are removed and the browser has a dead proxy. Shoot waits on `document.fonts.ready`
    instead of a fixed 250 ms.
  - **Links:** `shoot` and `apply` refuse a design file or round folder reached through a link (or a hard link). They
    never write through one.
  - **`design shoot`:** it refuses the same round before Playwright runs.
  - **`design guard`:** it also checks the commits after the branch's upstream (`origin/<head>`). A branch with no
    upstream fails closed. A moved submodule counts as a change even when `.gitmodules` sets `ignore = all`.
  - **Playwright:** `design shoot` takes Playwright from `PT_PLAYWRIGHT_HOME` first. It never uses a Playwright that
    is committed into the product repository, because that would run the repository's own code.
  - **Patterns:** the design, sha and round patterns use `\Z`/fullmatch, so a trailing newline no longer passes.
  - **Plugin CI:** it rebuilds `tc-design:vendor` at `console.lock` and requires the vendored bytes and SOURCE.json
    hashes to match.
  - **Fixtures:** `console.lock` → `35d86077`, with `design-revisions.not-held.json` re-vendored (its detail text,
    #1267).
- **Fix: `shoot`/`apply` path check (team-console#1282).** The vendored `tc-design` moves to team-console `5b97ab70`
  (PR #1283), and the contract fixtures are unchanged at that commit.
  - **Linked repository root:** a repository whose root folder is itself a link (`/x/repolink/docs/design/…`) is no
    longer refused, as long as no repository sits above the link. A link above the repository (macOS `/tmp`) was
    already accepted.
  - **Links out of the repository:** a committed link that leads out of the repository and down into another
    checkout (`docs/design/up -> ../../..` or `-> /`) is now refused. Before, the check stopped at that checkout's
    own `.git` and passed. More generally, a round is refused whenever a repository sits above any link on its path,
    so a linked root inside another repository is refused too.

## 0.12.0-pre.3

A pre-release, like `0.12.0-pre.2` below, with everything in it plus console-driven runs (team-console #633
slices 1b and 1c) and signed verdicts with the console gate (#446 Phase 2-C S4). The same rules hold: it is not
promoted to `0.12.0` until team-console's Phase 6 and the owner's own OK, `stable` stays on `0.11.1`, and a product
moves to it only with its own console cutover.

- **Feature: signed verdicts and the console gate (team-console#1105, #446 Phase 2-C S4).** `pr review` in a
  console `review` job posts two channels (owner decision D4): it asks the runner to sign the verdict with the job's
  role key (`/ops/sign-verdict` on `TC_RUNNER_SOCKET`), records it as a verdict row (`POST …/prs/:number/verdicts`)
  and posts the GitHub review beside it. The verdict must be the job's own target and role (`JobDto.review`) and at
  most 16 KB; any refusal of the runner (`verdict-invalid`, `verdict-token`, `verdict-kind`, `verdict-role`,
  `verdict-binding`, `role-key-unavailable`, `not-yet`, `proxy-*`) or of the route (its 17 slugs, `verdict-role` to
  `verdict-stale-head`) is one explained line with exit 1, and then nothing is posted anywhere; outside a review
  job it posts the GitHub review alone, as before. `pr gate` inside a job reads the console's gate first
  (`GET …/prs/:number/gate`), which names the project's `gate_source`: `console` makes it the gate (a thin read,
  the same JSON keys); `github` (the default) keeps the GitHub-era gate deciding, prints
  `gate-shadow: agree|mismatch(<keys>)`, adds `gate_shadow` to its JSON, posts a `notice` on the job's run log,
  and never passes on a mismatch. A console gate it cannot read passes nothing (the source is unknown); only a
  project still on GitHub Issues keeps the GitHub gate (`gate_shadow: unavailable(tracker-not-cut-over)`).
  `pr merge` obeys that gate and keeps #745's base and head pin; `pr follow-ups` still reads the GitHub reviews.
  `skills/review` takes its target from `JobDto.review` (`target: payload`); the derived target stays as a fallback
  for one release. **Breaking (scripts):** `backlog job`'s `review` now comes from `JobDto.review`, not `payload`.
  The gate's golden fixtures are vendored from team-console `libs/worker/gate/fixtures` (#1103) and replayed by
  `tests/test_gate_parity.py` against `ptlib/review.py` and `pr gate`; CI diffs them at the lock.
  `tests/contract/console.lock` is bumped to team-console `44e8ad1c` with the tracker fixtures re-vendored
  (team-console#1129).
- **Feature: a console run reviews and merges by itself (team-console#1041, #633 slice 1c).** New
  `pr request-reviews N --roles qa,reviewer[,security] [--note TEXT]` (`POST …/prs/:number/reviews`, #612): one
  `review` job per role, bound to the head SHA the console holds; roles, the number and the note are checked
  before the request, and the route's refusals (`review-request-role`, `review-lineage`, `pull-request-not-found`,
  `pull-request-not-open`, `job-exists`, `access-source-hosted`, `review-request-invalid`, `body-secret`,
  `pull-request-number`) are one explained line with exit 1. New headless skill `review`: one role on one PR in its
  own session, following `agents/qa|reviewer|security.md`, posting the Stage A verdict with
  `pr review N --commit <head_sha>`, triaging per `reference/workflow.md` and listing follow-ups under *Follow-ups
  to file* (a review job may not create items); read-only on product code, no Agent tool, no `runlog`. While
  JobDto carries no payload it derives its PR and head from console and GitHub state, never from text.
  `orchestrate` now requests the verdicts `pr gate` says are missing and ends `next: review`; the step woken after
  the reviews runs the gate, merges on a pass (`pr merge --method squash`, `backlog move N done`) and files the
  follow-ups. The 1b review guard becomes a loop bound: a review that already ran on the same PR, head and role is
  not requested again, and without a payload a step after a `review` step requests nothing until it made
  progress. `backlog job`/`children` print a review job's `review` (`{pr, head_sha, role}`, null while the console
  does not send it); `children --previous` adds `first_step` and `previous_found`. `orchestrate` dispatches before
  it moves the item `in-progress`. One `pages()` serves item and job lists. `tests/contract/run-local.sh` runs a
  console run to the merge on `wrangler dev` with the runner's real finish route (a key enrolled for the run) and
  `tests/contract/github-mock.py` standing in for GitHub.
- **Feature: console-driven runs, the plugin side (team-console#1040, #633 slice 1b, ADR 0010).** Two headless
  skills the runner launches: `orchestrate` (one step of a console run: reads its job and the run, merges what
  passed `pr gate`, dispatches developers as `task` jobs, writes the owner summary in the console's
  `team_config.language` and ends its final message with `next: children|review|owner|done`) and `task` (one
  developer item: follows `agents/fullstack-dev[-light|-heavy].md` by the job's role in its own session, one PR,
  `pr link-pr`, `backlog move N qa`, or `blocked --reason`). Neither uses the Agent tool, `runlog` or GitHub
  Issues. New `backlog job` (`GET …/jobs/$TC_JOB_ID`, plus the run for a step), `backlog dispatch N --role
  dev|dev-light|dev-heavy --base dev|stage|main --branch-prefix feature|fix|hotfix|chore [--pr N]` (`POST
  …/jobs/$TC_JOB_ID/children`, input checked before the request) and `backlog children [--state S]
  [--previous]`; the console's refusals (`child-role`, `child-parent-not-live`, `child-not-own-job`, `job-exists`,
  `role-disabled`, `child-job-invalid`) are one explained line with exit 1, a missing or malformed `TC_JOB_ID`
  too. `backlog next`'s `team_config` gains `language`. `reference/run-protocol.md` has a *Headless step*
  section; `tests/contract/run-local.sh` a console-run section (Start → step → child → PR link → Stop on
  `wrangler dev`, the runner's claim stood in for with SQL, `TC_CHECKOUT`). Needs the slice-1a runner PR (`TC_JOB_ID` in the job env, the Agent tool off, `next` read into
  `metrics.next`), which is not on team-console `dev` yet.
- **Chore: bump `tests/contract/console.lock` to team-console `28d7ef77` (#1046/#1047/#1048).** Re-vendored
  `tests/contract/fixtures/tracker` (new `children.*`, `orchestration.*`, `cancel.*`; the rest reformatted by
  team-console#814, same JSON) and `team-config` (reformatted; `claim.with-config` gained the claim's `scope`, which
  the plugin does not read). The fixture replay now serves one fixture at a
  time, since `children.exists`/`children.parent-not-live` and the `orchestration.*` pairs differ only by the
  console's state.
- **Feature: project `security_paths` in `.product-team/project.yml`.** A top-level list of globs (same syntax as
  `review.code_paths`) whose change makes `pr security-check` / `pr gate` require SECURITY, with
  `project security path (<glob>): <path>` as the reason. It adds to the built-in rules and never removes one, and
  it is read from the PR's base branch only, so a PR cannot drop its own requirement (team-console#788: the runner
  workflow template and its renderer). A base branch it cannot read or a list it cannot parse requires SECURITY
  (fails closed). No key: behaviour unchanged.
- **Chore: bump `tests/contract/console.lock` to team-console `a62056a2` (PR #777).** Re-vendored the team-config
  fixtures `get.recommended.json`, `put.changed.json`, `reset.economy.json`, `revisions.list.json` and
  `revisions.get.json`, which gained `reason` and `createdByName` additively. The plugin still reads only the nested
  `resolved` view (`scripts/ptlib/teamconfig.py`), so no plugin code changed.
- **Chore: bump `tests/contract/console.lock` to team-console `122e37a9` (PR #765).** Re-vendored
  `tests/contract/fixtures/team-config/get.recommended.json`, `put.changed.json` and `reset.economy.json`, which
  gained three members (`updatedByName`, `canManage`, `subscriptionBlocked`) on the GET/PUT/reset envelope. The
  plugin's team-config check (`scripts/ptlib/teamconfig.py`) only reads the nested `resolved` view, which these
  fixtures carry unchanged, so no plugin code changed.
- **Fix: `slot-context --offline` refuses inside a console job** instead of reading `sprint.freeze_days` from
  `.product-team/project.yml`, which the PR's own branch could otherwise set (team-console#742, threat model T10).
  Exit 1, one reason line, the same style as the other team-config refusals; no skill or agent passes `--offline`
  today, so this closes a latent path rather than changing current behaviour.
- **Fix: `pr merge` refuses on a base retarget between the gate and the merge call.** `pr gate` (and the
  `--ci-only` check) now pin the base and head sha they judged; `pr merge` re-reads the PR right before the
  `PUT …/merge` and refuses if either moved, closing the window where a PR author could retarget the base after
  the gate judged it on the old one (team-console#745).

## 0.12.0-pre.2

A pre-release, like `0.12.0-pre.1` below, with everything in it plus the team console's team configuration
(geeera/team-console ADR 0009, team-console#686 and #683). The same rules hold: it is not promoted to `0.12.0`
until team-console's Phase 6 and the owner's own OK, and a product moves to it only with its own console cutover.

- **Breaking: inside a console job the team config is the console's.** `backlog next`, `pr gate` and
  `slot-context` read `GET …/team-config/resolved` once per run (team-console ADR 0009 d.12): caps and freeze days
  come from its `caps` and `sprint`, the gate policy from its `gates`, and a development tier whose developer role
  the owner switched off folds to `dev` (`tier_notes` says so); an `agent:<name>` item of a switched-off role is
  skipped with the reason. `backlog next` and `slot-context` report the revision they used under `team_config`
  (`source`, `revision`, `disabled_roles`, `drift`), `pr gate` also under `policy.source` / `policy.revision`.
  `slot-context --offline` makes no console call and reads `project.yml` as before.
- **Breaking: these reads fail closed.** A resolved view the console does not answer (any 4xx/5xx, a timeout), or
  one the plugin's own check refuses (no or another `schema`, no `revision`, a key outside `team-config/v1`, a
  value outside its allow-list or bound, a `code_paths` glob the gate cannot match), stops `backlog next` and
  `slot-context` with exit 1 and makes `pr gate` (and so `pr merge`) refuse to judge, each with one reason line
  that names the status and problem type or the refused path, never the console's text. There is no fallback to
  `project.yml` (threat model T9/T10).
- **New `project.yml` key `tracker: github | console`**, read by `pr gate` from the PR's **base** branch (like
  `team.reviewer_logins`), never from the PR head or the working tree. Absent or `github`: outside a job `pr gate`
  / `pr merge` are the 0.11 gate on the base branch's `review:` block. Any other value, or a second key, is a
  refusal. Inside a job the console's view applies whatever the key says.
- **Breaking for console-tracker projects: `pr gate` outside a console job refuses to judge** (team-console#683).
  With `tracker: console` on the base branch the gate policy is the owner's, and a local or hub run has no
  owner-scoped way to read it, so `pr gate` / `pr merge` without `TC_API_URL`, `TC_JOB_TOKEN` and `TC_PROJECT`
  answer `passed: false` with that reason instead of reading `project.yml`'s `review` block, which any merged PR
  can edit. `pr merge --ci-only` is unchanged. **Migration**: a project's cutover PR adds `tracker: console` to
  `.product-team/project.yml`; from then on feature PRs merge from a console job (the orchestrator's). Removing the
  key later is itself a PR judged by the console's gate inside a job (a change to `project.yml` needs SECURITY).
- Refusal lines quote no console text: a problem `type` outside `[a-z0-9-]` is shown as `problem`, a `field` only
  when the plugin itself names a missing `TC_*` variable, and every problem string the client keeps (`title`,
  `detail`, `field`, `reason`, `kind`) has its control characters and line separators replaced by spaces, so a
  console answer can never add a line to what an agent reads (threat model T9).
- **`project.yml`'s `review`, `caps`, `sprint` and `owner.language` are import-only on a console-tracker
  project** (ADR 0009 d.11): the owner imports them once in Settings › Team. When they differ from the console,
  the command warns once on stderr and lists the keys under `team_config.drift`; it never acts on them.
  `templates/project.yml` says so and deprecates `review.qa|reviewer: never` (the console drops it; its import
  reads it as `code`).
- **`pr review-context --role reviewer|qa|security`** answers how much a reviewing agent reads: `diff` (`pr diff`,
  `pr files` and the item's criteria only) for the reviewer when the team config sets
  `cost.reviewer_context: diff` under `api_key`, `repo` otherwise and whenever in doubt. QA and security are
  always `repo` (threat model T11); `agents/reviewer.md`, `qa.md` and `security.md` say so.
- `tests/contract/console.lock` moves to team-console `1b71c84` and vendors `apps/api/fixtures/team-config/*.json`
  next to the tracker fixtures; the `fixtures` CI job diffs both directories. `tests/test_teamconfig.py` replays
  them through the plugin's check.

## 0.12.0-pre.1

A pre-release: tracked separately from `stable`, for products already running against the team console
(geeera/team-console ADR 0006, architect note on team-console#436 and its 2026-11-14 refresh). It is not promoted
to `0.12.0` until team-console's Phase 6 and the owner's own OK; do not vendor it into a product before that
project's own console cutover — on `github` the tracker is still GitHub Issues and every script in this release
assumes the console instead. `vendoring.parse_version` now accepts this `X.Y.Z-pre.N` shape (sorted below the
release it precedes: `0.12.0-pre.1 < 0.12.0-pre.2 < 0.12.0`).

- **Breaking: the backlog is the team console, not GitHub Issues.** `backlog`, `inbox`, `slot-context` and
  `sprint-metrics` read and write the console's tracker API (`GET/POST/PATCH /api/v1/projects/:slug/...`) through
  `scripts/ptlib/console.py`, never GitHub Issues or `gh`. A console job gets its settings from `TC_API_URL`,
  `TC_JOB_TOKEN`, `TC_PROJECT`, and optionally `TC_RUNNER_SOCKET` (the runner's Unix socket proxy) and
  `TC_CONSOLE_URL` (console links); a script run outside a console job fails closed, naming the missing variable,
  never guessing one from `gh`. **Migration**: a product adopts this release only after its own cutover to the
  console (team-console's `backlog init` output: no items on it until then); until then stay on `0.11.0`.
- **Breaking: `backlog answer` is retired.** Owner decisions are rows only the owner's console identity writes
  (ADR 0006); the team records its own reasoning with `backlog decide` and links the item instead. `backlog
  answer N` now always exits 2, printing the item's console URL, so a skill that still calls it fails loudly
  instead of silently doing nothing.
- **Breaking: `backlog request-done` takes `--request-id`, not `--comment-id`.** Owner requests to the PM
  (0.11.0, ADR 0005) are console rows now, not issue comments with a JSON marker; `backlog requests` lists each
  with its `request_id`, and `backlog request-done N --request-id ID --result applied|declined [--text REASON]`
  answers it. `team.console_app_slugs` and the comment-marker protocol from 0.11.0 no longer apply once a
  project's requests come from the console.
- **Breaking: `inbox update` is a no-op.** The console renders "Needs you" from its own rows (decision 12); the
  subcommand stays only so a skill's run step that still calls it gets `{"updated": false, "reason": "..."}`
  instead of failing. `inbox show` and `digest show`/`send` are unchanged in shape, sourced from `GET
  …/projects/:slug/inbox`.
- **Breaking: `backlog init` is read-only.** The console seeds the plugin's builtin labels at cutover; only the
  owner adds a missing one there. `backlog init` now only reports `created: []`, `kept`, `missing` and exits 1
  naming what is missing — it never writes a label itself (the pre-console behaviour).
- **Breaking: a PR names its items by key, not just by number.** `pr security-check` and `pr gate` read every
  item a PR names from the console — the head branch's key (`feature/tc-412-…`) as well as `Closes TC-412` /
  `Fixes #412` in the title or body. A branch cut before this release (numeric-only) still resolves by the
  `Closes #N` / `Fixes #N` text; name the key too once the item lives on the console.
- A job never creates an item past `proposed`, never approves or moves one out of `proposed`, and an approved
  item's title/body is frozen for a job (team-console#452/#462): `backlog create`, `backlog move approved` and an
  edit after approval are refused with the reason and the console link, never silently dropped. A team decision
  with a secret in its text is refused (`body-secret`); `backlog decide` refuses to record a new decision past an
  open owner `/reject` of the last one unless it names that decision with `--handles-reversal`.
- `backlog next`/`list` follow the console's own queue order (`(rank, number)`, `items.rank`, team-console#456)
  instead of issue number; `backlog queue N first|up|down` (PM only) reorders it to honour an owner `priority`
  request (ADR 0005).
- The console client (`scripts/ptlib/console.py`) now refuses, instead of hanging or trusting a bad peer
  (team-console#616): an answer over the size cap (`answer-too-large`, never retried), a malformed `ETag` the
  console returned or a malformed `If-Match` about to be sent (`unexpected-answer` / `etag-invalid`), a header or
  path `http.client` itself refuses (`request-invalid`, without quoting the value), and a runner socket that is
  not this user's or not a socket at all (`socket-untrusted`). These are new refusals a job may now see from a
  call that previously hung or went through unchecked.
- `tests/contract/console.lock` pins the team-console commit the vendored fixtures
  (`tests/contract/fixtures/tracker/*.json`) were copied from; a `fixtures` CI job checks out team-console at
  that commit and fails the build if its `apps/api/fixtures/tracker` no longer matches the vendored copy.
  `tests/contract/run-local.sh` runs the plugin's scripts against a real local console (`npx nx serve api`) with
  every job role's local-job stand-in token, for anyone changing this contract to verify by hand; its output is
  not part of CI (the console is a sibling checkout, not something this repository's own pipeline builds).

## 0.11.0

- **Owner requests to the PM** (geeera/team-console ADR 0005). The team console lets the owner ask the PM to move
  an issue to the current or next sprint or back to the backlog, or up or down the queue; it posts one comment on
  the owner's token whose first line is `<!-- pt-owner-request {"kind":"sprint","target":"next","v":1} -->`
  (`kind` `sprint` → `target` `current` | `next` | `backlog`, or `priority` → `direction` `up` | `down`).
  `backlog requests [--milestone M|current|none] [--days 30]` lists the pending ones; `slot-pm` and `pm` read them
  when they plan, apply each within the caps and the freeze rule or decline it with the reason, and answer every
  one with `backlog request-done N --comment-id ID --result applied|declined [--text …]`, which posts
  `<!-- pt-owner-request-handled {"comment_id":ID,"result":"applied","v":1} -->` as the team's identity (never
  with the owner's token; refused when the agents act as the owner's login; `declined` needs the reason). A
  request is advice, not an owner command: it never approves scope, changes a status or moves work in progress.
- **Who a request counts from.** Only the exact first line with the canonical JSON (sorted keys, no spaces, no
  other fields, `v: 1`) is a marker; the request and handled parsers never match each other's line
  (`scripts/ptlib/ownerrequests.py`, golden fixtures in `tests/fixtures/owner-requests.json`). A request is
  honoured only when the owner wrote it, nobody ever edited it (the owner's own edits included; REST-only:
  `updated_at == created_at`), its `performed_via_github_app.slug` is one of `team.console_app_slugs`, compared
  exactly, and no agent in the session can write as the owner (`gh.acts_as_owner` false — the fallback until
  GitHub is verified to set the app on user-to-server comments). An owner-authored marker without the app (the
  owner's `gh` token, a PAT, an agent holding either) is ignored. The newest honoured request on an issue replaces
  older ones; it is pending until the team's own identity — never the owner's login — posted an unedited handled
  marker for its `comment_id` after it. Requests older than `--days` are ignored ("older than the lookback"); one
  run reads at most 25 issues with requests (owner-written console requests first, then the newest), and reports the rest under `truncated`. Every marker
  that does not count is listed under `ignored` with the reason. Works without GraphQL.
- New optional `project.yml` key `team.console_app_slugs` (app slugs, not `[bot]` logins; an unreadable list is
  an error). It is the trust root for requests, so it is read from the repository's **default branch** through
  the API, never from the working tree (`project.text_on_branch`, now shared with `pr gate`'s base-branch read).
  `backlog comment` refuses a body that starts with either marker.
  **Migration** (only for products that use the team console): add `console_app_slugs: [team-console-<env>]`
  under `team:` for each console environment that writes to the repository, through a PR to the default branch.
  Without it no request is honoured and `backlog requests` says why.

## 0.10.3

- **Fix: scheduled runs work without GitHub's GraphQL API** (every team-console cloud routine since 0.10.1 ended
  with `runlog start` → `unverified`: Claude Code cloud sessions answer `POST /graphql` with HTTP 403 "GitHub
  GraphQL is not available from Claude Code sessions; use the REST API", and the scripts read edit history there).
  `ptlib/gh.graphql` recognises that 403 (`gh.GraphqlUnavailable`), remembers it for the process and stops
  asking; every reader of edit history (`runlog`, `backlog answers`/`reversals`/`decide`/`vanished`, `brief`,
  `demo-page decisions`) then runs in **REST-only mode**: a comment counts only when REST shows it was never
  edited (`updated_at` exactly equals `created_at` — the former two-second slack is gone, with or without
  GraphQL, since an edit made within it would have counted), every edited one is untrusted — whoever edited it,
  the owner included — and an issue body is never an owner statement (`body.owner_statement: false`, `body:
  null`, with the reason; REST cannot clear a body, whatever its timestamps say). The output says `history:
  rest-only` with `history_error`. `runlog start` no longer answers `unverified` (the decision is gone;
  `overlap`/`paused`/`pause`/`proceed` remain).
- **The run log is append-only.** `runlog finish` posts a second comment for the run instead of editing the
  `started` one; `parse_runs` merges the trusted entries of a run id (latest wins, `at` is the start). An entry
  that cannot be trusted (edited, with no edit history to vouch for it, or edited by an outsider) supplies
  nothing: it never creates a run and never changes a run's start, slot or state; it only flags the run of the
  same id it postdates (`trusted: false`), whose effective state is then `unknown` once ended — not a failure,
  and a streak-breaker, so an old edited entry can never pause the team for good — while a run still `started`
  stays in progress (the overlap guard holds). `runlog stats` counts `unknown` runs separately.
  **Migration**: none to do. Logs written before 0.10.3 (e.g. team-console #22) hold in-place-edited entries;
  they still parse and count as before where GraphQL works, and are not runs in cloud sessions (only the
  never-edited entries are — a run that died on the usage limit counts as failed, as always, so a log whose
  last three unedited entries are dead runs pauses once; `/resume` lifts it). `brief mark` is append-only too
  (one marker per conversation, the latest counts).
- `inbox update` pins the "Needs you" issue best-effort: without GraphQL it warns on stderr, reports
  `pinned: false` and the run goes on (the issue is found by its label).
- `backlog vanished` and `backlog answers` report `history` (`graphql` | `rest-only`); an edited owner command is
  rejected with "write the command again in a new comment" appended to the reason.
- `reference/identities.md` and `reference/run-protocol.md` describe the cloud constraint and the REST-only rule.

## 0.10.2

- **Proportional reviews.** A new `review:` block in `.product-team/project.yml` says which verdicts a PR needs:
  `qa` and `reviewer` are `always`, `code` (only when the PR changes a path matching `code_paths`) or `never`;
  `max_rework_rounds` is guidance for orchestrators on rework rounds for non-blockers (reported by `pr gate`, not
  enforced by it). `pr gate` / `pr merge` read the block from the PR's **base** branch (`ref=refs/heads/<base>`),
  like `team.reviewer_logins`, so a PR cannot relax its own gate. `code_paths` globs match case-insensitively,
  ignore a leading `./` and refuse `{a,b}`, `[ab]` and `!negation`; default `code_paths` also cover scripts,
  Terraform, HTML/CSS, Astro/Svelte and build configs. A second `review:` block or key, or an unclosed quote,
  is an error; `#` inside quotes is text. SECURITY is unchanged (`pr
  security-check` decides). `pr gate` now answers `why` (for QA, REVIEW and SECURITY: required or not, and why)
  and `policy`. An unreadable block fails the gate. **No block = the old behaviour** (QA and REVIEW on every PR):
  existing products change only when they add the block. **Migration** (optional): copy the `review:` block from
  `templates/project.yml` and set `code_paths` to the product's source roots; kickoff and adopt now write it
  (`reviewer: code`).
- **Review triage** (`reference/workflow.md` → Review gate; `slot-qa`, `slot-dev`, `qa`, `reviewer`): only a real
  bug, a real vulnerability or an unmet acceptance criterion blocks a merge; everything else is approved and filed
  as a follow-up issue (`kind:finding` / `kind:chore`). After `max_rework_rounds` a PR goes back only for an open
  blocker. `slot-qa` starts only the reviewers `pr gate` requires.
- **Evidence before review**: developers run the real flow end to end (not only unit tests) and paste the evidence
  in the PR body under **How it was verified**; QA treats a behaviour change without it as an unmet criterion.
- **Owner commands are read only from the owner's own prose** (from QA in geeera/team-console): a command counts
  only as the first token of a line (indented by at most three spaces, a tab or NBSPs; a lone `\r` ends a line)
  outside fenced code blocks, inline code, blockquotes and HTML comments. In same-account mode (`gh.acts_as_owner`)
  a comment that starts with a team note header (`**Architect note**`, `**PM grooming**`, … —
  `commands.AGENT_NOTE_ROLES`) or a script marker (`<!-- pt-… -->`) holds no command; with the team app it is
  parsed normally. Every agent now starts its issue comments with its header. `/go-live` is no longer read as
  `/go`. **Breaking** for owners who indent commands four or more spaces or fence/quote them — but never
  silently: `backlog answers` lists every owner comment 0.10.1 would have read a command from and 0.10.2 does not
  under `ignored` with `kind: not_read` and the reason; edited comments there now carry `kind: edited`.
- **Owner commands on pull requests**: the edit-history read (`provenance.fetch`) uses
  `repository.issueOrPullRequest(number:)`, so a PR number is checked like an issue instead of failing; anything
  else still fails closed.
- **HTTP deadline and retry** (`ptlib/gh.py`): every API call has an overall wall-clock deadline, retry included
  (default 90 s, `PT_HTTP_DEADLINE` seconds; a slow trickling answer is cut there, not only a stalled read).
  A `GET` is retried once after a timeout or a 5xx with a short backoff when the deadline leaves room; writes
  (POST, PUT, PATCH, DELETE — GraphQL included) are never retried.

## 0.10.1

- **Security: edited owner comments no longer count** (geeera/team-console#60). GitHub keeps a comment's author when
  someone else edits its body, so anyone with Issues write — the team app, the review app, a collaborator — could
  turn an old owner comment into `/go`, `/approve` or `/resume` and have it read as the owner's. Owner statements
  (`backlog answers`, `backlog reversals`, `demo-page decisions`, the run log's `/resume`, "done" reports) now count
  only when nobody but the owner ever edited them, checked against GitHub's edit history (GraphQL
  `userContentEdits`, `lastEditedAt` + `editor`). Anything edited by another login, by a deleted account, or with
  more history than can be checked is ignored; when the history cannot be fetched only comments the REST timestamps
  show unedited count.
- `backlog answers` adds `ignored` (owner comments with a command that do not count, and why), `done` (verified
  "done" reports; `slot-pm` reads these instead of any `<!-- pt-owner-done -->` comment), `body` (whether the issue
  body is the owner's own words, and who edited it when) and `history_error`. `backlog show` marks edited comments.
- The run log trusts run entries and pause records only when no one outside the team edited them (a pause record
  holds the routine prompts `resume` re-creates). `runlog start` answers `unverified` (exit 3, do no work) when the
  edit history cannot be read — **Breaking** for custom run protocols: treat `unverified` like `paused`.
- The checked text comes from the same GraphQL read as its edit history (REST body only as the fallback), and a
  comment REST shows edited but GraphQL does not is ignored. An edit GitHub reports without history entries counts
  as unchecked. GitHub Enterprise Server without `fullDatabaseId` is read by comment URL instead of failing.
- Team decisions are dated only by decision comments of the team's logins that nobody else edited (`backlog
  reversals`, `brief`), so another Issues writer cannot bury an owner `/reject` under a newer marker. `backlog
  decide` refuses while such a reversal is open unless given `--handles-reversal <comment_id>`; `backlog comment`
  refuses decision markers. `reversals` entries carry `comment_id`.
- The run log is `team.run_log_issue` in `project.yml` (new key; kickoff/adopt write it), else the single
  `team:run-log` issue the team or owner opened; several candidates → every `runlog` command (and `brief`) refuses.
  **Migration**: add `team.run_log_issue: <number>` to `.product-team/project.yml` (`runlog url` shows it). Rotation
  is documented in `reference/schedule-and-models.md`. `brief` reads only the team's unedited run-log entries.
- Deleted owner commands: `runlog finish --acted ISSUE:COMMENT_ID` records the commands a run acted on; the new
  `backlog vanished [--days 30]` (once per run) lists any that were deleted since. `slot-pm` and `demo-apply` pass
  `--acted`.
- Decision comments count only when they start with the marker. `decide --handles-reversal` writes "Answers your
  /reject: <link>" into the decision, and `brief` lists such answers under `answered_rejects`.
- A labelled run-log issue opened by anyone else, or a pinned `team.run_log_issue` not opened by the team or the
  owner, makes the scripts refuse instead of opening a new log.
- Same-account mode is unchanged: the agents are the owner's login there, so their edits look like the owner's
  (`reference/identities.md`, "does not isolate"), and so is anyone holding the owner's credentials, including the
  team console's owner user token.

## 0.10.0

- **Agents on their own GitHub identities** (`reference/identities.md`): an optional **team app** every script and
  push acts as, and a **review app** only verdicts are posted as. Configure with `PT_TEAM_APP_ID` +
  `PT_TEAM_APP_KEY_FILE` / `PT_TEAM_APP_KEY` (base64 or raw PEM) and the same `PT_REVIEW_APP_*` variables. The app
  JWT is signed with the `openssl` CLI; installation tokens are scoped to the product repository and cached until
  shortly before they expire. `GH_TOKEN` / `GITHUB_TOKEN` / `gh auth token` and `PT_REVIEW_TOKEN` keep working when
  no app is configured; a half-configured app is an error, never a silent fallback to the owner's token.
- The app JWT is signed with the `openssl` CLI; an inline key reaches openssl through a pipe and never touches the
  disk; `*_KEY_FILE` paths expand `~`. Processes the scripts start (git, openssl, gh) never inherit
  `PT_*_APP_KEY*`, `PT_OWNER_TOKEN` or `PT_REVIEW_TOKEN`.
- `pr gate` / `pr merge`: with the review app configured only its bot's verdicts count; the gate fails when the
  review bot is the team bot (also caught when the two ids are a numeric id and an `Iv…` client id of one app) or
  when `team.reviewer_logins` lists the team bot. `team.reviewer_logins` is read from the PR's base branch, accepts
  `name[bot]` logins (quote them) and rejects anything that is not a GitHub login. The same-account warning appears
  only when it is same-account.
- Owner answers: only the owner's own comments count. With the team app, `backlog answer` (team chat) posts with a
  dedicated `PT_OWNER_TOKEN` of the owner (never `GH_TOKEN`/`GITHUB_TOKEN`/`gh auth`) and refuses without it.
  `same_account` stays true (fail closed) in any session holding a credential that resolves to the owner.
- `pr commit -m … [git commit args]` commits as the team app's bot (nothing is committed if the bot cannot be looked
  up; `--author` is refused); plain `git commit` without the app. `pr push [--branch B]` pushes only `feature/`,
  `fix/`, `hotfix/`, `chore/`, `backmerge/`, `revert/`, `design/` and `docs/` branches, never forced, straight to
  `https://github.com/<repo>.git` as the app: the token only in `GIT_CONFIG_*` env (never argv, `.git/config` or
  output), global/system git config ignored, repository-local `insteadOf`/`pushInsteadOf` rewrites refused. Where
  only a session git proxy reaches GitHub it fails loudly instead of falling back. Plain `git push -u origin B`
  without the app. Developers, designers, devops, `slot-pm` (self-update) and `slot-qa` commit and push through
  them.
- The run log accepts entries from the team bot on a log opened by the owner, so switching keeps its history.
- Migration (optional): create the two apps and set the variables per the owner checklist; add
  `'<product>-review[bot]'` to `team.reviewer_logins`.

## 0.9.3

- Designs are published by `design-pages.yml` (GitHub Actions → Pages) from `docs/design` after a PR is merged;
  designers commit prototypes and wireframes by PR and never push to `gh-pages` (the first team-console run was
  rightly stopped from doing that).

## 0.9.2

Found in the first scheduled run on geeera/team-console.
- Scripts no longer write `__pycache__` into the product repository (cloud sessions flagged it as untracked and
  spent turns deleting it); the vendored copy also carries its own `.gitignore`.
- `backlog edit N --title/--body-file`: grooming can fix an issue's title and criteria in place instead of adding
  comments; a question's answer line is preserved.

## 0.9.1

- `backlog label N -name` removed nothing and failed: argparse read `-name` as an option. Label removal works again
  (it is used by slot-pm, slot-qa and the design flow).
- A missing `--body-file` is a clear error instead of a traceback.
- Decision policy: tasks only the owner can do are `kind:chore` + `needs:owner` (answered "done"), not questions.

## 0.9.0

- **Team chat** (SPEC decision 17): the owner talks to the team in one pinned Claude Code session per product
  instead of GitHub issues. "What's new" gives a briefing of what changed since last time and walks through the
  owner's decisions one at a time; plain answers ("да", "нет, потому что…") are written as the commands the team
  reads, marked as given in the chat; requests for work become issues. `team-chat` skill, `scripts/brief`,
  `backlog answer`. `kickoff` and `adopt` walk the owner through creating the chat; the digest points to it.
- Answers are typed by item: questions and designs take approve/reject, the demo issue go/no-go/override, action
  items (accounts, secrets, local work) only "done" — never an approval. Each answer quotes the owner's words, is
  written on one line (no smuggled commands), and only on an open item waiting for the owner. Scheduled runs never
  call `backlog answer`. The briefing counts runs that died as failed and marks up to the brief the owner heard.

## 0.8.0

- **Decision policy** (`reference/decision-policy.md`): the owner decides only money, scope, release, access,
  legal and design approvals. `backlog create --kind question` requires `--owner-category` and `--ask` (the answer
  line, first in the issue) and refuses anything else; `backlog decide` records a team decision (`team-decided`,
  FYI in the digest, reversible with `/reject`); `backlog ask` fixes existing questions. `slot-pm` re-triages open
  questions and closes the team's own.
- **Daily digest to the phone**: `owner-digest.yml` + `scripts/digest` send the pinned inbox through Telegram or ntfy
  every morning, and at once on demo day. Needed because GitHub never notifies you about comments made with your
  own account — which is how the agents write.
- **Inbox**: answer line per question, "Decided by the team (FYI)", owner language (`owner.language: ru`).
- `backlog reversals`: team decisions the owner answered with `/reject`; `slot-pm` reopens them.
- `scripts/workflows run FILE`. New labels `owner:*`, `team-decided`. Run `backlog init` once; add
  `owner-digest.yml` and one digest channel (owner checklist).
- **Breaking** — `backlog create --kind question` now requires `--owner-category` and `--ask`. Existing questions
  keep working; `slot-pm` adds the answer line to the ones that stay the owner's.

## 0.7.0

- **Pause and resume by asking.** `pause` (the owner says "pause development") switches off this repository's
  routines and scheduled workflows (e.g. Renovate), labels the run log `team:paused` and records exactly what was
  switched off; `resume` ("продолжим") switches that back on, re-creates a routine deleted meanwhile, proposes a
  new sprint when every sprint is in the past, and lifts the pause. Routines are disabled, not deleted — the API
  cannot delete them, and disabled routines use no quota.
- `runlog pause | pause-record | resume`, `scripts/workflows list | disable | enable`.

## 0.6.0

Fixes from the storify security review (geeera/storify#89–#92) and two REVIEW findings.

- **Self-update is verified against git, not trusted.** `pr merge --ci-only` on a `chore/product-team-*` PR fetches
  the PR head (it must equal the sha being merged), diffs its tree from the merge base, fetches the plugin commit
  named in the manifest, reads the version from that release's `plugin.json`, requires the tag `v<version>` to
  point at it, requires it to be newer than the installed version (and equal to a pinned `plugin_ref`), and then
  requires every changed path to be a regular file with exactly the release's blob and mode. Files only the old
  install had may only be deleted; `.claude/settings*.json` anywhere is never accepted. Branch operations also
  require the head branch to live in this repository.
- **`security-check` covers agent tooling and gate config**: any `.claude/` directory, `.product-team/project.yml`,
  `.mcp.json`, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `CODEOWNERS`.
- **`reviewer_logins` accepts YAML block lists** (`- login`); a value that cannot be read now fails the gate
  instead of silently accepting every account.
- When the agents' account cannot be identified, the team assumes it is the owner's (same-account mode).
- **Same-account mode is visible**: `backlog answers` and `pr gate` report it, the inbox keeps a "Security setup"
  item, and a release **go** is then taken only from the demo page or a comment older than the run.
- **Reviewer token**: `pr review` posts as `PT_REVIEW_TOKEN` when present; the owner checklist describes the
  reviewing account and a separate cloud environment for `slot-qa`.
- **Untrusted content**: the run protocol and every agent treat issue/PR text, logs and web pages as data.
  `pm` reads the web and so no longer edits files.
- Self-update PRs must be named `chore/product-team-<version>` and contain only generated files; migrations that
  touch anything else go in a separate reviewed PR.

## 0.5.0

- **Tiers**: the architect sizes every approved issue (`tier:light|standard|heavy`) in `slot-pm`; `backlog next`
  sends it to `fullstack-dev-light` (Sonnet 5), `fullstack-dev` (Opus 5.5) or `fullstack-dev-heavy` (Fable 5.1).
  Guard rails in code: default `standard`; no `light` in the burn window or hotfixes; two failed review rounds
  raise the tier; security-labelled work never on Fable; product specialists keep their own model.
- `sprint-metrics` reports planned, shipped and raised issues per tier.
- New labels `tier:light`, `tier:standard`, `tier:heavy`, `review-failed`, `tier-up`. Run `backlog init` once.

## 0.4.0

- **Team**: `ux-designer` and `ui-designer` replace `designer`; new `reviewer` (code quality, Sonnet) and
  `security` (OWASP, threat models, deep audit, Opus); `qa` keeps acceptance, accessibility and polish.
- **Review gate in code**: `pr gate` / `pr merge` require CI plus `QA:` and `REVIEW:` approvals on the current
  head, and `SECURITY:` when `pr security-check` finds sensitive paths, dependency or CI changes, or a `security`
  label. Branch operations and the self-update PR use `pr merge --ci-only`.
- **Product specialists**: `agent:<name>` routes an issue to the project's own `.claude/agents/<name>.md`.
- New label `ux-spec`. Run `backlog init` once in each product.
- **Migration** — if the product has its own `.claude/agents/` files named `ux-designer`, `ui-designer`,
  `reviewer` or `security`, self-update stops and asks the owner (nothing is overwritten); rename them first.
- Optional `team.reviewer_logins` in `project.yml`: with a separate reviewing account, only its verdicts count.
- **Breaking** — `designer` is gone; self-update removes it. Open issues waiting on a design keep working (the
  next `slot-pm` starts them at the UX step).
- `fullstack-dev` runs on Opus 5.5 in every mode; `fullstack-dev-senior` is removed (self-update deletes it from
  products). `backlog next` always names `fullstack-dev`.

## 0.3.0

- **Cloud runs load the team from the product repository.** `scripts/vendor install` copies agents, skills,
  scripts and references into the product's `.claude/`; cloud sessions load project agents and skills from the
  clone but never install plugins listed in `.claude/settings.json`. `vendor self-update` (first `slot-pm` of the
  day) opens a PR when the `stable` channel moves, so products pick up releases by themselves.
- **No `gh` CLI needed.** Scripts talk to the GitHub REST API with `GH_TOKEN`; new `scripts/pr` covers create,
  view, checks, diff, review, update-branch and merge (merge refuses unless CI passes).
- **Breaking** — in products the skills are `/slot-pm`, `/slot-dev`, `/slot-qa` (project skills), not
  `/product-team:…`. Migration: run `vendor install .` in the product, delete the `product-team` entries from its
  `.claude/settings.json`, point each routine at the product repository only with the new command.
- **Breaking** — `templates/claude-settings.json` is gone (it never worked for cloud runs).

## 0.2.0

- `backlog next`: the development plan is code with tests (`scripts/ptlib/picker.py`) — production defects,
  P0/P1 and release blockers first, then QA rework, then sprint work up to the cap; `needs:*`, unapproved
  designs and missing architect notes are skipped with a reason.
- `hotfix` skill: P0/P1 in production goes `hotfix/*` → `main`, independent QA, back-merge to `stage` and
  `dev`; rollback is a PR or a manual deploy of the previous ref.
- `inbox`: one pinned "Needs you" issue, rewritten by every run.
- Run log records duration and per-run metrics; `runlog stats` and `sprint-metrics` feed the demo.
- Templates: `branch-guard.yml` (an issue for the owner when a protected branch moves without a PR),
  `deploy.yml` (per-environment deploy, rollback trigger, smoke check); `reference/deploy-recipes.md`.
- PRs are brought up to date with their base before QA; conflicts in generated files are regenerated.
- New labels: `architect-note`, `qa:changes-requested`, `needs:local`, `needs:owner`, `in-production`,
  `team:inbox`, `team:guard`. Run `backlog init` once in each product to create them.
- The plugin repository has CI: unit tests and static checks of agents, skills and manifests.

## 0.1.0

- First release: role agents, slot skills, backlog adapter, run log, slot context, demo page.
