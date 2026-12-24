#!/usr/bin/env bash
# Exercises the plugin's console-backed scripts against a real, local team-console (team-console#436-P5):
# every job role the console knows (`apps/api/src/auth/job-roles.ts`) reading the tracker, plus a full write
# flow as the roles the route matrix allows. Each call mints its own local-job stand-in token (`Authorization:
# Bearer local-job.<base64url(JSON)>`, team-console `apps/api/src/auth/local-job.ts`) — test/local-only, honoured
# by the console only under its own local bypass (`ENVIRONMENT=local AUTH_MODE=local`).
#
# Not part of CI: the console is a sibling checkout, not something this repository's pipeline can build. Run it
# by hand before a 0.12.0-pre tag; paste its output into the PR body (team-console#436-P5 acceptance criterion).
#
# Bring up the console first (team-console checkout at tests/contract/console.lock, ports packed from
# E2E_PORT_BASE so they stay clear of the console's own e2e range):
#   git worktree add --detach <dir> "$(cat tests/contract/console.lock)"
#   cd <dir> && npm ci
#   npx nx build console
#   npx nx run api:migrate   # fresh local D1 under .wrangler/state (wrangler d1 migrations apply --local)
#   npx wrangler dev --config apps/api/wrangler.jsonc --env dev --port "$((E2E_PORT_BASE))" \
#     --persist-to .wrangler/state --var ENVIRONMENT:local --var AUTH_MODE:local --var GITHUB_MOCK:true \
#     --var OWNER_GITHUB_LOGIN:geeera
# then seed one tracker-cut-over project for TC_PROJECT (slug, key prefix, the plugin's builtin labels) — the
# console has no CLI for this yet (architect note on #436 §1, C3 is fixtures only), so seed it with the same
# `TrackerProjectsRepo.switchTracker` statements the console's own test kit runs (`apps/api/src/testing/
# tracker-kit.ts`), through `wrangler d1 execute --local`. `wrangler dev` needs `dist/apps/console/browser` to
# exist; an empty directory is enough for the API.
#
# The console-run section (#1040) runs when TC_CHECKOUT names that checkout: it stands in for the runner's claim
# with SQL there, and links a PR the GitHub mock serves, so point the project at the mock's repository first:
#   UPDATE projects SET repo = 'geeera/team-console', repo_id = 900001, installation_id = 1001 WHERE slug = 'tc'
# RUN_LOCAL_ONLY=console-run skips the sections before it. The review children (#1105) run behind
# tests/contract/runner-stand-in.py (a job socket that signs with a role key it registers) with real job tokens. The run to the merge (#1041) also starts
# tests/contract/github-mock.py on RUN_LOCAL_GITHUB_PORT (26790) and needs python3 with `cryptography` for the
# runner key that signs the finishes.
set -euo pipefail

: "${TC_API_URL:?set to the running console API base, e.g. http://127.0.0.1:26700/api/v1}"
: "${TC_PROJECT:?set to a tracker-cut-over project slug, e.g. tc}"
export TC_API_URL TC_PROJECT
export TC_CONSOLE_URL="${TC_CONSOLE_URL:-}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPTS="$ROOT/scripts"

# team-console apps/api/src/auth/job-roles.ts JOB_ROLES, verbatim.
ROLES=(pm architect orchestrator dev dev-light dev-heavy qa reviewer security devops analyst scribe ux-designer ui-designer)

token() {
  python3 -c '
import base64, json, os, sys
role, items, job = sys.argv[1], sys.argv[2], sys.argv[3]
claims = {"role": role, "project_slug": os.environ["TC_PROJECT"], "job_id": job or f"run-local-{role}",
          "items": [int(i) for i in items.split(",") if i]}
print("local-job." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("="))
' "$1" "${2:-}" "${3:-}"
}

run_as() {
  local role="$1" items="$2"; shift 2
  echo "--- ${role} (items=${items:-none}): $* ---"
  TC_JOB_TOKEN="$(token "$role" "$items")" "$@"
  echo
}

