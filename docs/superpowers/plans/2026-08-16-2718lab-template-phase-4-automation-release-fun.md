# 2718lab Template Phase 4 Automation Release and Fun Pack Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add hardened GitHub automation, profile-specific CI, security gates, release-candidate and protected production-release workflows, dependency bots, and a nonblocking update-in-place Fun Pack.

**Architecture:** Action references are resolved to reviewed immutable SHAs in a lock file before workflow rendering. Common workflows enforce governance/docs/security while profile overlays own language commands. Release Please is constrained to release-candidate maintenance; a separate environment-protected workflow performs exact-commit validation, annotated tagging, artifact/SBOM/provenance/checksum creation, and draft release. The Fun Pack computes local deterministic metrics and owns one marker-delimited comment.

**Tech Stack:** GitHub Actions, pinned action SHAs, actionlint, Zizmor, CodeQL, dependency review, Dependabot, Renovate, Release Please, Python, uv, pnpm, Playwright, GitHub CLI/API.

---

## Phase boundary

This phase owns `governance/actions.lock.json`, the action resolver, all generated workflow/config files, profile CI workflow overlays, release scripts/config, Fun Pack files, mother-repository workflows/configs, and workflow validation tests. It does not install external GitHub Apps or publish a package/release. Concrete mother workflows must satisfy the same manifests as generated workflows and use the mother repository's real file layout.

## Task 1: Resolve and lock every GitHub Action immutably

**Files:**

- Create: `governance/actions.lock.json`
- Create: `tools/resolve_actions.py`
- Create: `tools/template_tools/actions.py`
- Create: `tests/unit/test_action_lock.py`
- Create: `tests/integration/test_resolve_actions_cli.py`

- [ ] Write RED tests that reject mutable tags/branches in rendered `uses:`, non-40-hex refs, missing adjacent tag comments, duplicate action keys, unapproved publishers, tag-to-SHA drift, lightweight/annotated tag ambiguity without dereference, and automatic lock writes without explicit apply/hash confirmation.

- [ ] Define the initial allowlist by exact repository identity:

```text
actions/checkout
actions/setup-node
actions/setup-python
actions/upload-artifact
actions/download-artifact
actions/dependency-review-action
actions/attest-build-provenance
github/codeql-action
astral-sh/setup-uv
pnpm/action-setup
googleapis/release-please-action
step-security/harden-runner
actions/github-script
```

Any additional action requires a governance-manifest change, provenance review, immutable release lookup, and test update.

- [ ] Run RED:

```powershell
uv run pytest tests/unit/test_action_lock.py tests/integration/test_resolve_actions_cli.py -q
```

Expected: missing action lock/resolver failures.

- [ ] Implement `resolve_actions.py plan` using `git ls-remote --tags` or the GitHub REST API to resolve exact reviewed release tags, preferring the dereferenced `^{}` object for annotated tags. Its canonical plan records repository, requested tag, resolved commit, previous commit, and upstream URL.

- [ ] Implement explicit apply:

```text
python tools/resolve_actions.py plan --out actions-plan.json
python tools/resolve_actions.py apply --plan actions-plan.json --expect-plan-sha256 HASH
python tools/resolve_actions.py verify
```

Apply writes only `governance/actions.lock.json`; it refuses a moved tag unless `--accept-tag-move` is additionally supplied. Ordinary implementation must not accept a moved tag—select a new reviewed release instead.

- [ ] Resolve current official stable releases at implementation time, inspect each upstream release and commit, save the exact 40-hex SHA plus human tag, and commit the reviewed lock. Do not infer a SHA from a README badge or reuse a stale reference-repository pin without verification.

- [ ] Run GREEN:

```powershell
uv run pytest tests/unit/test_action_lock.py tests/integration/test_resolve_actions_cli.py -q
uv run python tools/resolve_actions.py verify
```

Expected: tests pass and every locked tag currently resolves to its reviewed commit.

- [ ] Commit:

```powershell
git add governance/actions.lock.json tools/resolve_actions.py tools/template_tools/actions.py tests/unit/test_action_lock.py tests/integration/test_resolve_actions_cli.py
git commit -m "build: lock github actions to reviewed commits"
```

## Task 2: Build the workflow security validator

**Files:**

- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Create: `tools/template_tools/workflows.py`
- Create: `tests/unit/test_workflow_policy.py`
- Create: `tests/fixtures/workflows/{safe,mutable-action,broad-permissions,pull-request-target,persist-credentials,writeback}.yml`

