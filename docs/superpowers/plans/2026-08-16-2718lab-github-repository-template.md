# 2718lab GitHub Repository Template Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build, verify, publish, and remotely configure a deterministic public GitHub template repository at `2718labs/github-repository-template` that generates Python, AstrBot, Node, and Web repositories with consistent governance, automation, bots, labels, documentation, and release controls.

**Architecture:** A Python-standard-library generator composes an immutable core blueprint, exactly one profile, and optional `automation-max` and `fun` packs into an empty target. Governance manifests are the single source of truth for labels, bot ownership, action permissions, repository settings, and remote plans. Local generation and validation are completed before any remote mutation; remote mutations are plan/hash/receipt bound and independently re-verified.

**Tech Stack:** Python 3.12+, `uv`, `pytest`, Ruff, Pyright, JSON-compatible YAML manifests, GitHub Actions, `gh` for operator-facing remote acceptance, standard-library `urllib` for scripted GitHub API calls, pnpm/Vitest/Vite/Playwright for generated Node/Web fixtures.

---

## Source of truth and execution order

- Approved design: `docs/superpowers/specs/2026-08-16-2718lab-github-repository-template-design.md`
- Repository: `G:\2718lab\github-repository-template`
- Default branch: `main`
- Final remote: `https://github.com/2718labs/github-repository-template`
- Remote authorization: public repository creation, first push, template flag, labels, safe repository settings, and verification are approved. Paid app installation, billing changes, destructive label pruning, and production package publication remain outside ordinary apply.

Execute these phase plans in order:

1. `2026-08-16-2718lab-template-phase-1-generator-core.md`
2. `2026-08-16-2718lab-template-phase-2-blueprints-profiles.md`
3. `2026-08-16-2718lab-template-phase-3-governance-remote.md`
4. `2026-08-16-2718lab-template-phase-4-automation-release-fun.md`
5. `2026-08-16-2718lab-template-phase-5-acceptance-publication.md`

Each phase must finish with a clean commit and current verification evidence before the next phase starts. A failure in a later phase does not authorize rewriting already accepted contracts silently; revise the design or plan explicitly if a contract must change.

## Execution environment

Before commands that can create caches or temporary files, run this PowerShell preamble in the repository:

```powershell
$taskRoot = 'D:\bun\tmp\codex\2718lab-github-repository-template'
if (-not (Test-Path -LiteralPath $taskRoot)) {
    New-Item -ItemType Directory -Path $taskRoot | Out-Null
}
$env:CODEX_TASK_TEMP = $taskRoot
$env:TEMP = Join-Path $taskRoot 'temp'
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PYTHONPYCACHEPREFIX = Join-Path $taskRoot 'pycache'
$env:UV_CACHE_DIR = Join-Path $taskRoot 'uv-cache'
New-Item -ItemType Directory -Force -Path $env:TEMP, $env:PYTHONPYCACHEPREFIX, $env:UV_CACHE_DIR | Out-Null
Set-Location -LiteralPath 'G:\2718lab\github-repository-template'
```

Do not use `rg.exe` on this host. Use `Get-ChildItem`, `Select-String`, or Python for repository scans.

## Authoritative file map

### Generator and validation

| Path | Responsibility |
|---|---|
| `template.yaml` | JSON-compatible YAML manifest containing schema version, profiles, inheritance, packs, token rules, allowed overrides/removals, licenses, and action-lock reference. |
| `tools/init.py` | Thin public generator entry point. |
| `tools/configure_github.py` | Repository-settings plan/apply/verify CLI. |
| `tools/sync_labels.py` | Label plan/apply/verify CLI; deletion only with explicit `--prune`. |
| `tools/verify.py` | Mother-repository and generated-repository verification CLI. |
| `tools/resolve_actions.py` | Resolve official action tags to immutable commit SHAs and update a reviewed lock only in explicit apply mode. |
| `tools/template_tools/models.py` | Frozen dataclasses and enums for manifests, render plans, remote operations, and receipts. |
| `tools/template_tools/manifest.py` | Strict schema/key/type validation for JSON-compatible YAML manifests. |
| `tools/template_tools/paths.py` | Target containment, empty-directory, symlink, and atomic-publish safeguards. |
| `tools/template_tools/render.py` | Layer composition, path/content token rendering, collision policy, residue detection. |
| `tools/template_tools/state.py` | Deterministic `.2718lab/template-state.json` creation and duplicate-init detection. |
| `tools/template_tools/licenses.py` | License selection, AstrBot AGPL guard, and license digest verification. |
| `tools/template_tools/github_api.py` | Minimal authenticated GitHub REST client with pagination and retry classification. |
| `tools/template_tools/plans.py` | Deterministic local-versus-remote diff planning. |
| `tools/template_tools/receipts.py` | Plan-hash binding and machine-readable JSON receipts. |
| `tools/template_tools/validation.py` | Cross-file, action pin, workflow permission, bot owner, links, profile, and package validation. |
| `scripts/init.ps1`, `scripts/init.sh` | Thin wrappers that preserve all canonical CLI semantics. |

### Blueprints

| Path | Responsibility |
|---|---|
| `blueprint/core/` | Community health files, bilingual docs, Issue Forms, PR template, CODEOWNERS, baseline workflows, scripts, and common repository files. |
| `blueprint/profiles/python/` | `uv` Python package, pytest, Ruff, Pyright, build configuration. |
| `blueprint/profiles/astrbot/` | AstrBot plugin entry point, metadata, config schema, runtime requirements, tests, and optional Pages skeleton. |
| `blueprint/profiles/node/` | pnpm TypeScript package, ESLint, typecheck, Vitest, build. |
| `blueprint/profiles/web/` | Node-derived Vite/React app, browser tests, and Playwright configuration. |
| `blueprint/packs/automation-max/` | CodeQL, dependency review, action hardening, release-candidate, protected publish, and automation configs. |
| `blueprint/packs/fun/` | Social banner, activity widgets, fixed-version humorous quality analysis, and one update-in-place nonblocking PR comment. |
| `blueprint/licenses/` | Canonical AGPL-3.0, MIT, and Apache-2.0 texts plus reviewed digests. |