# RUN_LOCAL_ONLY=console-run runs only the console-run section at the end.
if [[ "${RUN_LOCAL_ONLY:-}" != console-run ]]; then

echo "=== reads: every job role lists the tracker (route matrix: GET …/items admits any role) ==="
for role in "${ROLES[@]}"; do
  run_as "$role" "" python3 "$SCRIPTS/backlog" list
done

echo "=== reads: every job role reads its resolved team config (GET …/team-config/resolved, ADR 0009 d.9) ==="
for role in "${ROLES[@]}"; do
  run_as "$role" "" python3 "$SCRIPTS/slot-context"
done
run_as reviewer "" python3 "$SCRIPTS/pr" review-context --role reviewer
run_as security "" python3 "$SCRIPTS/pr" review-context --role security

echo "=== reads: every job role reads the inbox (GET …/inbox admits a job, #444 §5.6) ==="
for role in "${ROLES[@]}"; do
  run_as "$role" "" python3 "$SCRIPTS/inbox" show
done

echo "=== writes: pm creates a proposed item (#452: a job never creates past proposed) ==="
CREATED="$(TC_JOB_TOKEN="$(token pm "")" python3 "$SCRIPTS/backlog" create --title "run-local smoke item" \
  --kind chore --body "Created by tests/contract/run-local.sh; safe to delete.")"
echo "$CREATED"
NUMBER="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["number"])' <<<"$CREATED")"

echo "=== writes: qa (a non-dev role) asks the owner a question on it ==="
run_as qa "$NUMBER" python3 "$SCRIPTS/backlog" ask "$NUMBER" --owner-category scope \
  --ask "Keep this smoke item or close it?" --commands approve,reject

echo "=== writes: pm records a team decision (a decision comment; refused for dev-light only) ==="
run_as pm "$NUMBER" python3 "$SCRIPTS/backlog" decide "$NUMBER" --body "Approved as a one-off smoke check."

echo "=== writes: dev-light adds a note (comment kind=note, allowed for every role) ==="
run_as dev-light "$NUMBER" python3 "$SCRIPTS/backlog" comment "$NUMBER" --body "Ran the console contract check."

echo "=== writes: pm adds a label ==="
run_as pm "$NUMBER" python3 "$SCRIPTS/backlog" label "$NUMBER" +tier:light

echo "=== writes: pm moves the item in the queue (sprints/queue: owner + pm only) ==="
run_as pm "$NUMBER" python3 "$SCRIPTS/backlog" queue "$NUMBER" up

echo "=== writes: pm closes the smoke item as not planned ==="
run_as pm "$NUMBER" python3 "$SCRIPTS/backlog" close "$NUMBER" --reason "run-local.sh smoke check, cleaning up"

echo "=== reads: pm's next pick no longer offers the closed item ==="
run_as pm "" python3 "$SCRIPTS/backlog" next
fi

