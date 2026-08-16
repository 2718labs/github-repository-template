# 2718lab Template Phase 5 Acceptance and Publication Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce current local acceptance evidence, create and push the approved public `2718labs/github-repository-template` repository, apply hash-bound safe configuration and labels, and independently verify the remote from a fresh clone.

**Architecture:** Acceptance runs in two gates. Gate A validates the clean local source commit and generated profile matrix without remote mutation, producing `READY_FOR_REMOTE_ACCEPTANCE`. Gate B proves authentication, target identity, and repository absence; creates/pushes the exact accepted commit; applies label and repository plans; waits for GitHub checks; enables final protection; then re-reads remote state and clones it into an isolated D-drive acceptance root.

**Tech Stack:** uv/pytest/Ruff/Pyright, pnpm/Node/Playwright, Git, GitHub CLI, GitHub REST plan/apply/verify tools, GitHub Actions.

---

## Authorization and stop conditions

The user has approved creation of a public repository at `2718labs/github-repository-template`, pushing `main`, setting it as a template repository, applying the approved safe settings and labels, and verifying it. This does not authorize:

- deletion or replacement of a pre-existing unrelated repository;
- force pushes, history rewrites, label pruning, release/package publication, billing changes, secret creation, or paid app purchase;
- pretending an external GitHub App is active before administrator installation and permission verification.

Stop with `BLOCKED_TARGET_EXISTS` if the remote already exists and cannot be proven to be this task's empty/bootstrap target. Stop with `BLOCKED_AUTHORITY` on insufficient organization rights. Stop with `BLOCKED_DRIFT` if any plan precondition changes between plan and apply.

## Task 1: Complete mother-repository validation and clean-tree acceptance

**Files:**

- Create: `tests/integration/test_mother_repository.py`
- Create: `docs/verification/local-acceptance-protocol.md`
- Create: `docs/verification/README.md`
- Modify: `tools/verify.py`
- Create outside Git: `$env:CODEX_TASK_TEMP\acceptance\local-acceptance.json`

- [ ] Write a failing integration test that invokes `tools/verify.py mother --strict --json` and requires these rule families: manifest, paths, licenses, layer collisions/removals, tokens, profile matrix, issue forms, community docs, bilingual links, metadata, labels, bot ownership, action locks, workflow syntax/security/permissions, release separation, Fun Pack ownership, scripts, and repository cleanliness.

- [ ] Run RED before wiring the aggregate command:

```powershell
uv run pytest tests/integration/test_mother_repository.py -q
```

Expected: aggregate verifier failure or missing required rule families.

- [ ] Implement aggregation without swallowing subprocess results. JSON output must include schema version, source commit, source tree status, rule results, command evidence, started/finished timestamps, and status. A dirty source tree or skipped required rule yields nonzero status. The exact-commit receipt is written outside Git to avoid a self-referential commit hash.

- [ ] Run the full current local checks:

```powershell
uv sync --locked --all-groups
uv run pytest -q
uv run ruff check .
uv run pyright
uv run python tools/resolve_actions.py verify
uv run python tools/verify.py mother --strict --json
git diff --check
git status --short --branch
```

Expected: tests and static checks pass; action tags still match locked SHAs; strict verifier reports `PASS`; diff check is clean.

- [ ] Write the stable acceptance procedure and receipt schema to `docs/verification/local-acceptance-protocol.md`. It explains that the exact current commit receipt lives under the task evidence root and is reported by hash; it does not embed a claimed future commit.

- [ ] Commit the acceptance harness and protocol:

```powershell
git add tools/verify.py tests/integration/test_mother_repository.py docs/verification
git commit -m "test: add full template acceptance matrix"
```

- [ ] From the now-clean committed tree, re-run `tools/verify.py mother --strict --json` and write its actual output to `$env:CODEX_TASK_TEMP\acceptance\local-acceptance.json`. Redact only local absolute paths, preserve the exact current commit and command exit codes, and record the receipt SHA-256 separately. Do not amend the source commit after this run.

