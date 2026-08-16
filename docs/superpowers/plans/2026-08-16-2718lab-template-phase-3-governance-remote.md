# 2718lab Template Phase 3 Governance and Remote Configuration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make labels, bot ownership, repository settings, and GitHub mutations deterministic, reviewable, idempotent, and receipt-backed without performing live mutations during this phase.

**Architecture:** JSON-compatible YAML governance manifests define desired state and unique writers. A small standard-library GitHub REST client reads live state, while pure planners produce sorted operations. Apply accepts only an exact target and expected plan hash, stops on drift, records redacted receipts, and re-reads state. Unit and integration tests use a local fake HTTP server; live application is reserved for Phase 5.

**Tech Stack:** Python standard library (`json`, `urllib`, `http.server`, `hashlib`), pytest, GitHub REST API contracts, JSON-compatible YAML governance manifests.

---

## Phase boundary

This phase owns `governance/*.yml`, `tools/{sync_labels,configure_github}.py`, `tools/template_tools/{github_api,plans,receipts}.py`, fake API tests, and governance operator docs. It may add generated governance documentation to `blueprint/core/docs/governance`. It must not call a live write endpoint.

## Task 1: Define the canonical label catalog and writer matrix

**Files:**

- Create: `governance/labels.yml`
- Create: `tests/unit/test_label_governance.py`
- Create: `blueprint/core/docs/governance/labels.md`
- Create: `docs/governance/labels.md`

- [ ] Write a failing test that loads `governance/labels.yml`, rejects unknown keys and duplicate case-folded names, validates six-digit lowercase hex colors, requires nonempty descriptions, and proves exactly one writer for every `(target, label)` pair.

- [ ] Require the following catalog. A target of `both` expands to independent `issue` and `pull_request` ownership records.

| Labels | Target | Unique writer |
|---|---|---|
| `type:bug`, `type:feature`, `type:docs`, `type:design-rfc`, `type:research` | issue | `github:issue-form` |
| the same `type:*` set | pull request | `github-actions:semantic-pr` |
| `area:code`, `area:docs`, `area:automation`, `area:governance`, `area:security`, `area:release`, `area:dependencies`, `area:astrbot`, `area:web` | issue | `human:maintainer` |
| the same `area:*` set | pull request | `github-actions:labeler` |
| `status:needs-info`, `status:stale` | both | `dosu` |
| `status:needs-review`, `status:in-progress`, `status:blocked`, `status:ready` | both | `human:maintainer` |
| `priority:p0`, `priority:p1`, `priority:p2`, `priority:p3` | both | `human:maintainer` |
| `size:xs`, `size:s`, `size:m`, `size:l`, `size:xl` | pull request | `dosu` |
| `compat:breaking`, `compat:backward-compatible` | pull request | `human:maintainer` |
| `release:major`, `release:minor`, `release:patch`, `release:skip` | pull request | `human:maintainer` |
| `autorelease:pending`, `autorelease:tagged` | pull request | `release-please` |
| `platform:windows`, `platform:linux`, `platform:macos`, `platform:web`, `platform:astrbot` | issue | `github-actions:issue-field-labeler` |
| the same `platform:*` set | pull request | `human:maintainer` |
| `community:good-first-issue`, `community:help-wanted` | issue | `human:maintainer` |
| `dependencies` | pull request | `renovate` |
| `security-update` | pull request | `dependabot` |
| `resolution:duplicate`, `resolution:invalid`, `resolution:wontfix` | issue | `human:maintainer` |

- [ ] Use stable color families: red for bugs/security/P0/breaking, purple for design/research, blue for areas/docs, yellow for needs-info/stale/P2, green for ready/backward-compatible/community, gray for resolution/skip, and graded size colors. Descriptions must state the subject and writer, for example `Pull request size XL; managed by Dosu.`

- [ ] Run RED:

```powershell
uv run pytest tests/unit/test_label_governance.py -q
```

Expected: missing governance manifest or ownership validation failure.

- [ ] Create `governance/labels.yml` as a JSON object with `schema_version`, `labels`, and `ownership`. Keep labels sorted by name and ownership sorted by target then label. Do not encode deletion policy in individual labels.

- [ ] Render equivalent human tables from the same manifest into mother `docs/governance/labels.md` and generated `blueprint/core/docs/governance/labels.md`; the test must compare normalized rows so either documentation copy drifting from the manifest fails.

- [ ] Run GREEN:

```powershell
uv run pytest tests/unit/test_label_governance.py -q
```

Expected: all label catalog and writer tests pass.

- [ ] Commit:

```powershell
git add governance/labels.yml docs/governance/labels.md blueprint/core/docs/governance/labels.md tests/unit/test_label_governance.py
git commit -m "feat: define canonical labels and ownership"
```

## Task 2: Define bot, permission, and repository-setting contracts

**Files:**

- Create: `governance/bots.yml`
- Create: `governance/repository-settings.yml`
- Create: `governance/action-permissions.yml`
- Create: `tests/unit/test_governance_contracts.py`
- Create: `blueprint/core/docs/governance/automation.md`
- Modify: `blueprint/core/docs/governance/security.md`
- Create: `docs/governance/bots.md`
- Create: `docs/governance/repository-settings.md`
- Create: `docs/governance/remote-apply.md`

- [ ] Write RED tests that require every bot/app to declare: stable id, provider, purpose, authoritative documentation URL, install URL when applicable, requested read/write permissions, owned labels/functions, fallback behavior, verification steps, required billing class, default-enable semantics, and whether install is automated.

- [ ] Encode these responsibilities without overlap:

| Component | Responsibility | Write boundary |
|---|---|---|
| GitHub native security | Code scanning, secret scanning, push protection, dependency review | security findings only |
| Dependabot | alerts and security update PRs | security PR plus `security-update` |
| Renovate | scheduled version and GitHub Action update PRs | dependency PR plus `dependencies`; vulnerability-alert handling disabled |
| Dosu | Q&A, needs-info/stale/size labels, documentation-drift comments, issue stale handling, voting | issues/PR comments and owned labels; no code, merge, or close of PRs |
| Gemini Code Assist | PR summary and advisory review | review/comment only |
| Actions Labeler | `area:*` labels on PRs | owned area labels only |
| Issue-field labeler | platform labels parsed from structured issue field | owned issue platform labels only |
| Semantic PR classifier | `type:*` PR label from validated Conventional Commit title | owned PR type labels only |
| Release Please | release-candidate PR/changelog and autorelease labels | release PR and owned labels; no production publish |
| DCO | sign-off status | check result only |
| All Contributors | explicit maintainer-command updates | contributor files only after explicit command |
| Fun quality bot | one update-in-place PR comment | its own marker-delimited comment only; nonblocking |

- [ ] Set external-app semantics to `configured_by_default=true`, `installed_by_ordinary_apply=false`, and an acceptance state of `pending` until an administrator installs it and a permission probe matches. Gemini must declare `billing_class: provider-account-required`; ordinary apply must never change billing.

- [ ] Set repository intent: public, `main`, Issues/Projects/Wiki disabled or enabled exactly as approved (`Issues=true`, `Discussions=true`, `Projects=false`, `Wiki=false`), squash merge enabled, merge/rebase commits disabled, delete branch on merge enabled, private vulnerability reporting enabled, and template flag enabled only at final publication.

- [ ] Set main protection/ruleset intent: PR required, one approving human review, CODEOWNER review for owned paths, required conversations resolved, required checks, signed-off commits through DCO status, force push/delete blocked, branch creation/update restricted through PR. AI reviews are advisory and never satisfy human approval.

- [ ] Set action-permission ceilings: default token `contents: read`; explicit job-level writes only; fork PRs never receive secrets; `pull_request_target` forbidden; checkout credentials not persisted; third-party actions require allowed publisher plus immutable SHA; workflow writeback forbidden.

- [ ] Document the concrete mother-repository operation in `docs/governance/{bots,repository-settings,remote-apply}.md`. Keep generated automation/security docs identity-neutral. Tests must derive bot names, permissions, settings, destructive exclusions, and verification commands from the manifests so prose cannot silently weaken policy.

- [ ] Run GREEN:

```powershell
uv run pytest tests/unit/test_governance_contracts.py -q
```

Expected: contracts and generated documentation agree.

- [ ] Commit:

```powershell
git add governance docs/governance blueprint/core/docs/governance tests/unit/test_governance_contracts.py
git commit -m "feat: define bot and repository governance"
```

## Task 3: Implement a bounded GitHub REST read client

**Files:**

- Create: `tools/template_tools/github_api.py`
- Create: `tests/unit/test_github_api.py`
- Create: `tests/fixtures/github-api/`