# A console run (team-console#1040, ADR 0010): the owner's Start → the step job → a `task` child → its PR link →
# Stop. The local bypass makes a call without Authorization the owner. No runner claims jobs here, so the claim is
# stood in for with SQL on the local D1 (a runner row, the job `running` with a lease and a token hash): set
# TC_CHECKOUT to the console checkout that `wrangler dev` runs from. The child's finish (the runner's route, which
# needs the runner's JWT) and so the wake are not exercised: the console's own specs cover them.
if [[ -n "${TC_CHECKOUT:-}" ]]; then
  echo "=== console run: Start → step → child → PR link → Stop ==="
  d1() {
    (cd "$TC_CHECKOUT" && npx wrangler d1 execute team-console-dev --local --persist-to .wrangler/state \
      --config apps/api/wrangler.jsonc --env dev --command "$1" > /dev/null)
  }
  owner() {  # method path [body]: the local owner, as the browser sends it (Sec-Fetch-Site passes the CSRF check)
    curl -sS -X "$1" "$TC_API_URL/projects/$TC_PROJECT/$2" -H 'Sec-Fetch-Site: same-origin' \
      -H 'Content-Type: application/json' -H "Idempotency-Key: run-local-$(python3 -c 'import uuid; print(uuid.uuid4())')" \
      ${3:+-d "$3"}
  }
  field() {  # keys…: one member of the JSON on stdin (a digit is a list index)
    python3 -c '
import json, sys
value = json.load(sys.stdin)
for key in sys.argv[1:]:
    value = value[int(key)] if key.isdigit() else value[key]
print(value)
' "$@"
  }
  RUNNER=0000000000000000000000RNNR  # a ULID: Crockford base32 has no U
  claim() {  # job id: what the runner's claim sets; the hash names no token anyone holds (unique per job)
    local hash
    hash="$(python3 -c 'import hashlib, sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest())' "run-local:$1")"
    d1 "UPDATE jobs SET state = 'running', runner_id = '$RUNNER', token_hash = '$hash',
        claimed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), started_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
        lease_until = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '+5 minutes') WHERE id = '$1'"
  }
  d1 "INSERT INTO runners (id, account_id, name, public_key_jwk, isolation, version, enrolled_at)
      SELECT '$RUNNER', account_id, 'run-local', '{\"kty\":\"OKP\",\"crv\":\"Ed25519\",\"x\":\"run-local\"}', 'user',
             'run-local', strftime('%Y-%m-%dT%H:%M:%SZ', 'now') FROM projects WHERE slug = '$TC_PROJECT'
      AND NOT EXISTS (SELECT 1 FROM runners WHERE id = '$RUNNER')"

  echo "--- owner: an approved item to build ---"
  ITEM="$(owner POST items '{"title":"run-local console run","body":"Created by run-local.sh; safe to delete.","kind":"chore","status":"approved","labels":[]}')"
  N="$(field number <<<"$ITEM")"; KEY="$(field key <<<"$ITEM")"
  echo "$KEY (item $N)"

  echo "--- owner: Start ---"
  owner POST orchestration/start '{}'; echo
  STEP="$(owner GET orchestration | field liveStepId)"
  claim "$STEP"
  echo "step $STEP claimed (stand-in)"

  as_job() {  # role items job: the stand-in token of that job, with TC_JOB_ID
    local role="$1" items="$2" job="$3"; shift 3
    echo "--- ${role} job ${job} (items=${items:-none}): $* ---"
    TC_JOB_ID="$job" TC_JOB_TOKEN="$(token "$role" "$items" "$job")" "$@"
    echo
  }
  as_job orchestrator "" "$STEP" python3 "$SCRIPTS/backlog" job
  DISPATCHED="$(TC_JOB_ID="$STEP" TC_JOB_TOKEN="$(token orchestrator "" "$STEP")" python3 "$SCRIPTS/backlog" \
    dispatch "$N" --role dev --base dev --branch-prefix feature)"
  echo "$DISPATCHED"
  as_job orchestrator "" "$STEP" python3 "$SCRIPTS/backlog" move "$N" in-progress
  CHILD="$(field children 0 id <<<"$DISPATCHED")"
  as_job orchestrator "" "$STEP" python3 "$SCRIPTS/backlog" children

  echo "--- refusals: a second child for the item (job-exists), a dev job dispatching (child-role) ---"
  as_job orchestrator "" "$STEP" python3 "$SCRIPTS/backlog" dispatch "$N" --role dev --base dev \
    --branch-prefix feature || echo "(exit $?, as expected)"
  as_job dev "$N" "$STEP" python3 "$SCRIPTS/backlog" dispatch "$N" --role dev --base dev \
    --branch-prefix feature || echo "(exit $?, as expected)"

  echo "--- the task child reads itself and links its PR ---"
  claim "$CHILD"
  as_job dev "$N" "$CHILD" python3 "$SCRIPTS/backlog" job
  # `pr link-pr` reads the PR from GitHub and checks it names the item before this console write; here the write
  # alone stands for it. The console checks the PR on the project's repository: under GITHUB_MOCK that is a PR the
  # mock serves (RUN_LOCAL_PR, RUN_LOCAL_PR_HEAD; the defaults are the mock's geeera/team-console #92).
  PR_NUMBER="${RUN_LOCAL_PR:-92}"; PR_HEAD="${RUN_LOCAL_PR_HEAD:-feature/board-ci-state}"
  PR_URL="${RUN_LOCAL_PR_URL:-https://github.com/geeera/team-console/pull/92}"
  link() {
    python3 -c '
import json, sys
sys.path.insert(0, sys.argv[1])
from ptlib import console
number, head, url = int(sys.argv[3]), sys.argv[4], sys.argv[5]
try:
    print(json.dumps(console.link_pr(sys.argv[2], number, url, head)))
except console.ConsoleError as exc:
    print(console.pr_link_refusal(exc) or exc)
    sys.exit(1)
' "$SCRIPTS" "$1" "$PR_NUMBER" "$PR_HEAD" "$PR_URL"
  }
  as_job dev "$N" "$CHILD" link "$KEY"
  as_job dev "$((N + 1000))" "$CHILD" link "$KEY" || echo "(exit $?, item-not-held as expected)"
  as_job dev "$N" "$CHILD" python3 "$SCRIPTS/backlog" move "$N" qa

  echo "--- owner: Stop (hard cancel); the step is no longer live ---"
  owner POST orchestration/stop '{}'; echo
  as_job orchestrator "" "$STEP" python3 "$SCRIPTS/backlog" dispatch "$N" --role dev --base dev \
    --branch-prefix feature || echo "(exit $?, child-parent-not-live as expected)"
  owner GET orchestration; echo

  # A console run to the merge (team-console#1041): Start → step → task child → PR link → the child's and the
  # step's finish wake step 2 → it runs the gate and requests reviews → two review children post their verdicts →
  # their finish wakes step 3 → gate passed → merge → done → the run ends. The claims are SQL stand-ins as above;
  # the finishes are the runner's real route, signed with a runner key made here (needs python3 `cryptography`),
  # so the console's own wake queues every step. GitHub is tests/contract/github-mock.py, serving the console's
  # mock PR (RUN_LOCAL_PR, its head as the console holds it): `pr` never reaches github.com here.
  echo "=== console run to the merge: Start → step → child → PR link → review children → gate → merge ==="
  KEYFILE="$(mktemp)"; MOCK_LOG="$(mktemp)"; MOCK_PID=""
  trap '[[ -n "$MOCK_PID" ]] && kill "$MOCK_PID" 2>/dev/null; rm -f "$KEYFILE" "$MOCK_LOG"' EXIT
  JWK="$(python3 -c '