- [ ] Add test-only YAML parsing and workflow audit dependencies to the dev group. The generator runtime dependency list must remain empty.

- [ ] Write RED tests that parse workflow YAML with YAML 1.1 boolean coercion disabled and reject: mutable action refs, unapproved publishers, missing tag comments, top-level write permission, unnecessary job writes, `pull_request_target`, fork-secret access, `persist-credentials` not explicitly false, unbounded `workflow_run`, branch writeback, untrusted PR data passed to a shell, and `continue-on-error` on required security/test steps.

- [ ] Run RED:

```powershell
uv run pytest tests/unit/test_workflow_policy.py -q
```

Expected: missing workflow validator failure.

- [ ] Implement policy rules with stable IDs such as `ACTION001`, `PERM001`, `TRIGGER001`, `SECRET001`, `CHECKOUT001`, and `WRITEBACK001`. Findings include relative path, YAML job/step identity, severity, and bounded message.

- [ ] Add wrappers that run actionlint and Zizmor against generated workflows. Pin tool versions in `uv.lock` or a checksum-verified tool manifest, and normalize their findings into the same result report.

- [ ] Run GREEN:

```powershell
uv run pytest tests/unit/test_workflow_policy.py -q
uv run ruff check tools/template_tools/workflows.py tests/unit/test_workflow_policy.py
uv run pyright tools/template_tools/workflows.py
```

Expected: safe fixture passes; each unsafe fixture fails only its intended rule family.

- [ ] Commit:

```powershell
git add pyproject.toml uv.lock tools/template_tools/workflows.py tests/unit/test_workflow_policy.py tests/fixtures/workflows
git commit -m "test: enforce github workflow security policy"
```

## Task 3: Add common CI, governance, label, and docs workflows

**Files:**

- Create: `blueprint/core/.github/workflows/community-policy.yml`
- Create: `blueprint/core/.github/workflows/docs.yml`
- Create: `blueprint/core/.github/workflows/semantic-pr.yml`
- Create: `blueprint/core/.github/workflows/issue-platform.yml`
- Create: `blueprint/core/.github/workflows/labeler.yml`
- Create: `blueprint/core/.github/scripts/classify_pr.py`
- Create: `blueprint/core/.github/scripts/label_issue_platform.py`
- Create: `blueprint/core/.github/scripts/verify_community.py`
- Create in the mother repository: `.github/workflows/{ci,community-policy,docs,semantic-pr,issue-platform,labeler}.yml`
- Create in the mother repository: `.github/scripts/{classify_pr,label_issue_platform,verify_community}.py`
- Create: `tests/integration/test_common_workflows.py`

- [ ] Write RED tests that render every profile and assert common workflow presence, immutable action refs, minimal permissions, concurrency cancellation for superseded PR runs, timeouts, no secret use on fork PRs, no writeback, and exact label-writer boundaries.

- [ ] `community-policy.yml` must verify Conventional Commit PR titles, DCO trailer presence in commits as an advisory precheck, template-state integrity, license consistency, community-file completeness, and PR-template contract. It uses read-only permissions.

- [ ] `docs.yml` must check Markdown links, reciprocal English/Chinese navigation, heading anchors, and generated governance-table drift. It uses read-only permissions.

- [ ] `semantic-pr.yml` may request `issues: write` and `pull-requests: write` only for the classification job. The local script validates the PR title against the Conventional Commit grammar, maps `fix→type:bug`, `feat→type:feature`, `docs→type:docs`, design scopes→`type:design-rfc`, research scopes→`type:research`, removes only obsolete owned `type:*` labels, and never edits other labels.

- [ ] `issue-platform.yml` parses only a dedicated structured form field with id `platform`, maps exact enumerated values to one `platform:*` label, and removes only obsolete owned platform labels. Free-form issue body text must never control labels.

- [ ] `labeler.yml` invokes the official labeler-compatible action or a local script using `.github/labeler.yml`, and may alter only `area:*` PR labels. If the selected official action is not in the approved lock, extend the lock through Task 1 before use.

- [ ] Create concrete mother workflows that run the real mother project commands (`uv sync --locked --all-groups`, pytest, Ruff, Pyright, and `tools/verify.py mother --strict`) on Windows and Ubuntu. Mother policy/label scripts may share source with blueprint scripts only through explicit copied files verified byte-for-byte after replacing identity tokens; they must not import executable code from `blueprint/` at runtime.