- [ ] Record `READY_FOR_REMOTE_ACCEPTANCE` only when `git status --porcelain` is empty and the accepted commit is fixed.

## Task 2: Validate every generated profile in isolated targets

**Files:**

- Create: `docs/verification/generated-profile-matrix.md`
- Create: `tests/integration/test_generated_commands.py`
- Create outside Git: `$env:CODEX_TASK_TEMP\acceptance\generated-profile-matrix.json`

- [ ] Add a parameterized acceptance driver that creates targets only under `$env:CODEX_TASK_TEMP\generated-acceptance`. It must never reuse a mutable dependency/build directory across profiles.

- [ ] Execute these cases:

```text
python + default packs + AGPL
python + no packs + MIT
python + automation-max + Apache-2.0
astrbot + default packs + AGPL
astrbot + no packs + AGPL
node + default packs + AGPL
node + no packs + MIT
node + automation-max + Apache-2.0
web + default packs + AGPL
web + no packs + MIT
web + automation-max + Apache-2.0
```

Also execute the two illegal AstrBot MIT/Apache cases and require failure before target creation.

- [ ] For each successful target run generated-state verification and its real profile commands. Use isolated `UV_CACHE_DIR`, pnpm store, pytest temp, and Playwright browser cache roots per case.

- [ ] Run the browser smoke test for Web on the available host. If Windows browser installation is unavailable, retain the exact `BLOCKED_ENVIRONMENT` evidence and require the remote Ubuntu Playwright job to pass before final remote acceptance.

- [ ] Normalize actual command/exit/duration results into `$env:CODEX_TASK_TEMP\acceptance\generated-profile-matrix.json`, including skips and environment blockers. Commit `docs/verification/generated-profile-matrix.md` as the stable case/command contract plus the latest external receipt hash. Never record an unavailable runtime as a pass.

- [ ] Run focused acceptance:

```powershell
uv run pytest tests/integration/test_generated_commands.py -q
uv run python tools/verify.py mother --strict
```

Expected: all required local commands pass; browser is either local PASS or explicitly delegated to required remote Ubuntu acceptance.

- [ ] Commit if the matrix report changed:

```powershell
git add tests/integration/test_generated_commands.py docs/verification/generated-profile-matrix.md
git commit -m "test: record generated profile acceptance"
```

- [ ] Re-run Task 1's clean exact-commit gate after this commit and overwrite the external acceptance receipts with current evidence. The latest clean commit supersedes earlier receipt identities.

## Task 3: Perform read-only remote preflight

**Files:**

- Create outside Git only: `$env:CODEX_TASK_TEMP\remote\preflight.json`

- [ ] Capture local identity without mutation:

```powershell
$acceptedCommit = git rev-parse HEAD
$branch = git branch --show-current
$status = git status --porcelain
```

Expected: 40-hex commit, `main`, empty status.

- [ ] Verify GitHub CLI authentication and actor:

```powershell
gh auth status
gh api user --jq '{login: .login, id: .id}'
gh api orgs/2718labs --jq '{login: .login, id: .id}'
```

Expected: authenticated actor and readable `2718labs` organization. Do not print an authentication token.

- [ ] Probe exact target existence:

```powershell
gh repo view 2718labs/github-repository-template --json nameWithOwner,url,visibility,defaultBranchRef,isTemplate
```

Expected for new creation: repository-not-found exit. If it exists, perform only read-only inspection and stop unless its origin/contents prove it is the bootstrap repository from this task.

- [ ] Verify the authenticated actor can create an organization repository using membership/role endpoints. Do not test authority by creating a disposable repository.

- [ ] Verify local remotes:

```powershell
git remote -v
```

Expected: no conflicting `origin`. Preserve any unexpected remote and stop for review.