import base64, sys
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
key = Ed25519PrivateKey.generate()
open(sys.argv[1], "wb").write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()))
raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
print("{\"kty\":\"OKP\",\"crv\":\"Ed25519\",\"x\":\"" + base64.urlsafe_b64encode(raw).decode().rstrip("=") + "\"}")
' "$KEYFILE")"
  # A runner keeps its key for life (a trigger refuses the change), so each invocation enrols a runner of its own.
  RUNNER="$(python3 -c 'import secrets; print("0000000000000000" + "".join(secrets.choice("0123456789ABCDEFGHJKMNPQRSTVWXYZ") for _ in range(10)))')"
  # The finish judges the runner's scope again (#794): this one serves the project by name.
  d1 "INSERT INTO runners (id, account_id, name, public_key_jwk, isolation, version, enrolled_at, project_scope,
                           allowed_projects)
      SELECT '$RUNNER', account_id, 'run-local-review', '$JWK', 'user', 'run-local',
             strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), 'selected', json_array('$TC_PROJECT')
      FROM projects WHERE slug = '$TC_PROJECT'"
  finish() {  # job next: the runner's finish of a held job, `metrics.next` as slice 1a's runner is to send it
    local jwt
    jwt="$(python3 -c '
import base64, json, sys, time, uuid
from cryptography.hazmat.primitives import serialization
key = serialization.load_pem_private_key(open(sys.argv[1], "rb").read(), None)
enc = lambda d: base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).decode().rstrip("=")
now = int(time.time())
head = enc({"alg": "EdDSA", "typ": "JWT"}) + "." + enc({"sub": sys.argv[2], "aud": "team-console:local", "iat": now,
                                                         "exp": now + 120, "jti": str(uuid.uuid4())})