- [ ] Run GREEN:

```powershell
uv run pytest tests/integration/test_common_workflows.py -q
uv run python tools/verify.py mother --workflows
```

Expected: common workflows pass structural, ownership, permission, and action-pin checks.

- [ ] Commit:

```powershell
git add blueprint/core/.github .github/workflows/ci.yml .github/workflows/community-policy.yml .github/workflows/docs.yml .github/workflows/semantic-pr.yml .github/workflows/issue-platform.yml .github/workflows/labeler.yml .github/scripts tools tests/integration/test_common_workflows.py governance/actions.lock.json
git commit -m "feat: add common repository policy workflows"
```

## Task 4: Add profile CI for Windows and Ubuntu

**Files:**

- Create: `blueprint/profiles/python/.github/workflows/profile-ci.yml`
- Create: `blueprint/profiles/astrbot/.github/workflows/profile-ci.yml`
- Create: `blueprint/profiles/node/.github/workflows/profile-ci.yml`
- Create: `blueprint/profiles/web/.github/workflows/profile-ci.yml`
- Create: `tests/integration/test_profile_workflows.py`

- [ ] Write RED tests that compare every workflow command to that profile's `.github/profile-ci.json`, require `windows-latest` and `ubuntu-latest`, enforce locked dependency installation, require lint/type/test/build, require bounded timeouts, and preserve artifacts only after successful builds.

- [ ] Python workflow order: checkout with credentials disabled, setup Python, setup uv with cache bounded by lock digest, `uv sync --locked --all-groups`, Ruff, Pyright, pytest, build. AstrBot additionally runs metadata/config/package validation.

- [ ] Node workflow order: checkout, setup pnpm without install, setup Node with pnpm cache, `pnpm install --frozen-lockfile`, lint, typecheck, Vitest, build. Web runs the same plus one Ubuntu Playwright job after unit/build with browser cache keyed by lockfile and Playwright version.

- [ ] Use workflow-level read permissions and no secrets. Artifact upload gets no extra repository permission. The browser job may upload trace artifacts only on failure and must never expose environment secrets.

- [ ] Run GREEN:

```powershell
uv run pytest tests/integration/test_profile_workflows.py -q
```

Expected: all four rendered workflow contracts pass.

- [ ] Commit:

```powershell
git add blueprint/profiles tests/integration/test_profile_workflows.py
git commit -m "ci: add windows and ubuntu profile validation"
```

## Task 5: Add security and dependency automation

**Files:**

- Create: `blueprint/packs/automation-max/.github/workflows/codeql.yml`
- Create: `blueprint/packs/automation-max/.github/workflows/dependency-review.yml`
- Create: `blueprint/packs/automation-max/.github/workflows/workflow-security.yml`
- Create: `blueprint/packs/automation-max/.github/dependabot.yml`
- Create: `blueprint/packs/automation-max/renovate.json5`
- Create in the mother repository: `.github/workflows/{codeql,dependency-review,workflow-security}.yml`
- Create in the mother repository: `.github/dependabot.yml`
- Create in the mother repository: `renovate.json5`
- Create: `tests/integration/test_security_automation.py`

- [ ] Write RED tests for CodeQL language selection by profile, dependency review on PRs, actionlint/Zizmor on workflow changes, Dependabot limited to security update PR ownership, Renovate scheduled updates and action digest maintenance, and absence of duplicated vulnerability-alert handling.

- [ ] Configure CodeQL for Python on Python/AstrBot, JavaScript/TypeScript on Node/Web, and no unsupported language. Use `security-events: write` only in CodeQL analysis jobs and read-only permissions elsewhere.

- [ ] Configure dependency review to fail on reviewed severity/license policy, but document availability behavior for public repositories. It must not run with write permission.

- [ ] Configure Dependabot ecosystems matching the generated profile plus `github-actions`; group only compatible development updates, set a bounded open-PR limit, and apply only `security-update` to security update PRs when GitHub supports that distinction.

- [ ] Configure Renovate with vulnerability alerts disabled, dependency dashboard enabled, minimum release age, semantic commit types, grouped nonbreaking dev updates, immutable digest pinning for actions, and scheduled maintenance. It owns `dependencies`, not `security-update`.

- [ ] Configure mother security/dependency automation for its actual Python/uv and GitHub Actions dependencies. Apply the same permission, ownership, scheduling, and pin policies as generated repositories. Tests must validate mother and generated variants in the same parameterized suite.

