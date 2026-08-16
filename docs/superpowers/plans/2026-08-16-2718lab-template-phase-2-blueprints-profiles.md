# 2718lab Template Phase 2 Blueprints and Profiles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Populate the reusable core blueprint and four production-grade profiles so every legal profile/license/pack combination renders a coherent, immediately testable repository.

**Architecture:** Common community health, bilingual documentation, Issue Forms, PR policy, CODEOWNERS, and local check scripts live in the core layer. Python, AstrBot, Node, and Web add only profile-owned files; Web explicitly inherits Node and declares its removals/overrides in the manifest. Snapshot tests validate normalized file sets while semantic tests validate cross-file names, commands, metadata, links, and license state.

**Tech Stack:** Markdown, GitHub Issue Forms YAML, Python/uv/pytest/Ruff/Pyright, AstrBot plugin metadata, TypeScript/pnpm/ESLint/Vitest, Vite/React/Playwright.

---

## Phase boundary

This phase owns `blueprint/core`, `blueprint/profiles`, generator tokens needed by those blueprints, profile tests, and profile documentation. It may update `template.yaml` only to declare layers, Web inheritance, exact overrides/removals, and profile validation commands. It does not create remote API code or production workflows owned by later phases.

The mother repository is itself a public open-source project. This phase also owns its concrete root community-health documents and root `.github` Issue/PR templates. They use the fixed identity `2718labs/github-repository-template`; tokenized generated copies remain under `blueprint/core`.

## Task 1: Freeze the common blueprint contract

**Files:**

- Create: `tests/unit/test_blueprint_contract.py`
- Create: `tests/fixtures/expected/core-files.txt`
- Modify: `template.yaml`

- [ ] Add a failing contract test that requires this exact common file set after path normalization:

```text
.github/CODEOWNERS
.github/ISSUE_TEMPLATE/bug.yml
.github/ISSUE_TEMPLATE/config.yml
.github/ISSUE_TEMPLATE/design-rfc.yml
.github/ISSUE_TEMPLATE/docs.yml
.github/ISSUE_TEMPLATE/feature.yml
.github/ISSUE_TEMPLATE/research.yml
.github/PULL_REQUEST_TEMPLATE.md
.github/labeler.yml
.github/release.yml
AGENTS.md
CHANGELOG.md
CITATION.cff
CODE_OF_CONDUCT.md
CONTRIBUTING.md
GOVERNANCE.md
LICENSE
MAINTAINERS.md
README.md
README.zh-CN.md
ROADMAP.md
SECURITY.md
SUPPORT.md
docs/README.md
docs/adr/0000-template.md
docs/architecture/README.md
docs/assets/.gitkeep
docs/en/README.md
docs/governance/automation.md
docs/governance/labels.md
docs/governance/release.md
docs/governance/security.md
docs/zh-CN/README.md
examples/README.md
scripts/check.ps1
scripts/check.sh
tests/README.md
```

- [ ] Add assertions that every Issue Form has `name`, `description`, `title`, a type label, and nonempty `body`; blank issues are disabled; README files link to each other and to Security/Support/Contributing; all relative links resolve after generation.

- [ ] Run the RED:

```powershell
uv run pytest tests/unit/test_blueprint_contract.py -q
```

Expected: missing-file failures for the unimplemented common blueprint.

- [ ] Update `template.yaml` so the core layer is always first and the manifest declares `text_extensions`, `binary_extensions`, and the complete supported token set. Unknown extensions must be treated as binary unless valid UTF-8 with no NUL bytes.

- [ ] Do not make this test green until Tasks 2 and 3 have produced the files.

## Task 2: Author community health files and bilingual documentation

**Files:**

- Create all root Markdown/CFF files and `docs/**` files listed in Task 1.
- Create in the mother repository root: `README.md`, `README.zh-CN.md`, `AGENTS.md`, `CHANGELOG.md`, `CITATION.cff`, `CODE_OF_CONDUCT.md`, `CONTRIBUTING.md`, `GOVERNANCE.md`, `LICENSE`, `MAINTAINERS.md`, `ROADMAP.md`, `SECURITY.md`, `SUPPORT.md`
- Create: `blueprint/core/examples/README.md`
- Create: `blueprint/core/tests/README.md`
- Create: `blueprint/core/scripts/check.ps1`
- Create: `blueprint/core/scripts/check.sh`
- Create: `tests/unit/test_mother_community.py`