print(head + "." + base64.urlsafe_b64encode(key.sign(head.encode())).decode().rstrip("="))
' "$KEYFILE" "$RUNNER")"
    echo "--- runner: finish $1 (next: ${2:-none}) ---"
    curl -sS -X POST "$TC_API_URL/runner/jobs/$1/finish" -H "Authorization: Bearer $jwt" \
      -H 'Content-Type: application/json' \
      -d "{\"result\":\"finished\",\"summary\":\"run-local\",\"metrics\":{${2:+\"next\":\"$2\"}},\"acted\":true}" \
      | python3 -c 'import json, sys; d = json.load(sys.stdin); print(d.get("state") or json.dumps(d)); sys.exit(0 if d.get("state") == "finished" else 1)'
    echo
  }
  PR_SHA="$(owner GET "prs/$PR_NUMBER" | field headSha)"
  MOCK_PORT="${RUN_LOCAL_GITHUB_PORT:-26790}"
  python3 "$ROOT/tests/contract/github-mock.py" "$MOCK_PORT" geeera/team-console "$PR_NUMBER" "$PR_HEAD" \
    "$PR_SHA" 2>"$MOCK_LOG" &
  MOCK_PID=$!; disown "$MOCK_PID"
  for _ in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$MOCK_PORT/user" && break; sleep 0.3; done
  gh_pr() {  # role items job args…: `pr` as that job, against the GitHub mock, with no identity of this machine
    local role="$1" items="$2" job="$3"; shift 3
    echo "--- ${role} job ${job}: pr $* ---" >&2
    env -u PT_TEAM_APP_ID -u PT_TEAM_APP_KEY_FILE -u PT_REVIEW_APP_ID -u PT_REVIEW_APP_KEY_FILE \
      -u PT_OWNER_TOKEN -u PT_REVIEW_TOKEN GH_TOKEN=run-local-mock PT_GITHUB_API="http://127.0.0.1:$MOCK_PORT" \
      PT_REPO=geeera/team-console TC_JOB_ID="$job" TC_JOB_TOKEN="$(token "$role" "$items" "$job")" \
      python3 "$SCRIPTS/pr" "$@"
    local code=$?; echo; return $code
  }
  live_step() { owner GET orchestration | field liveStepId; }
  # Signed verdicts (#1105): a claimed job with a real job token (tcj_, its hash in jobs.token_hash) behind
  # tests/contract/runner-stand-in.py, which serves the job socket as the runner would — `/ops/sign-verdict` with a
  # role key it registers through `POST /runner/keys`, the API with the token plus the runner's JWT.
  SOCKS="$(mktemp -d /tmp/tc-rl.XXXXXX)"
  trap '[[ -n "$MOCK_PID" ]] && kill "$MOCK_PID" 2>/dev/null; [[ -f "$SOCKS/pids" ]] && xargs kill < "$SOCKS/pids" 2>/dev/null; rm -rf "$KEYFILE" "$MOCK_LOG" "$SOCKS"' EXIT
  claim_token() {  # job: the claim with a real job token; prints the token
    local token
    token="tcj_$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
    d1 "UPDATE jobs SET state = 'running', runner_id = '$RUNNER',
        token_hash = '$(python3 -c 'import hashlib, sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest())' "$token")',
        claimed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), started_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
        lease_until = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '+5 minutes') WHERE id = '$1'"
    echo "$token"
  }
  stand_in() {  # job token [role pr head]: starts the stand-in socket for that job; prints its path
    local folder="$SOCKS/jobs/$1" config="$SOCKS/$1.json" ready=""
    local sock="$folder/sock/tc.sock"
    # The job folder a runner makes: the scripts take the job's id, socket and temp folder from it (ptlib/jobroot.py).
    mkdir -p "$folder/sock" "$folder/tmp"
    [[ -d "$folder/clone" ]] || git clone -q --shared "$ROOT" "$folder/clone"
    python3 -c '
import json, sys
job, token, role, pr, head, api, runner, key, project, out = sys.argv[1:11]
json.dump({"api": api, "project": project, "runner": runner, "runner_key": key, "job": job, "token": token,
           "role": role or None, "pr_ref": f"github:geeera/team-console#{pr}" if pr else None, "head_sha": head or None,
           "audience": "team-console:local"}, open(out, "w"))
' "$1" "$2" "${3:-}" "${4:-}" "${5:-}" "${TC_API_URL%/api/v1}" "$RUNNER" "$KEYFILE" "$TC_PROJECT" "$config"
    python3 "$ROOT/tests/contract/runner-stand-in.py" "$sock" "$config" > "$SOCKS/$1.out" 2>>"$SOCKS/stand-in.log" &
    echo "$!" >> "$SOCKS/pids"  # a file: this function runs in a subshell, whose variables the exit trap never sees
    for _ in $(seq 1 30); do grep -q '^ready' "$SOCKS/$1.out" 2>/dev/null && ready=1 && break; sleep 0.2; done
    [[ -n "$ready" ]] || { echo "stand-in for $1 did not start" >&2; cat "$SOCKS/stand-in.log" >&2; return 1; }
    echo "stand-in for job $1: $(cat "$SOCKS/$1.out") (role key id)" >&2
    echo "$sock"
  }
  sock_pr() {  # sock token job args…: `pr` as a token-holding job behind its socket, against the GitHub mock
    local sock="$1" token="$2" job="$3"; shift 3
    echo "--- job ${job} over its socket: pr $* ---" >&2
    (cd "${sock%/sock/tc.sock}/clone" && env -u PT_TEAM_APP_ID -u PT_TEAM_APP_KEY_FILE -u PT_REVIEW_APP_ID \
      -u PT_REVIEW_APP_KEY_FILE -u PT_OWNER_TOKEN -u PT_REVIEW_TOKEN GH_TOKEN=run-local-mock \
      PT_REPO=geeera/team-console TC_RUNNER_SOCKET="$sock" TC_JOB_ID="$job" TC_JOB_TOKEN="$token" \
      python3 "$ROOT/tests/contract/job-run.py" "http://127.0.0.1:$MOCK_PORT" pr "$@")
    local code=$?; echo; return $code
  }
  sock_backlog() {  # sock token job args…
    local sock="$1" token="$2" job="$3"; shift 3
    echo "--- job ${job} over its socket: backlog $* ---"
    (cd "${sock%/sock/tc.sock}/clone" && TC_RUNNER_SOCKET="$sock" TC_JOB_ID="$job" TC_JOB_TOKEN="$token" \
      python3 "$SCRIPTS/backlog" "$@")
    echo
  }

  echo "--- owner: an approved item, Start ---"
  ITEM="$(owner POST items '{"title":"run-local review and merge","body":"Created by run-local.sh; safe to delete.","kind":"chore","status":"approved","labels":[]}')"
  N="$(field number <<<"$ITEM")"; KEY="$(field key <<<"$ITEM")"; echo "$KEY (item $N)"
  owner POST orchestration/start '{}'; echo
  STEP1="$(live_step)"; claim "$STEP1"; echo "step 1 $STEP1 claimed (stand-in)"
  DISPATCHED="$(TC_JOB_ID="$STEP1" TC_JOB_TOKEN="$(token orchestrator "" "$STEP1")" python3 "$SCRIPTS/backlog" \
    dispatch "$N" --role dev --base dev --branch-prefix feature)"
  echo "$DISPATCHED"; CHILD="$(field children 0 id <<<"$DISPATCHED")"
  as_job orchestrator "" "$STEP1" python3 "$SCRIPTS/backlog" move "$N" in-progress
  finish "$STEP1" children
  owner GET orchestration; echo

  echo "--- the task child links its PR and hands it to review; its finish wakes step 2 ---"
  claim "$CHILD"
  as_job dev "$N" "$CHILD" link "$KEY"
  # The console's mirror of the PR, as the hooks Worker would leave it (#1105): CI green on the head, and a head
  # branch naming the item (the console's gate blocks a head that names no linked item, #537 item 2; the mock's
  # PR branch names none).
  d1 "UPDATE pull_requests SET ci_state = 'success', ci_stale = 0,
      head_ref = 'feature/$(tr '[:upper:]' '[:lower:]' <<<"$KEY")-run-local'
      WHERE project_slug = '$TC_PROJECT' AND number = $PR_NUMBER"
  as_job dev "$N" "$CHILD" python3 "$SCRIPTS/backlog" move "$N" qa
  finish "$CHILD"
  owner GET orchestration; echo
  STEP2="$(live_step)"; claim "$STEP2"; echo "step 2 $STEP2 claimed (stand-in)"
  as_job orchestrator "" "$STEP2" python3 "$SCRIPTS/backlog" children --previous
  gh_pr orchestrator "" "$STEP2" checks "$PR_NUMBER"
  # The roles come from the gate's `missing` only (skills/orchestrate step 2): QA → qa, REVIEW → reviewer, …
  ROLES_MISSING="$(gh_pr orchestrator "" "$STEP2" gate "$PR_NUMBER" | python3 -c '