### Governance and evidence

| Path | Responsibility |
|---|---|
| `governance/labels.yml` | Exact label names, colors, descriptions, targets, and unique writers. |
| `governance/bots.yml` | Capability, permission, install-link, ownership, fallback, and acceptance contracts for each bot/app. |
| `governance/repository-settings.yml` | Safe repository settings and branch/ruleset intent. |
| `governance/action-permissions.yml` | Workflow permission ceilings, forbidden triggers, allowed action publishers, and pin policy. |
| `governance/actions.lock.json` | Immutable action references keyed by action and reviewed release tag. |
| `docs/governance/` | Human operator documentation for labels, bots, security, release, and remote apply. |
| `docs/verification/` | Stable acceptance protocols, reviewed bootstrap summaries, and external-app status. Exact commit-bound receipts live under the D-drive task evidence root to avoid self-referential commits and remain identified by SHA-256. |

### Tests

| Path | Responsibility |
|---|---|
| `tests/unit/` | Pure schema, path, renderer, license, label-owner, plan, receipt, pin, and permission tests. |
| `tests/integration/` | CLI generation, all profile/pack combinations, wrappers, fake GitHub API, and idempotence tests. |
| `tests/fixtures/` | Minimal manifests, fake blueprints, fake API responses, and expected deterministic plans. |
| `tests/snapshots/` | Reviewed normalized file lists and remote-plan snapshots. |

## Global contracts

- Generator runtime imports only the Python standard library. Test-only tooling may use declared development dependencies.
- `template.yaml` and governance `*.yml` files use JSON syntax, which is valid YAML 1.2 and can be parsed with `json.loads` without adding a runtime YAML dependency.
- Unknown manifest keys, unknown profiles/packs/licenses, unresolved tokens, unexpected layer collisions, symlink escapes, nonempty targets, and state mismatch fail closed.
- Render order is `core → inherited profile layers → selected profile → automation-max → fun`; overrides/removals are allowed only when declared in `template.yaml`.
- Generation is offline and deterministic for fixed source commit and inputs. Network-backed action resolution and GitHub configuration are separate commands.
- Every generated repository stores source commit, schema version, profile, packs, license, normalized inputs, action-lock digest, and output-tree digest in `.2718lab/template-state.json`.
- Every GitHub write is derived from a deterministic JSON plan. Apply requires the expected plan SHA-256 and exact target; receipt verification re-reads remote state.
- CI never commits back to contributor branches. Fork PR workflows receive no secrets. `pull_request_target` is prohibited.
- GitHub Action `uses:` values are full 40-hex commit SHAs. The reviewed human-readable tag remains in an adjacent comment and in `governance/actions.lock.json`.
- Bot/label ownership is single-writer per `(target, label)`. External apps are not considered active until installation and permission acceptance pass.
- Release Please creates a release-candidate PR only. Human merge, full revalidation, protected environment approval, annotated tag, artifacts, SBOM, provenance, checksums, draft release, and final target verification are separate gates.

## Cross-phase verification matrix

| Gate | Required evidence |
|---|---|
| Generator core | Focused unit tests show genuine RED then GREEN; CLI refuses unsafe targets and is byte-deterministic. |
| Blueprint matrix | All four profiles × license/pack legality combinations render; profile-specific commands pass on Windows and Ubuntu-compatible paths. |
| Governance | Every label has exactly one writer; plan/apply/verify and drift/idempotence tests pass against a fake API. |
| Automation | All workflows parse; permissions stay below policy; actions are SHA-pinned; forbidden triggers/secrets/writeback patterns are absent. |
| Release | Candidate and production gates are structurally separate; AstrBot packaging constraints and metadata consistency pass. |
| Local acceptance | `uv run python tools/verify.py mother --strict` and the full pytest suite pass from a clean tree. |
| Remote acceptance | Remote URL, visibility, default branch, template flag, pushed commit, labels, safe settings, and redacted receipt are independently re-read and match. |

## Commit boundaries

Use these exact commit subjects unless a phase is intentionally split into smaller green commits:

1. `feat: add deterministic template generator core`
2. `feat: add repository blueprints and project profiles`
3. `feat: add governance plans and github configuration`
4. `feat: add hardened automation release and fun packs`
5. `test: add full template acceptance matrix`
6. `docs: record remote repository acceptance`

Do not squash away genuine RED/GREEN evidence if it is captured in committed test history or phase notes. Never include credentials, unredacted API responses, local cache paths, or disposable generated fixtures in commits.

## Master completion checklist

- [ ] Phase 1 commit exists and generator-core verification is green.
- [ ] Phase 2 commit exists and every profile/pack combination is green.
- [ ] Phase 3 commit exists and governance/remote-plan tests are green.
- [ ] Phase 4 commit exists and workflow/release/Fun Pack validation is green.
- [ ] Phase 5 local acceptance reports `READY_FOR_REMOTE_ACCEPTANCE` on a clean exact commit.
- [ ] The approved public remote is created and the exact accepted commit is pushed to `main`.
- [ ] Template flag, labels, and safe repository settings are applied from hash-bound plans.
- [ ] Remote state is independently re-read; the bootstrap summary is committed and the exact final redacted receipt is retained under the task evidence root with its SHA-256 reported.
- [ ] Final status is reported as `PASS`, `PARTIAL`, or `BLOCKED` with exact evidence; never infer success from command submission alone.