- [ ] Run GREEN:

```powershell
uv run pytest tests/integration/test_security_automation.py -q
uv run python tools/verify.py mother --workflows --governance
```

Expected: all automation, permission, and ownership tests pass.

- [ ] Commit:

```powershell
git add blueprint/packs/automation-max .github/workflows/codeql.yml .github/workflows/dependency-review.yml .github/workflows/workflow-security.yml .github/dependabot.yml renovate.json5 tests/integration/test_security_automation.py
git commit -m "ci: add hardened security and dependency automation"
```

## Task 6: Separate release-candidate maintenance from production release

**Files:**

- Create: `blueprint/packs/automation-max/release-please-config.json`
- Create: `blueprint/packs/automation-max/.release-please-manifest.json`
- Create: `blueprint/packs/automation-max/.github/workflows/release-candidate.yml`
- Create: `blueprint/packs/automation-max/.github/workflows/release-production.yml`
- Create: `blueprint/packs/automation-max/.github/scripts/release_gate.py`
- Create: `blueprint/packs/automation-max/.github/scripts/create_release.py`
- Create: `blueprint/profiles/astrbot/.github/scripts/validate_astrbot_package.py`
- Create in the mother repository: `release-please-config.json`, `.release-please-manifest.json`, `.github/workflows/{release-candidate,release-production}.yml`, `.github/scripts/{release_gate,create_release}.py`
- Create: `tests/integration/test_release_automation.py`

- [ ] Write RED tests proving candidate workflow cannot create tags/releases or publish packages, production workflow cannot run without a protected `production` environment, exact candidate commit input is required, and tag/main/version/changelog/artifact gates are all present.

- [ ] Confirm from the current official Release Please documentation that the selected configuration updates the release PR/changelog/version while skipping GitHub release/tag creation. Encode and test that upstream-supported setting; if current Release Please cannot provide this boundary, replace the action with a pinned release-please CLI invocation that runs only its release-PR command.

- [ ] Candidate workflow triggers on `push` to `main`, owns only `contents: write` and `pull-requests: write`, manages `autorelease:pending/tagged`, and never has `packages`, `id-token`, `attestations`, or environment access.

- [ ] Production workflow is `workflow_dispatch` with exact `version` and `candidate_commit` inputs, binds to environment `production`, starts with read permissions, re-checks out the exact commit with credentials disabled, executes the full profile validation, and only then grants minimal job-scoped writes.

- [ ] Implement release gates in this order:

```text
candidate commit exists and equals main HEAD
version matches package/metadata and changelog
full profile validation passes
artifact is built from exact commit
SBOM is generated
provenance attestation is generated through OIDC
SHA256SUMS is generated and verified
annotated tag object is created for exact commit
tag ref is created only if absent; existing mismatch fails
draft GitHub release is created with artifacts
tag object, tag ref, main target, and draft release are re-read
external registry publication remains disabled unless separately configured
```

- [ ] AstrBot release gate additionally checks plugin name, semantic version, exact tag `v<version>`, changelog section, quoted `astrbot_version`, platform declarations, JSON schema, forbidden caches/private files, one top-level plugin directory, and ZIP size at most 16 MiB.

- [ ] Use GitHub REST tag-object and ref APIs in `create_release.py` so annotated tags are explicit. The script must be idempotent for an exact existing tag/draft release and fail on any mismatch.

- [ ] Create a mother-repository release configuration for its Python tool version and changelog. It follows the same candidate/production separation and protected environment contract. Publication remains disabled during repository bootstrap; the workflow files may exist without a configured environment approver.

- [ ] Run GREEN:

```powershell
uv run pytest tests/integration/test_release_automation.py -q
uv run python tools/verify.py mother --release
```

Expected: release separation and all profile-specific gates pass without creating a live tag or release.

- [ ] Commit:

```powershell
git add blueprint/packs/automation-max blueprint/profiles/astrbot/.github/scripts release-please-config.json .release-please-manifest.json .github/workflows/release-candidate.yml .github/workflows/release-production.yml .github/scripts/release_gate.py .github/scripts/create_release.py tests/integration/test_release_automation.py
git commit -m "feat: add protected two stage release automation"
```

## Task 7: Add the default nonblocking Fun Pack

**Files:**