- [ ] Write failing tests against a local `ThreadingHTTPServer` for authentication header, API version header, user agent, pagination, GET/POST/PATCH/DELETE JSON, 204 responses, rate-limit classification, validation errors, transient 5xx retry, non-retry 4xx, timeout, redaction, and base-URL override.

- [ ] Run RED:

```powershell
uv run pytest tests/unit/test_github_api.py -q
```

Expected: import failure for `template_tools.github_api`.

- [ ] Implement `GitHubClient` with constructor-injected token, base URL, timeout, sleep function, and maximum three attempts for connection/429/502/503/504 failures. Never log authorization headers or complete response bodies. Preserve status, request id, documentation URL, and a bounded redacted message in errors.

- [ ] Expose only these methods initially: `get_json(path) -> object`, `get_paginated(path) -> list[object]`, `post_json(path, body) -> object | None`, `patch_json(path, body) -> object | None`, and `delete(path) -> None`.

- [ ] Run GREEN and static checks:

```powershell
uv run pytest tests/unit/test_github_api.py -q
uv run ruff check tools/template_tools/github_api.py tests/unit/test_github_api.py
uv run pyright tools/template_tools/github_api.py
```

Expected: all commands exit 0.

- [ ] Commit:

```powershell
git add tools/template_tools/github_api.py tests/unit/test_github_api.py tests/fixtures/github-api
git commit -m "feat: add bounded github api client"
```

## Task 4: Implement deterministic operations, plan hashes, and receipts

**Files:**

- Create: `tools/template_tools/plans.py`
- Create: `tools/template_tools/receipts.py`
- Create: `tests/unit/test_remote_plans.py`
- Create: `tests/unit/test_receipts.py`

- [ ] Write RED tests for stable operation ordering, exclusion of timestamps from plans, SHA-256 over canonical UTF-8 JSON, exact target binding, source commit binding, stale-plan rejection, precondition mismatch, redacted receipts, partial failure, safe rerun, and independently verified final state.

- [ ] Use this normalized operation shape:

```json
{
  "kind": "label.update",
  "resource": "type:bug",
  "method": "PATCH",
  "path": "/repos/2718labs/example/labels/type%3Abug",
  "before_sha256": "64-hex-or-null",
  "body": {"new_name": "type:bug", "color": "d73a4a", "description": "Bug report; managed by its declared writer."}
}
```