- [ ] Write `blueprint/core/README.md` in English with these ordered sections: project summary, status, features, quick start, development, testing, documentation, governance, security, support, license, acknowledgements. Put this language switch in the first screenful:

```markdown
[English](README.md) | [简体中文](README.zh-CN.md)
```

- [ ] Write `README.zh-CN.md` as a maintained Chinese companion with the same section order and reciprocal language link. It must not claim line-by-line identity; each language is authoritative for its prose and both share commands and contracts.

- [ ] Write the mother repository `README.md`/`README.zh-CN.md` for template operators. They must document the four profiles, default/max automation, default Fun Pack, offline generation examples, remote-plan safety, external-app installation boundary, verification commands, license rules, and links to the approved design/plans. Use no unresolved generation token in mother-repository files.

- [ ] Write the remaining mother root community files with the same policy strength as generated repositories. Root `LICENSE` must byte-match `blueprint/licenses/AGPL-3.0-only.txt`; root `SECURITY.md` uses this repository's private vulnerability reporting URL; root `AGENTS.md` adds source/blueprint drift and phase-plan rules without host-private paths.

- [ ] Write `AGENTS.md` for generated repositories with scope preservation, test commands selected by profile tokens, no secret/local-path commits, action pin policy, documentation synchronization, and evidence-backed completion. Do not include host-specific `G:` or `D:` paths.

- [ ] Write governance documents with explicit maintainers, decision process, Code of Conduct enforcement, security reporting, supported versions, response targets, release responsibilities, and support boundaries. `SECURITY.md` must direct vulnerabilities to GitHub private vulnerability reporting and forbid public issue disclosure.

- [ ] Write `CITATION.cff` using generated project tokens and a neutral organization author:

```yaml
cff-version: 1.2.0
message: "If you use this software, please cite it using the metadata below."
title: "__2718LAB_DISPLAY_NAME__"
type: software
authors:
  - name: "2718lab contributors"
repository-code: "https://github.com/__2718LAB_GITHUB_OWNER__/__2718LAB_REPOSITORY_NAME__"
license: "__2718LAB_LICENSE_SPDX__"
```

- [ ] Make `scripts/check.ps1` and `scripts/check.sh` execute the profile-rendered `__2718LAB_CHECK_COMMAND__` token without `eval`, and return the child exit code.

- [ ] Add document semantic assertions to `test_blueprint_contract.py`: no private paths, no unresolved tokens after generation, no dead local links, no empty headings, valid CFF key set, and reciprocal language links.

- [ ] Add `test_mother_community.py` assertions for the concrete root file set, AGPL byte identity, reciprocal languages, valid local links, no generation tokens, no private paths, and correct `2718labs/github-repository-template` URLs.

- [ ] Run the still-partial test:

```powershell
uv run pytest tests/unit/test_blueprint_contract.py tests/unit/test_mother_community.py -q
```

Expected: documentation assertions pass; missing GitHub template files remain red.

## Task 3: Add Issue Forms, PR template, CODEOWNERS, and labeler map

**Files:**

- Create: `blueprint/core/.github/ISSUE_TEMPLATE/config.yml`
- Create: `blueprint/core/.github/ISSUE_TEMPLATE/{bug,feature,docs,design-rfc,research}.yml`
- Create: `blueprint/core/.github/PULL_REQUEST_TEMPLATE.md`
- Create: `blueprint/core/.github/CODEOWNERS`
- Create: `blueprint/core/.github/labeler.yml`
- Create: `blueprint/core/.github/release.yml`
- Create in the mother repository: `.github/ISSUE_TEMPLATE/{config,bug,feature,docs,design-rfc,research}.yml`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/CODEOWNERS`, `.github/labeler.yml`, `.github/release.yml`

- [ ] Set Issue Form routing exactly:

```yaml
blank_issues_enabled: false
contact_links:
  - name: Questions and support
    url: https://github.com/__2718LAB_GITHUB_OWNER__/__2718LAB_REPOSITORY_NAME__/discussions/categories/q-a
    about: Ask usage and support questions in Discussions.
  - name: Security vulnerability
    url: https://github.com/__2718LAB_GITHUB_OWNER__/__2718LAB_REPOSITORY_NAME__/security/advisories/new
    about: Report vulnerabilities privately.