- Create: `blueprint/packs/fun/docs/assets/banner.svg`
- Create: `blueprint/packs/fun/.github/scripts/fun_quality.py`
- Create: `blueprint/packs/fun/.github/workflows/fun-quality.yml`
- Create: `blueprint/packs/fun/.2718lab-fun.json`
- Create in the mother repository: `.github/scripts/fun_quality.py`, `.github/workflows/fun-quality.yml`, `docs/assets/banner.svg`, `.2718lab-fun.json`
- Create: `tests/unit/test_fun_analyzer.py`
- Create: `tests/integration/test_fun_workflow.py`

- [ ] Write RED tests for deterministic scoring, bounded file/byte traversal, ignored vendor/cache/binary paths, no source execution, stable JSON/Markdown output, fixed analyzer version and SHA, one marker-delimited comment, update-in-place behavior, minimal PR write permission, and nonblocking workflow conclusion.

- [ ] Create a local tokenized SVG banner using only text, gradients, and geometric shapes; it must include accessible `<title>` and `<desc>`, remain readable in light/dark themes, and contain no remote resource.

- [ ] Implement an original humorous report, inspired by the playful spirit of the reference repository but not copied. Use these metrics:

```text
largest source files
maximum line length
comment-to-code ratio
nested-control-flow depth estimate
duplicate basename count
test-to-source file ratio
documentation freshness by git diff scope
generated/cache residue count
```

Call the composite score `工程山体指数 / Engineering Mountain Index`; label results `平原`, `丘陵`, `山地`, or `需要登山杖`. State clearly that it is a heuristic, not a quality verdict.

- [ ] Analyzer inputs are repository files and the PR base/head diff only. Cap traversal at 5,000 files and 20 MiB of decoded text, sort all inputs, never import/execute project code, and emit a `truncated` flag when capped.

- [ ] Workflow comment body must be bounded to 30 KiB and wrapped by exact markers:

```markdown
<!-- 2718lab-fun-quality:start -->
<!-- 2718lab-fun-quality:end -->
```

Search existing comments by bot actor plus both markers, update the first exact owned comment, and never edit another actor's comment.

- [ ] Make the analysis step report failures in its owned comment and job summary while the overall Fun Pack check remains non-required/nonblocking. Do not use `continue-on-error` to hide action-security or required CI failures; isolate nonblocking semantics to this workflow.

- [ ] Add the same analyzer version and owned-comment contract to the mother repository. Its script must be byte-identical to the generated source before token rendering, and its banner uses concrete mother identity. Test both locations to prevent a fun-bot security drift.

- [ ] Run GREEN:

```powershell
uv run pytest tests/unit/test_fun_analyzer.py tests/integration/test_fun_workflow.py -q
```

Expected: deterministic analyzer and comment ownership tests pass.

- [ ] Commit:

```powershell
git add blueprint/packs/fun .github/scripts/fun_quality.py .github/workflows/fun-quality.yml docs/assets/banner.svg .2718lab-fun.json tests/unit/test_fun_analyzer.py tests/integration/test_fun_workflow.py
git commit -m "feat: add nonblocking engineering mountain report"
```

## Task 8: Phase 4 full automation acceptance

- [ ] Generate all four default repositories and scan every workflow/config:

```powershell
uv run pytest tests/unit/test_action_lock.py tests/unit/test_workflow_policy.py tests/unit/test_fun_analyzer.py tests/integration/test_resolve_actions_cli.py tests/integration/test_common_workflows.py tests/integration/test_profile_workflows.py tests/integration/test_security_automation.py tests/integration/test_release_automation.py tests/integration/test_fun_workflow.py -q
uv run python tools/verify.py mother --strict
```

Expected: all tests and strict verifier pass.

- [ ] Run actionlint and Zizmor through the pinned local wrappers against every generated profile. Treat parser, permission, injection, mutable-action, and checkout-credential findings as failures. Record justified informational findings explicitly rather than suppressing them globally.

- [ ] Confirm no production workflow can be triggered by an untrusted PR, no workflow commits to contributor branches, no secret is referenced by PR workflows, and every `uses:` reference matches the reviewed action lock.

- [ ] Run `git diff --check`, inspect all workflow permission diffs, and ensure the worktree is clean. If a consolidating commit is needed:

```powershell
git add governance tools blueprint tests pyproject.toml uv.lock
git commit -m "feat: add hardened automation release and fun packs"
```

- [ ] Report exact workflow count per profile, action-lock digest, actionlint/Zizmor results, release separation evidence, current commit, and any external app installation still pending. Phase 4 is `PASS` only with current green evidence and a clean tree.