import json, sys
names = {"QA": "qa", "REVIEW": "reviewer", "SECURITY": "security"}
missing = json.load(sys.stdin)["missing"]
print(",".join(names[m.split(":")[0]] for m in missing
               if m.endswith(": no verdict") or m.endswith(": approved an older commit")))')" || true
  echo "missing verdicts → --roles $ROLES_MISSING"
  REQUESTED="$(TC_JOB_ID="$STEP2" TC_JOB_TOKEN="$(token orchestrator "" "$STEP2")" python3 "$SCRIPTS/pr" \
    request-reviews "$PR_NUMBER" --roles "$ROLES_MISSING")"
  echo "$REQUESTED"
  QA_JOB="$(field jobs 0 id <<<"$REQUESTED")"; REVIEWER_JOB="$(field jobs 1 id <<<"$REQUESTED")"
  echo "--- a repeat while they are live answers the same jobs; refusals: a dev job, an unknown role ---"
  gh_pr orchestrator "" "$STEP2" request-reviews "$PR_NUMBER" --roles qa reviewer
  gh_pr dev "$N" "$CHILD" request-reviews "$PR_NUMBER" --roles qa || echo "(exit $?, review-request-role as expected)"
  gh_pr orchestrator "" "$STEP2" request-reviews "$PR_NUMBER" --roles dev || echo "(exit $?, refused locally)"
  finish "$STEP2" review
  owner GET orchestration; echo
  gh_pr orchestrator "" "$STEP2" request-reviews "$PR_NUMBER" --roles security \
    || echo "(exit $?, review-lineage as expected: step 2 is finished)"

  echo "--- the review children: each reads its target (JobDto.review), signs its verdict through its runner ---"
  echo "--- socket, records the verdict row and posts the GitHub review beside it (#1105) ---"
  for pair in "qa:$QA_JOB:QA" "reviewer:$REVIEWER_JOB:REVIEW"; do
    IFS=: read -r role job verdict <<<"$pair"
    JOB_TOKEN="$(claim_token "$job")"
    SOCK="$(stand_in "$job" "$JOB_TOKEN" "$role" "$PR_NUMBER" "$PR_SHA")"
    sock_backlog "$SOCK" "$JOB_TOKEN" "$job" job
    sock_pr "$SOCK" "$JOB_TOKEN" "$job" view "$PR_NUMBER"
    sock_backlog "$SOCK" "$JOB_TOKEN" "$job" create --kind chore \
      --title "run-local follow-up from $role" --body "A follow-up a review filed; safe to delete." \
      || echo "(exit $?: a review role may not create items; the verdict lists it under Follow-ups to file)"
    echo "--- refusals first: another role's verdict line, another head (nothing is signed or posted) ---"
    sock_pr "$SOCK" "$JOB_TOKEN" "$job" review "$PR_NUMBER" --commit "$PR_SHA" \
      --body "SECURITY: APPROVED" || echo "(exit $?, refused locally as expected)"
    sock_pr "$SOCK" "$JOB_TOKEN" "$job" review "$PR_NUMBER" --commit "$(printf 'f%.0s' {1..40})" \
      --body "$verdict: APPROVED" || echo "(exit $?, refused locally as expected)"
    sock_pr "$SOCK" "$JOB_TOKEN" "$job" review "$PR_NUMBER" --commit "$PR_SHA" \
      --body "$verdict: APPROVED