- [ ] Save a redacted preflight JSON outside Git containing actor, organization, target, accepted commit, clean-tree result, repository-existence result, and authority result. Status must be `PASS` before Task 4.

## Task 4: Create the public repository and push the accepted commit

**Remote mutation:** Creates one public GitHub repository and pushes `main`; this is within the user's explicit approval.

- [ ] Re-check the accepted commit, clean tree, authentication, organization, and target absence immediately before mutation. Compare to the saved preflight; stop on any difference.

- [ ] Create and push using exact target identity:

```powershell
gh repo create 2718labs/github-repository-template `
  --public `
  --description "Deterministic GitHub repository templates and governance automation for 2718lab" `
  --source . `
  --remote origin `
  --push
```

Expected: one repository created, `origin` set to the exact GitHub URL, and `main` pushed. Command submission alone is not success.

- [ ] Independently verify the pushed object:

```powershell
$localHead = git rev-parse HEAD
$remoteHead = git ls-remote origin refs/heads/main
gh repo view 2718labs/github-repository-template --json nameWithOwner,url,visibility,defaultBranchRef,isTemplate
```

Expected: remote head OID equals local head; visibility is `PUBLIC`; default branch is `main`; template flag may still be false until Task 6.

- [ ] Add approved repository topics through `gh repo edit`: `github-template`, `repository-template`, `2718lab`, `astrbot`, `python`, `typescript`, `automation`, `open-source`.

- [ ] If creation succeeded but push failed, do not recreate the repository. Diagnose the existing exact target, push only after identity verification, and preserve all evidence.

## Task 5: Let first-push workflows establish real check identities

- [ ] List runs for the exact pushed commit:

```powershell
gh run list --repo 2718labs/github-repository-template --commit (git rev-parse HEAD) --limit 50 --json databaseId,name,workflowName,status,conclusion,headSha,url
```

- [ ] Wait for required source-repository workflows with bounded polling and user-visible updates at least once per minute. Use `gh run watch RUN_ID --repo 2718labs/github-repository-template --exit-status` for each required run.

- [ ] Treat absent, skipped unexpectedly, timed-out, cancelled, or failed required runs as failures. Inspect logs with `gh run view RUN_ID --log-failed`, reproduce locally, fix via a new RED/GREEN commit, re-run full local acceptance, push, and restart check identity collection on the new commit.

- [ ] Record exact check-run names returned by GitHub; do not guess required-check context names from workflow filenames.

- [ ] Require remote Ubuntu coverage for any locally blocked browser/Linux behavior before proceeding.

## Task 6: Apply labels and safe repository settings from hash-bound plans

**Files outside Git first:**

- `$env:CODEX_TASK_TEMP\remote\labels-plan.json`
- `$env:CODEX_TASK_TEMP\remote\labels-receipt.json`
- `$env:CODEX_TASK_TEMP\remote\repository-bootstrap-plan.json`
- `$env:CODEX_TASK_TEMP\remote\repository-bootstrap-receipt.json`

- [ ] Obtain a token without printing it, scope it only for the current process, and remove it after apply:

```powershell
$env:GITHUB_TOKEN = gh auth token
```

- [ ] Create and inspect the non-pruning label plan:

```powershell
uv run python tools/sync_labels.py plan --repo 2718labs/github-repository-template --out "$env:CODEX_TASK_TEMP\remote\labels-plan.json"
$labelPlan = Get-Content -LiteralPath "$env:CODEX_TASK_TEMP\remote\labels-plan.json" -Raw | ConvertFrom-Json
$labelPlan.operations | Format-Table kind,resource,method,path
```

Expected: create/update/noop only; no delete operation; exact target; reviewed operation count.

- [ ] Apply and re-verify the exact label plan:

```powershell
uv run python tools/sync_labels.py apply --repo 2718labs/github-repository-template --plan "$env:CODEX_TASK_TEMP\remote\labels-plan.json" --expect-plan-sha256 $labelPlan.plan_sha256 --receipt "$env:CODEX_TASK_TEMP\remote\labels-receipt.json"
uv run python tools/sync_labels.py verify --repo 2718labs/github-repository-template
```

Expected: apply and verify pass; unmanaged GitHub default labels remain unless they conflict by canonical name; no pruning occurs.

- [ ] Create the bootstrap repository plan using the exact accepted commit, then inspect every operation:

```powershell
$acceptedCommit = git rev-parse HEAD
uv run python tools/configure_github.py plan --repo 2718labs/github-repository-template --source-commit $acceptedCommit --stage bootstrap --out "$env:CODEX_TASK_TEMP\remote\repository-bootstrap-plan.json"
$repoPlan = Get-Content -LiteralPath "$env:CODEX_TASK_TEMP\remote\repository-bootstrap-plan.json" -Raw | ConvertFrom-Json
$repoPlan.operations | Format-Table kind,resource,method,path
```

Expected: public-safe settings, Discussions, merge settings, security features, and template flag; no branch/ruleset, billing, app install, secret, environment approver, or release operation.

- [ ] Apply and verify the exact repository plan:

```powershell
uv run python tools/configure_github.py apply --repo 2718labs/github-repository-template --plan "$env:CODEX_TASK_TEMP\remote\repository-bootstrap-plan.json" --expect-plan-sha256 $repoPlan.plan_sha256 --receipt "$env:CODEX_TASK_TEMP\remote\repository-bootstrap-receipt.json"
uv run python tools/configure_github.py verify --repo 2718labs/github-repository-template --source-commit $acceptedCommit --stage bootstrap
Remove-Item Env:GITHUB_TOKEN
```

Expected: apply and verify pass. If an account-tier feature is unavailable, status is `PARTIAL` with an exact `manual_required` record; it is not silently omitted.

## Task 7: Record redacted remote evidence without weakening protection

**Files:**

- Create: `docs/verification/remote-bootstrap.json`
- Create: `docs/verification/external-apps.md`

- [ ] Redact the preflight and successful bootstrap plan/receipt data into `remote-bootstrap.json`. Include target URL, visibility, bootstrap commit, label plan hash, bootstrap repository plan hash, operation summaries, verification status, required check names, and timestamp. Exclude tokens, raw headers, workstation paths, private API payloads, and actor email. State explicitly that final protection is applied after this evidence commit.

- [ ] Document each external app as `configured`, `installed-and-verified`, or `pending-admin-install`. Include official install URL, required permissions, billing note, verification procedure, and uninstall/disable fallback. Dosu, Renovate, Gemini Code Assist, DCO, and All Contributors must not be called active from configuration files alone.

- [ ] Confirm the bootstrap plan has not applied branch/ruleset protection, so this final evidence commit can be pushed without a policy bypass. If protection exists unexpectedly, create an evidence branch and PR; do not bypass required human approval.

- [ ] Commit evidence:

```powershell
git add docs/verification/remote-bootstrap.json docs/verification/external-apps.md
git commit -m "docs: record remote repository acceptance"
```

- [ ] Push the evidence commit, wait for its complete required workflow set, and rerun the clean local verifier. Replace the external exact-commit acceptance receipts so they bind to this final `main` commit.

- [ ] Create and inspect the final protection-only plan against that exact head and real check-run contexts:

```powershell
$env:GITHUB_TOKEN = gh auth token
$finalCommit = git rev-parse HEAD
uv run python tools/configure_github.py plan --repo 2718labs/github-repository-template --source-commit $finalCommit --stage protection --out "$env:CODEX_TASK_TEMP\remote\repository-protection-plan.json"
$protectionPlan = Get-Content -LiteralPath "$env:CODEX_TASK_TEMP\remote\repository-protection-plan.json" -Raw | ConvertFrom-Json
$protectionPlan.operations | Format-Table kind,resource,method,path
```

Expected: only the approved main branch/ruleset operations with actual passing check names, one human approval, CODEOWNER review, resolved conversations, and force-push/delete blocks.

- [ ] Apply and verify the exact protection plan, then remove the token:

```powershell
uv run python tools/configure_github.py apply --repo 2718labs/github-repository-template --plan "$env:CODEX_TASK_TEMP\remote\repository-protection-plan.json" --expect-plan-sha256 $protectionPlan.plan_sha256 --receipt "$env:CODEX_TASK_TEMP\remote\repository-protection-receipt.json"
uv run python tools/configure_github.py verify --repo 2718labs/github-repository-template --source-commit $finalCommit --stage all
Remove-Item Env:GITHUB_TOKEN
```

Expected: protection and aggregate verification pass. Keep the exact final plan/receipt under the task evidence root; do not make a new source commit after protection.

## Task 8: Independently pull back and verify the published template

- [ ] Create a fresh acceptance clone under the stable task root; first verify the absolute destination starts with `D:\bun\tmp\codex\2718lab-github-repository-template\` and does not already exist.

```powershell
$clone = 'D:\bun\tmp\codex\2718lab-github-repository-template\remote-clone'
git clone https://github.com/2718labs/github-repository-template.git $clone
```

- [ ] From the fresh clone verify:

```powershell
git -C $clone rev-parse HEAD
git -C $clone branch --show-current
git -C $clone status --porcelain
uv run --project $clone python "$clone\tools\verify.py" mother --strict
```

Expected: exact remote `main` commit, branch `main`, clean clone, strict verifier PASS.

- [ ] Generate at least one Python and one AstrBot fixture from the fresh clone into separate new targets, verify their state digests, and run their focused tests. This proves the pulled template—not the authority checkout—works.

- [ ] Re-read remote state independently:

```powershell
gh api repos/2718labs/github-repository-template --jq '{full_name,html_url,visibility,default_branch,is_template,has_issues,has_discussions,allow_squash_merge,allow_merge_commit,allow_rebase_merge,delete_branch_on_merge}'
gh api repos/2718labs/github-repository-template/labels --paginate --jq '.[].name'
git ls-remote https://github.com/2718labs/github-repository-template.git refs/heads/main
```

Expected: exact public URL, `main`, `is_template=true`, approved feature/merge settings, complete managed label set, and head OID matching the accepted evidence commit.

- [ ] Re-read branch/ruleset and security endpoints with administrator authorization. Confirm required check contexts, review count, CODEOWNER review, conversation resolution, force-push/delete blocks, private vulnerability reporting, secret scanning, and push protection where available for the public organization repository.

- [ ] Re-run `tools/sync_labels.py plan` plus both `tools/configure_github.py plan --stage bootstrap` and `--stage protection` into new evidence files. Expected: zero safe operations in all three plans. A nonzero plan is configuration drift and blocks PASS.

## Task 9: Final status and handoff

- [ ] Assemble final evidence:

```text
local accepted commit
remote main commit
public repository URL
template flag
profile matrix pass counts
remote workflow/check URLs and conclusions
label verification count and plan hash
repository settings verification and plan hash
fresh-clone verification
external app install/permission states
remaining account-tier or human-approval gates
```

- [ ] Report `PASS` only if local and remote commits match, clean fresh-clone verification passes, required GitHub checks pass, labels/settings show zero drift, and no required gate remains. Report `PARTIAL` when the core repository is correct but explicitly optional/admin-installed apps remain pending. Report `BLOCKED` for required branch/security/settings/check failures.

- [ ] Provide the clickable repository URL and exact commit. Explicitly list external apps still requiring administrator installation or billing acceptance; do not collapse them into a generic success sentence.

- [ ] Leave the authority checkout clean. Do not delete the D-drive acceptance clone, plans, receipts, or logs needed for audit unless the user later requests cleanup.