```

- [ ] Give every Issue Form a required acknowledgement that the reporter searched existing issues and removed secrets. Forms map to `type:bug`, `type:feature`, `type:docs`, `type:design-rfc`, or `type:research` and never assign priority/status/resolution labels.

- [ ] Give the common bug form a required dropdown with id `platform` and exact options `Windows`, `Linux`, `macOS`, `Web`, `AstrBot`, and `Other / not applicable`. This structured field is the only input consumed by the platform-label workflow in Phase 4.

- [ ] The AstrBot-rendered bug form must additionally require plugin version, AstrBot version, deployment method, platform, adapter, operating system, minimal reproduction, expected/actual behavior, and redacted logs. Implement this as a declared AstrBot override of only `.github/ISSUE_TEMPLATE/bug.yml`.

- [ ] Write the PR template with these exact top-level headings:

```markdown
## Problem and user impact
## Linked issue
## Scope and contracts
## Change classification
## RED and GREEN evidence
## Verification commands
## Documentation, changelog, and versioning
## Screenshots or recordings
## Dependencies and licenses
## AI assistance disclosure
## Author checklist
```

The author checklist must cover breaking/security/release classification, DCO sign-off, understood/reviewed AI-assisted changes, absence of secrets/caches/private paths/unrelated changes, and exact test scope.

- [ ] Set CODEOWNERS protection paths for `.github/workflows/`, `.github/dependabot.yml`, `renovate.json5`, `SECURITY.md`, release files, `governance/`, and `CODEOWNERS` itself using `__2718LAB_CODEOWNERS__`.

- [ ] Create concrete mother-repository variants of the Issue Forms, PR template, CODEOWNERS, labeler map, and release categories. Tests must enforce structural parity with tokenized blueprint variants while allowing identity-specific text. Mother CODEOWNERS uses the reviewed 2718labs maintainer team or account resolved during implementation, not a generation token.

- [ ] Map only `area:*` PR labels in `.github/labeler.yml`; do not map `type:*`, status, priority, size, release, or resolution labels.

- [ ] Run the common GREEN:

```powershell
uv run pytest tests/unit/test_blueprint_contract.py tests/unit/test_mother_community.py -q
```

Expected: all common contract tests pass.

- [ ] Commit Tasks 1–3:

```powershell
git add template.yaml blueprint/core .github README.md README.zh-CN.md AGENTS.md CHANGELOG.md CITATION.cff CODE_OF_CONDUCT.md CONTRIBUTING.md GOVERNANCE.md LICENSE MAINTAINERS.md ROADMAP.md SECURITY.md SUPPORT.md tests/unit/test_blueprint_contract.py tests/unit/test_mother_community.py tests/fixtures/expected/core-files.txt
git commit -m "feat: add core repository blueprint"
```

## Task 4: Implement the Python profile

**Files:**

- Create: `blueprint/profiles/python/pyproject.toml`
- Create: `blueprint/profiles/python/uv.lock`
- Create: `blueprint/profiles/python/src/__2718LAB_PACKAGE_IMPORT__/__init__.py`
- Create: `blueprint/profiles/python/tests/test_smoke.py`
- Create: `blueprint/profiles/python/.github/profile-ci.json`
- Create: `tests/integration/test_python_profile.py`

- [ ] Write a failing integration test that generates the Python profile, creates a clean virtual environment through `uv sync --all-groups`, and runs:

```powershell
uv run ruff check .
uv run pyright
uv run pytest -q
uv build
```

Expected initial result: missing Python profile configuration.

- [ ] Author a `src`-layout package. The generated `pyproject.toml` must use Hatchling, require Python 3.12+, declare no runtime dependency by default, and include dev dependencies for pytest, Ruff, and Pyright with bounded major versions.

- [ ] Implement the package smoke contract:

```python
"""__2718LAB_DISPLAY_NAME__ public package."""

__version__ = "0.1.0"


def hello() -> str:
    return "Hello from __2718LAB_DISPLAY_NAME__!"