- [ ] Canonical plan keys are `schema_version`, `target`, `source_commit`, `desired_state_sha256`, `operations`, and `plan_sha256`. Calculate the hash over the object without its `plan_sha256` field using `json.dumps(canonical_object, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.

- [ ] Receipt keys are `schema_version`, `target`, `source_commit`, `plan_sha256`, `started_at`, `finished_at`, `actor`, `operations`, `verification`, and `status`. Receipts may contain timestamps but never tokens, authorization headers, raw private API payloads, or workstation paths.

- [ ] Run GREEN:

```powershell
uv run pytest tests/unit/test_remote_plans.py tests/unit/test_receipts.py -q
uv run ruff check tools/template_tools/plans.py tools/template_tools/receipts.py tests/unit/test_remote_plans.py tests/unit/test_receipts.py
uv run pyright tools/template_tools/plans.py tools/template_tools/receipts.py
```

Expected: all commands exit 0.

- [ ] Commit:

```powershell
git add tools/template_tools/plans.py tools/template_tools/receipts.py tests/unit/test_remote_plans.py tests/unit/test_receipts.py
git commit -m "feat: add hash bound github operation plans"
```

## Task 5: Implement label plan/apply/verify with prune isolation

**Files:**

- Modify: `tools/sync_labels.py`
- Create: `tools/template_tools/labels.py`
- Create: `tests/integration/test_sync_labels_cli.py`
- Create: `tests/snapshots/label-plan.json`

- [ ] Write subprocess tests against the fake API for `plan`, `apply`, and `verify`. Cover create/update/noop, unmanaged label preservation, explicit prune plan, default prune rejection, plan target mismatch, plan hash mismatch, remote drift after planning, retry after partial apply, JSON output, and receipt file permissions.

- [ ] Run RED:

```powershell
uv run pytest tests/integration/test_sync_labels_cli.py -q
```

Expected: CLI contract failures.

- [ ] Implement this CLI surface:

```text
python tools/sync_labels.py plan --repo OWNER/REPO --out PLAN.json [--api-url URL]
python tools/sync_labels.py apply --repo OWNER/REPO --plan PLAN.json --expect-plan-sha256 HASH --receipt RECEIPT.json [--api-url URL]
python tools/sync_labels.py verify --repo OWNER/REPO [--api-url URL]
```

Add `--prune` only to `plan`; a plan containing deletes must also carry `destructive: true`, and apply must require both `--allow-prune` and exact plan hash. Ordinary Phase 5 apply will not use it.

- [ ] Sort operations as update, create, then delete; URL-encode label names; compare label names case-insensitively but preserve canonical display case; re-read all managed labels after apply.

- [ ] Run GREEN:

```powershell
uv run pytest tests/integration/test_sync_labels_cli.py -q
```

Expected: all label CLI cases pass.

- [ ] Commit:

```powershell
git add tools/sync_labels.py tools/template_tools/labels.py tests/integration/test_sync_labels_cli.py tests/snapshots/label-plan.json
git commit -m "feat: add safe label synchronization plans"
```

## Task 6: Implement repository-setting plan/apply/verify

**Files:**

- Modify: `tools/configure_github.py`
- Create: `tools/template_tools/repository.py`
- Create: `tests/integration/test_configure_github_cli.py`
- Create: `tests/snapshots/repository-plan.json`

- [ ] Write fake-API RED tests for repository feature flags, merge settings, security feature availability, template flag, branch/ruleset preconditions, required-check discovery, discussions availability, unavailable organization rulesets, admin permission failure, plan drift, partial apply, safe rerun, and final verify.

- [ ] Run RED:

```powershell
uv run pytest tests/integration/test_configure_github_cli.py -q
```

Expected: CLI contract failures.

- [ ] Implement this CLI surface:

```text
python tools/configure_github.py plan --repo OWNER/REPO --source-commit SHA --stage bootstrap|protection|all --out PLAN.json [--api-url URL]
python tools/configure_github.py apply --repo OWNER/REPO --plan PLAN.json --expect-plan-sha256 HASH --receipt RECEIPT.json [--api-url URL]
python tools/configure_github.py verify --repo OWNER/REPO --source-commit SHA --stage bootstrap|protection|all [--api-url URL]
```

- [ ] Treat safe repository PATCH operations/security enablement (`bootstrap`) and branch/ruleset application (`protection`) as separate plan stages with preconditions. `all` is for review/testing; live Phase 5 applies bootstrap, commits evidence, then plans protection against the final head. App installation, billing, environment approver changes, secret creation, release creation, and label deletion must never appear in any stage.

- [ ] If a GitHub plan API is unavailable for the account tier, generate `manual_required` operations with exact UI/API evidence rather than silently weakening the rule. Verification must return `PARTIAL` until the intended protection is confirmed.

- [ ] Run GREEN:

```powershell
uv run pytest tests/integration/test_configure_github_cli.py -q
```

Expected: all fake API cases pass.

- [ ] Commit:

```powershell
git add tools/configure_github.py tools/template_tools/repository.py tests/integration/test_configure_github_cli.py tests/snapshots/repository-plan.json
git commit -m "feat: add github repository configuration plans"
```

## Task 7: Phase 3 policy and no-live-write acceptance

- [ ] Run the complete phase suite:

```powershell
uv run pytest tests/unit/test_label_governance.py tests/unit/test_governance_contracts.py tests/unit/test_github_api.py tests/unit/test_remote_plans.py tests/unit/test_receipts.py tests/integration/test_sync_labels_cli.py tests/integration/test_configure_github_cli.py -q
uv run ruff check tools tests
uv run pyright tools tests
```

Expected: all tests and static checks pass.

- [ ] Scan scripts and tests for unauthorized live targets and secrets:

```powershell
Get-ChildItem -LiteralPath tools,tests -Recurse -File |
    Select-String -Pattern 'api\.github\.com|GITHUB_TOKEN|Authorization' |
    Select-Object Path,LineNumber,Line
```

Expected: production client defaults and environment-variable names are present; no literal token, no live mutation in tests, and every test client uses the local fake URL.

- [ ] Run `git diff --check`, inspect the full diff, and verify the worktree is clean after commits. If a consolidating commit is needed:

```powershell
git add governance tools blueprint/core/docs/governance tests
git commit -m "feat: add governance plans and github configuration"
```

- [ ] Report exact test counts, fake API coverage, plan/receipt schema versions, current commit, and any account-tier behaviors deferred to live acceptance. Phase 3 is `PASS` only when no live write occurred and the working tree is clean.
