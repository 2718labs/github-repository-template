# 2718lab GitHub Repository Template

[English](README.md) | [简体中文](README.zh-CN.md)

The source repository for deterministically generating governed 2718labs repositories. The planned
public identity is
[`2718labs/github-repository-template`](https://github.com/2718labs/github-repository-template).

## Status

Implementation proceeds through reviewed phase plans. Local generation evidence does not imply that
the public repository, settings, apps, or releases have been configured.

## Profiles

- **Python** provides a `src` layout, uv lock, pytest, Ruff, Pyright, and build configuration.
- **AstrBot** provides plugin metadata, schema validation, a framework stub test, and AGPL safeguards.
- **Node** provides pnpm, TypeScript, ESLint, Vitest, and a frozen lockfile.
- **Web** extends Node with Vite, React, accessible UI defaults, and opt-in Playwright smoke tests.

## Defaults and packs

Generation requires an explicit profile. AGPL-3.0-only is the default license. Automation Max and
Fun Pack are enabled by default; Fun Pack remains advisory and cannot gain merge, release, security,
or administration authority.

## Offline generation

From a clean checkout with dependencies already synchronized, preview and generate without remote
mutation:

```text
.venv/Scripts/python.exe tools/init.py --help
.venv/Scripts/python.exe tools/init.py --dry-run --profile python --repository-name example-project --year 2026
```

On POSIX systems, use `.venv/bin/python`. Review the exact plan before choosing a new empty target.

## Remote-plan safety

Remote configuration has separate plan and apply phases. Plan output is non-mutating; any later apply
must bind to the reviewed plan hash, explicit target, current remote state, and retained receipt.
Destructive pruning, billing changes, app installation, release publication, and unexpected drift are
outside ordinary apply.

## External apps

Generated configuration may describe an external GitHub App, requested permissions, and installation
URL. No app is active until an administrator installs it and an independent permission check passes.
The template never purchases a plan or simulates installation with browser automation.

## Verification

Run checks with the checked-in environment, then inspect scope and status:

```text
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/ruff.exe check .
.venv/Scripts/pyright.exe
git diff --check
git status --short
```

Classify unavailable platform or remote checks explicitly; do not promote a focused pass into full
acceptance.

## License policy

Generated repositories default to AGPL-3.0-only and may explicitly select MIT or Apache-2.0 when
compatible. AstrBot work that vendors or derives non-trivial AstrBot core code remains AGPL-3.0-only.
Official license payloads are copied byte-for-byte; do not paraphrase them. This repository's terms
are in [LICENSE](LICENSE).

## Design and plans

- [Approved design](docs/superpowers/specs/2026-08-16-2718lab-github-repository-template-design.md)
- [Phase 1 generator core](docs/superpowers/plans/2026-08-16-2718lab-template-phase-1-generator-core.md)
- [Phase 2 blueprints and profiles](docs/superpowers/plans/2026-08-16-2718lab-template-phase-2-blueprints-profiles.md)
- [Phase 3 governance and remote](docs/superpowers/plans/2026-08-16-2718lab-template-phase-3-governance-remote.md)
- [Phase 4 automation and release](docs/superpowers/plans/2026-08-16-2718lab-template-phase-4-automation-release-fun.md)
- [Phase 5 acceptance and publication](docs/superpowers/plans/2026-08-16-2718lab-template-phase-5-acceptance-publication.md)

## Governance, security, and support

Contribution and decision rules are in [CONTRIBUTING.md](CONTRIBUTING.md) and
[GOVERNANCE.md](GOVERNANCE.md). Report vulnerabilities only through [SECURITY.md](SECURITY.md), and
use [SUPPORT.md](SUPPORT.md) for usage boundaries.