```

- [ ] Generate `uv.lock` from the rendered fixture, then convert the rendered project name/import tokens back into source tokens without changing dependency resolutions. Verify a freshly rendered lock is accepted by `uv sync --locked`.

- [ ] Add `profile-ci.json` with ordered commands and artifact paths; later workflow rendering consumes this data rather than duplicating commands.

- [ ] Run focused GREEN:

```powershell
uv run pytest tests/integration/test_python_profile.py -q
```

Expected: generation, lint, typecheck, tests, and build pass.

- [ ] Commit:

```powershell
git add blueprint/profiles/python tests/integration/test_python_profile.py template.yaml
git commit -m "feat: add python project profile"
```

## Task 5: Implement the AstrBot plugin profile

**Files:**

- Create: `blueprint/profiles/astrbot/main.py`
- Create: `blueprint/profiles/astrbot/metadata.yaml`
- Create: `blueprint/profiles/astrbot/_conf_schema.json`
- Create: `blueprint/profiles/astrbot/requirements.txt`
- Create: `blueprint/profiles/astrbot/pyproject.toml`
- Create: `blueprint/profiles/astrbot/__2718LAB_PACKAGE_IMPORT__/__init__.py`
- Create: `blueprint/profiles/astrbot/tests/test_metadata.py`
- Create: `blueprint/profiles/astrbot/webui/README.md`
- Create: `blueprint/profiles/astrbot/.github/ISSUE_TEMPLATE/bug.yml`
- Create: `blueprint/profiles/astrbot/.github/profile-ci.json`
- Create: `tests/integration/test_astrbot_profile.py`

- [ ] Write RED tests for required metadata keys, quoted `astrbot_version`, semantic version consistency, importable `main.py` under an AstrBot stub, valid config-schema JSON, no cache/archive output, AGPL derivative enforcement, and the enhanced bug form.

- [ ] Use the currently supported AstrBot v4 event/decorator API established from official AstrBot documentation and the approved hello-world references. Keep framework imports in `main.py`; tests inject a minimal stub and must not require a live bot.

- [ ] `metadata.yaml` must render these keys with consistent values:

```yaml
name: __2718LAB_REPOSITORY_NAME__
display_name: __2718LAB_DISPLAY_NAME__
desc: __2718LAB_DESCRIPTION__
version: 0.1.0
author: 2718lab contributors
repo: https://github.com/__2718LAB_GITHUB_OWNER__/__2718LAB_REPOSITORY_NAME__
astrbot_version: ">=4.0.0"
```

- [ ] `_conf_schema.json` starts as a valid object with one optional `enabled` boolean; `requirements.txt` contains only actual runtime third-party dependencies and may be empty with a comment explaining that AstrBot supplies its API.

- [ ] Set `contains_astrbot_derivative=true` in the profile manifest so non-AGPL generation fails before writing.

- [ ] Run focused GREEN:

```powershell
uv run pytest tests/integration/test_astrbot_profile.py -q
```

Expected: all metadata, import, schema, license, and packaging assertions pass.

- [ ] Commit:

```powershell
git add blueprint/profiles/astrbot tests/integration/test_astrbot_profile.py template.yaml
git commit -m "feat: add astrbot plugin profile"
```

## Task 6: Implement the Node profile

**Files:**

- Create: `blueprint/profiles/node/package.json`
- Create: `blueprint/profiles/node/pnpm-lock.yaml`
- Create: `blueprint/profiles/node/tsconfig.json`
- Create: `blueprint/profiles/node/eslint.config.js`
- Create: `blueprint/profiles/node/vitest.config.ts`
- Create: `blueprint/profiles/node/src/index.ts`
- Create: `blueprint/profiles/node/tests/index.test.ts`
- Create: `blueprint/profiles/node/.github/profile-ci.json`
- Create: `tests/integration/test_node_profile.py`

- [ ] Write a failing integration test that generates the Node profile and runs `pnpm install --frozen-lockfile`, `pnpm lint`, `pnpm typecheck`, `pnpm test -- --run`, and `pnpm build`.

- [ ] Pin the pnpm major through `packageManager`, use ESM consistently, set Node engine to an actively supported LTS range, and bound all development dependencies by reviewed major versions. No install script may download or execute an unpinned binary.

- [ ] Implement a typed public function and Vitest contract:

```typescript
export function hello(name: string): string {
  return `Hello, ${name}!`;
}
```

- [ ] Render the project once, run `pnpm install --lockfile-only`, restore source tokens only in project-owned identity fields, and prove `--frozen-lockfile` succeeds in a second clean render.

- [ ] Run focused GREEN:

```powershell
uv run pytest tests/integration/test_node_profile.py -q
```

Expected: all Node commands pass.

- [ ] Commit:

```powershell
git add blueprint/profiles/node tests/integration/test_node_profile.py template.yaml
git commit -m "feat: add node project profile"
```

## Task 7: Implement the Web profile with explicit Node inheritance

**Files:**

- Create: `blueprint/profiles/web/index.html`
- Create: `blueprint/profiles/web/vite.config.ts`
- Create: `blueprint/profiles/web/src/main.tsx`
- Create: `blueprint/profiles/web/src/App.tsx`
- Create: `blueprint/profiles/web/src/app.css`
- Create: `blueprint/profiles/web/public/favicon.svg`
- Create: `blueprint/profiles/web/tests/App.test.tsx`
- Create: `blueprint/profiles/web/e2e/home.spec.ts`
- Create: `blueprint/profiles/web/playwright.config.ts`
- Create: `blueprint/profiles/web/.github/profile-ci.json`
- Create: `tests/integration/test_web_profile.py`
- Modify: `template.yaml`

- [ ] Write RED tests proving Web inherits Node tooling, removes Node-only `src/index.ts` and `tests/index.test.ts`, adds React/Vite/DOM test dependencies, and runs lint/typecheck/unit test/build. Browser execution is a separate opt-in test marked `browser` and must use a deterministic local server.

- [ ] Declare exactly these Web removals in `template.yaml`:

```json
{
  "web": ["src/index.ts", "tests/index.test.ts"]
}
```

Any Web collision beyond paths explicitly listed in `allowed_overrides.web` must fail generation.

- [ ] Build an accessible starter page with one `h1`, a project description, documentation link, visible keyboard focus, responsive layout, reduced-motion handling, and no remote font/image dependency.

- [ ] Configure Playwright to bind only to `127.0.0.1`, reuse no external server, capture traces only on first retry, and never start during ordinary unit tests.

- [ ] Run focused GREEN:

```powershell
uv run pytest tests/integration/test_web_profile.py -q
```

Expected: generation, frozen install, lint, typecheck, unit tests, and build pass; browser test is separately reported.

- [ ] Commit:

```powershell
git add blueprint/profiles/web tests/integration/test_web_profile.py template.yaml
git commit -m "feat: add web application profile"
```

## Task 8: Add the complete profile/pack/license matrix

**Files:**

- Create: `tests/integration/test_profile_matrix.py`
- Create: `tests/snapshots/profile-file-sets.json`
- Modify: `tools/template_tools/validation.py` if Phase 1 has introduced it; otherwise create it here only for generated-tree semantic checks.

- [ ] Generate cases for every profile with: default packs, no packs, only automation-max, only fun, explicit AGPL; plus MIT and Apache for legal non-AstrBot profiles. Assert AstrBot MIT/Apache cases fail before target creation.

- [ ] For each successful case assert: expected normalized file set, no unresolved token, one license, one language switch, all local Markdown links resolve, package/metadata/repository names agree, scripts reference existing commands, no cache/private path, state digest verifies, and a duplicate init refuses safely.

- [ ] Run the RED before adding snapshots:

```powershell
uv run pytest tests/integration/test_profile_matrix.py -q
```

Expected: missing reviewed snapshot or cross-file validation failures.

- [ ] Generate candidate snapshots into `$env:CODEX_TASK_TEMP`, inspect every file-list change, then copy only the reviewed normalized JSON snapshot into `tests/snapshots/profile-file-sets.json`. Snapshot update must require an explicit `UPDATE_SNAPSHOTS=1` environment variable.

- [ ] Run the full Phase 2 GREEN:

```powershell
uv run pytest tests/unit/test_blueprint_contract.py tests/integration/test_python_profile.py tests/integration/test_astrbot_profile.py tests/integration/test_node_profile.py tests/integration/test_web_profile.py tests/integration/test_profile_matrix.py -q
uv run ruff check tools tests
uv run pyright tools tests
```

Expected: all tests and static checks pass; any unavailable Node/browser runtime is `BLOCKED_ENVIRONMENT`, not silently skipped for final acceptance.

- [ ] Run `git diff --check`, inspect `git status --short`, and confirm all intended files are committed. If a consolidating commit is needed:

```powershell
git add template.yaml blueprint/core blueprint/profiles tests
git commit -m "feat: add repository blueprints and project profiles"
```

- [ ] Report profile-by-profile command results, snapshots reviewed, current commit, and remaining automation dependencies. Phase 2 is `PASS` only when every required non-browser profile command is green and the worktree is clean.