1. follow-up: run-local review, nothing blocking.

Follow-ups to file:
- chore: run-local follow-up from $role"
    finish "$job"
  done
  echo "--- the console's verdict rows ---"
  (cd "$TC_CHECKOUT" && npx wrangler d1 execute team-console-dev --local --persist-to .wrangler/state \
    --config apps/api/wrangler.jsonc --env dev --json --command "SELECT pr_number, role, verdict, head_sha,
    role_key_id, length(signature) AS signature_chars FROM verdicts WHERE project_slug = '$TC_PROJECT'
    ORDER BY created_at" | python3 -c 'import json, sys; print(json.dumps(json.load(sys.stdin)[0]["results"]))')
  owner GET orchestration; echo

  echo "--- step 3: gate passed → merge → done → the run ends ---"
  STEP3="$(live_step)"; STEP3_TOKEN="$(claim_token "$STEP3")"; echo "step 3 $STEP3 claimed (stand-in, job token)"
  STEP3_SOCK="$(stand_in "$STEP3" "$STEP3_TOKEN")"
  sock_backlog "$STEP3_SOCK" "$STEP3_TOKEN" "$STEP3" children --previous
  gate_view() { python3 -c '
import json, sys
gate = json.load(sys.stdin)
print(json.dumps({k: gate.get(k) for k in ("passed", "required", "missing", "head_sha", "verdicts", "source",
                                           "gate_source", "gate_shadow")}))'; }
  echo "--- gate_source github (the default): the GitHub-era gate decides, the console's is its shadow ---"
  sock_pr "$STEP3_SOCK" "$STEP3_TOKEN" "$STEP3" gate "$PR_NUMBER" | gate_view
  echo "--- the shadow notice on step 3's run log ---"
  owner GET "jobs/$STEP3/events" | python3 -c '
import json, sys
print(json.dumps([e["payload"] for e in json.load(sys.stdin)["events"] if e["kind"] == "notice"]))'
  echo "--- owner: gate_source console; the console's gate (verdict rows) decides ---"
  owner PUT gate-source '{"gateSource":"console"}'; echo
  sock_pr "$STEP3_SOCK" "$STEP3_TOKEN" "$STEP3" gate "$PR_NUMBER" | gate_view
  sock_pr "$STEP3_SOCK" "$STEP3_TOKEN" "$STEP3" merge "$PR_NUMBER" --method squash --delete-branch
  echo "--- the step files the follow-ups the verdicts list (as data) ---"
  # The orchestrator job may create (proposed) items; a review job may not (role-cannot-edit above).
  gh_pr orchestrator "" "$STEP3" follow-ups "$PR_NUMBER"
  as_job orchestrator "" "$STEP3" python3 "$SCRIPTS/backlog" create --kind chore \
    --title "run-local follow-up from qa" --body "Filed from the QA verdict on PR $PR_NUMBER; safe to delete."
  as_job orchestrator "" "$STEP3" python3 "$SCRIPTS/backlog" move "$N" done
  finish "$STEP3" done
  owner GET orchestration; echo
  echo "--- GitHub mock calls ---"; cat "$MOCK_LOG"
fi

echo "=== done ==="
