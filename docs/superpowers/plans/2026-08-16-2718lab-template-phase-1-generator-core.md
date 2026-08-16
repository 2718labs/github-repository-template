# 2718lab Template Phase 1 Generator Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement an offline, deterministic, standard-library-only generator that safely composes declared layers into an empty directory and records reproducible state.

**Architecture:** Strict JSON-compatible YAML manifests are loaded into frozen dataclasses. A render planner validates paths, inheritance, collisions, removals, license rules, and token coverage before writing anything. Files are rendered into a sibling staging directory and atomically published only after tree validation; the CLI and shell wrappers call the same code path.

**Tech Stack:** Python 3.12+, standard-library runtime, `uv`, pytest, Ruff, Pyright.

---

## Phase boundary

This phase owns only:

- root Python tooling files;
- `template.yaml` schema and minimal fixture layers;
- `tools/init.py`, `tools/verify.py`, and `tools/template_tools/{errors,models,manifest,paths,render,state,licenses,cli}.py`;
- `scripts/init.ps1`, `scripts/init.sh`;
- generator-focused unit and integration tests.
- an empty-schema `governance/actions.lock.json` required by the manifest; Phase 4 resolves and populates it before workflow rendering.

It does not author the production blueprints, GitHub API clients, governance manifests, workflows, bots, or remote state.

Run the environment preamble from the master plan before every test session.

## Task 1: Bootstrap the testable Python project

**Files:**

- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `.gitattributes`
- Create: `.editorconfig`
- Create: `tools/template_tools/__init__.py`
- Create: `tests/conftest.py`
- Create: `tests/unit/test_project_contract.py`

- [ ] Add `tests/unit/test_project_contract.py` first:

```python
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_generator_public_entry_points_exist() -> None:
    expected = (
        ROOT / "tools" / "init.py",
        ROOT / "tools" / "verify.py",
        ROOT / "scripts" / "init.ps1",
        ROOT / "scripts" / "init.sh",
    )
    missing = [path.relative_to(ROOT).as_posix() for path in expected if not path.is_file()]
    assert missing == []
```

- [ ] Run the genuine RED with the host Python:

```powershell
python -m pytest tests/unit/test_project_contract.py -q
```

Expected: collection fails because pytest is not installed, or the assertion reports the four missing entry points. Record the exact failure in `docs/verification/phase-1-red.md` after that directory is introduced in Phase 5; do not fabricate it now.

- [ ] Create `pyproject.toml` with this contract:

```toml
[build-system]
requires = ["hatchling>=1.27,<2"]
build-backend = "hatchling.build"

[project]
name = "2718lab-github-repository-template"
version = "0.1.0"
description = "Deterministic repository-template generator and governance tooling for 2718lab"
requires-python = ">=3.12"
dependencies = []

[dependency-groups]
dev = [
  "pytest>=8.4,<9",
  "pytest-cov>=6.2,<7",
  "pyright>=1.1.403,<2",
  "ruff>=0.12,<1",
]

[tool.hatch.build.targets.wheel]
packages = ["tools/template_tools"]

[tool.pytest.ini_options]
addopts = "--strict-config --strict-markers"
testpaths = ["tests"]

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B", "SIM", "RUF"]

[tool.pyright]
pythonVersion = "3.12"
typeCheckingMode = "strict"
include = ["tools", "tests"]
```

- [ ] Create the four empty-safe public entry files required by the contract. Each Python entry must contain only imports and a `main()` call; wrappers will be filled in Task 7.

- [ ] Add ignore rules only for reproducible local outputs:

```gitignore
.venv/
.pytest_cache/
.ruff_cache/
.coverage
htmlcov/
__pycache__/
*.py[cod]
.generated-tests/
docs/verification/private/
```

- [ ] Run `uv lock`, then `uv sync --all-groups`.

- [ ] Run the GREEN:

```powershell
uv run pytest tests/unit/test_project_contract.py -q
```

Expected: `1 passed`.

- [ ] Commit:

```powershell
git add pyproject.toml uv.lock .gitignore .gitattributes .editorconfig tools scripts tests
git commit -m "test: bootstrap template generator contract"
```

## Task 2: Add strict manifest models and parsing

**Files:**

- Create: `template.yaml`
- Create: `governance/actions.lock.json`
- Create: `tools/template_tools/errors.py`
- Create: `tools/template_tools/models.py`
- Create: `tools/template_tools/manifest.py`
- Create: `tests/unit/test_manifest.py`
- Create: `tests/fixtures/manifest/minimal.json`

- [ ] Write failing tests covering a valid manifest, unknown top-level key, unknown profile key, profile-inheritance cycle, missing layer directory, and non-JSON syntax.

The first test fixture must use this exact shape:

```json
{
  "schema_version": 1,
  "token_prefix": "__2718LAB_",
  "token_suffix": "__",
  "profiles": {
    "python": {"layers": ["blueprint/profiles/python"], "extends": [], "contains_astrbot_derivative": false},
    "web": {"layers": ["blueprint/profiles/web"], "extends": ["node"], "contains_astrbot_derivative": false},
    "node": {"layers": ["blueprint/profiles/node"], "extends": [], "contains_astrbot_derivative": false}
  },
  "packs": {
    "automation-max": {"layers": ["blueprint/packs/automation-max"]},
    "fun": {"layers": ["blueprint/packs/fun"]}
  },
  "licenses": {
    "AGPL-3.0-only": "blueprint/licenses/AGPL-3.0-only.txt",
    "MIT": "blueprint/licenses/MIT.txt",
    "Apache-2.0": "blueprint/licenses/Apache-2.0.txt"
  },
  "defaults": {"packs": ["automation-max", "fun"], "license": "AGPL-3.0-only"},
  "allowed_overrides": {},
  "removals": {},
  "action_lock": "governance/actions.lock.json"
}
```

- [ ] Run the RED:

```powershell
uv run pytest tests/unit/test_manifest.py -q
```

Expected: import failure for `template_tools.manifest`.

- [ ] Implement `TemplateError` subclasses with stable error codes:

```python
class TemplateError(RuntimeError):
    code = "TEMPLATE_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(f"{self.code}: {message}")


class ManifestError(TemplateError):
    code = "MANIFEST_INVALID"


class PathSafetyError(TemplateError):
    code = "PATH_UNSAFE"


class RenderError(TemplateError):
    code = "RENDER_INVALID"


class StateError(TemplateError):
    code = "STATE_INVALID"
```

- [ ] Implement frozen models for `LayerSpec`, `ProfileSpec`, `PackSpec`, `TemplateManifest`, and `GenerationRequest`. Every profile must declare boolean `contains_astrbot_derivative`; a child may not declare `false` when any ancestor declares `true`, and defensive policy checks use the logical OR across the complete ancestor closure. `GenerationRequest` must require a profile and normalize repository name, Python import name, display name, license, and selected packs.

- [ ] Create the bootstrap action lock with exact content; Phase 4 replaces the empty action map through its reviewed resolver:

```json
{
  "schema_version": 1,
  "actions": {}
}
```

- [ ] Implement `load_manifest(path: Path) -> TemplateManifest` with strict JSON decoding that rejects duplicate exact keys in every object before schema validation. Reject booleans where integers are required, duplicate logical names after case-folding, unknown keys at every modeled level, inheritance cycles, paths outside the repository, and absent layer/license/action-lock files.

- [ ] Make inheritance resolution deterministic with depth-first traversal and a stable first-seen layer order. Reject a profile that reaches itself through any chain.

- [ ] Run focused GREEN and static checks:

```powershell
uv run pytest tests/unit/test_manifest.py -q
uv run ruff check tools/template_tools/errors.py tools/template_tools/models.py tools/template_tools/manifest.py tests/unit/test_manifest.py
uv run pyright tools/template_tools/errors.py tools/template_tools/models.py tools/template_tools/manifest.py
```

Expected: all tests pass; Ruff and Pyright exit 0.

- [ ] Commit:

```powershell
git add template.yaml governance/actions.lock.json tools/template_tools tests/unit/test_manifest.py tests/fixtures/manifest
git commit -m "feat: add strict template manifest contract"
```

## Task 3: Enforce target and path safety before writes

**Files:**

- Create: `tools/template_tools/paths.py`
- Create: `tests/unit/test_paths.py`

- [ ] Add parameterized failing tests for: missing target parent, nonempty target, target equal to repository root, target inside blueprint, `..` output path, absolute output path, Windows drive-qualified output path, case-insensitive collision, symlink source, and a normal empty target.

- [ ] Run the RED:

```powershell
uv run pytest tests/unit/test_paths.py -q
```

Expected: import failure for `template_tools.paths`.

- [ ] Implement these public functions:

```python
def ensure_safe_target(repo_root: Path, target: Path) -> Path:
    """Return an absolute target only when it is outside source roots and empty or absent."""


def normalize_output_path(value: str) -> PurePosixPath:
    """Reject absolute, drive-qualified, empty, dot, parent, and NUL-containing paths."""


def ensure_within(root: Path, candidate: Path) -> Path:
    """Resolve both paths and reject candidates not contained by root."""


def iter_regular_files(layer: Path) -> list[Path]:
    """Return sorted regular files and reject symlinks or special files."""
```

The implementation must use `Path.resolve(strict=False)`, `os.path.commonpath`, `PurePosixPath`, `lstat`, and case-folded collision keys. It must not create or delete the requested target during validation.

- [ ] Run GREEN and path-focused checks:

```powershell
uv run pytest tests/unit/test_paths.py -q
uv run ruff check tools/template_tools/paths.py tests/unit/test_paths.py
uv run pyright tools/template_tools/paths.py
```

Expected: all commands exit 0.

- [ ] Commit:

```powershell
git add tools/template_tools/paths.py tests/unit/test_paths.py
git commit -m "feat: fail closed on unsafe generation paths"
```

## Task 4: Compose layers and render tokens deterministically

**Files:**

- Create: `tools/template_tools/render.py`
- Create: `tests/unit/test_render.py`
- Create: `tests/fixtures/render/core/README.md`
- Create: `tests/fixtures/render/profile/src/__2718LAB_PACKAGE_IMPORT__/__init__.py`
- Create: `tests/fixtures/render/pack/.github/workflows/fun.yml`

- [ ] Add failing tests for layer ordering, inherited layers, undeclared collision, declared override, declared removal, path token rendering, UTF-8 content rendering, binary-copy behavior, LF normalization for text, executable-bit preservation on POSIX, unresolved token detection, and identical output tree digest on repeated planning.

- [ ] Run the RED:

```powershell
uv run pytest tests/unit/test_render.py -q
```

Expected: import failure for `template_tools.render`.

- [ ] Implement immutable `PlannedFile` and `RenderPlan` models. A planned file records normalized output path, source path, source layer, mode, binary flag, rendered bytes, and SHA-256.

- [ ] Implement token parsing with this exact regular expression:

```python
TOKEN_PATTERN = re.compile(rb"__2718LAB_[A-Z0-9_]+__")
```

Supported initial tokens are:

```text
__2718LAB_REPOSITORY_NAME__
__2718LAB_DISPLAY_NAME__
__2718LAB_DESCRIPTION__
__2718LAB_PACKAGE_IMPORT__
__2718LAB_LICENSE_SPDX__
__2718LAB_YEAR__
__2718LAB_GITHUB_OWNER__
__2718LAB_DEFAULT_BRANCH__
```

- [ ] Implement `plan_render(manifest, request, repo_root) -> RenderPlan` without writes. It must resolve layers in the global order, apply declared removals before the removing layer, accept a collision only when the exact path and overriding layer are declared, and sort final paths by their POSIX string.

- [ ] Implement `materialize(plan, target)` by creating a unique sibling staging directory under the target parent, writing only planned paths, re-hashing every file, writing state last, and renaming the staging directory to the absent final target. On any exception, leave the requested target absent and retain no untracked staging directory.

- [ ] Run GREEN and determinism checks:

```powershell
uv run pytest tests/unit/test_render.py -q
uv run ruff check tools/template_tools/render.py tests/unit/test_render.py
uv run pyright tools/template_tools/render.py
```

Expected: all commands exit 0.

- [ ] Commit:

```powershell
git add tools/template_tools/render.py tests/unit/test_render.py tests/fixtures/render
git commit -m "feat: add deterministic layered renderer"
```

## Task 5: Add license policy and reproducible state

**Files:**

- Create: `blueprint/licenses/AGPL-3.0-only.txt`
- Create: `blueprint/licenses/MIT.txt`
- Create: `blueprint/licenses/Apache-2.0.txt`
- Create: `blueprint/licenses/digests.json`
- Create: `tools/template_tools/licenses.py`
- Create: `tools/template_tools/state.py`
- Create: `tools/template_tools/safeio.py`
- Create: `tests/unit/test_licenses.py`
- Create: `tests/unit/test_state.py`

- [ ] Obtain full canonical license texts from the official SPDX license-list data or GNU/OSI source, normalize to UTF-8 LF with one final newline, calculate SHA-256, and record exact digests in `digests.json`. Do not copy license text from an arbitrary template repository.

- [ ] Write failing tests that detect any altered license byte, reject MIT/Apache for `profile=astrbot` when `contains_astrbot_derivative=true`, permit those licenses for an original non-AstrBot profile, and default omitted license to AGPL-3.0-only.

- [ ] Write failing state tests asserting this exact stable key set:

```json
{
  "schema_version": 1,
  "template_source_commit": "40-hex",
  "template_manifest_sha256": "64-hex",
  "action_lock_sha256": "64-hex",
  "profile": "python",
  "packs": ["automation-max", "fun"],
  "license": "AGPL-3.0-only",
  "inputs": {
    "default_branch": "main",
    "description": "",
    "display_name": "sample-repo",
    "github_owner": "2718labs",
    "package_import": "sample_repo",
    "repository_name": "sample-repo",
    "year": 2026
  },
  "files": [],
  "tree_sha256": "64-hex"
}
```

- [ ] Run the RED:

```powershell
uv run pytest tests/unit/test_licenses.py tests/unit/test_state.py -q
```

Expected: import failures for the two missing modules.

- [ ] Implement license verification and state serialization with sorted keys, two-space indentation, UTF-8, LF, and one final newline. The state file list must contain path, mode, and SHA-256 but no local absolute source path or timestamp.

- [ ] Treat the `inputs` object as an extension map over the normalized request baseline. Always record `repository_name`, `package_import`, `display_name`, `description`, `github_owner`, `default_branch`, and `year`; reject custom values for those reserved keys. Parsing must reconstruct `GenerationRequest` and reject any non-canonical profile, pack, SPDX identifier, or baseline value.

- [ ] Use one ancestor-fenced regular-file reader for manifest, action-lock, catalog, license, state-provenance, and render-source bytes. It snapshots the complete lexical ancestor chain before and after an fd-bound read and returns no bytes on observable drift. Record the portable stdlib boundary honestly: a hostile ancestor swap and restore completed wholly between the two snapshots cannot be excluded without platform-specific directory-handle traversal.

- [ ] Verify generated output with two complete tree snapshots. Compare directory identities and entry sets plus every leaf identity, mode, and byte payload; reject unrecorded empty directories, require the POSIX state-file mode to be `0644`, and allow `.2718lab` only as the state parent unless ordinary recorded files require other directories.

- [ ] Validate every `PlannedFile` through the same renderer boundary before state construction or materialization: an exact `Path` source lexically inside the repository, a canonical non-empty ASCII layer id, an exact boolean binary flag, canonical mode and digest, and a safe normalized output path. Empty attachment batches are invalid.

- [ ] Run GREEN:

```powershell
uv run pytest tests/unit/test_licenses.py tests/unit/test_state.py -q
uv run ruff check tools/template_tools/licenses.py tools/template_tools/state.py tests/unit/test_licenses.py tests/unit/test_state.py
uv run pyright tools/template_tools/licenses.py tools/template_tools/state.py
```

Expected: all commands exit 0.

- [ ] Commit:

```powershell
git add blueprint/licenses tools/template_tools/licenses.py tools/template_tools/state.py tests/unit/test_licenses.py tests/unit/test_state.py
git commit -m "feat: enforce license and generation state policy"
```

## Task 6: Implement the canonical CLI and verification entry point

**Files:**

- Create: `tools/template_tools/cli.py`
- Modify: `tools/init.py`
- Modify: `tools/verify.py`
- Create: `tests/integration/test_init_cli.py`
- Create: `tests/integration/test_verify_cli.py`
- Create: `blueprint/core/README.md`
- Create: `blueprint/profiles/python/src/__2718LAB_PACKAGE_IMPORT__/__init__.py`
- Create: `blueprint/packs/automation-max/.2718lab-pack`
- Create: `blueprint/packs/fun/.2718lab-pack`

- [ ] Write CLI tests using subprocess and the real entry point. Cover required `--profile`, legal profile listing, `--target`, normalized `--name`, `--description`, `--owner`, `--license`, repeated `--pack`, `--no-default-packs`, `--dry-run`, `--json`, duplicate invocation, unsafe target, bad token input, and exit codes.

Required exit-code contract:

```text
0 success
2 CLI usage error
10 manifest invalid
11 path unsafe
12 render invalid
13 state invalid
20 verification failed
```

- [ ] Run the RED:

```powershell
uv run pytest tests/integration/test_init_cli.py tests/integration/test_verify_cli.py -q
```

Expected: failures because the entry points do not provide the contract.

- [ ] Implement `tools/init.py` as:

```python
from template_tools.cli import generator_main


if __name__ == "__main__":
    raise SystemExit(generator_main())
```

- [ ] Implement CLI normalization and stable JSON output. Human output may include concise progress; JSON mode writes one JSON object to stdout and diagnostics to stderr. Dry-run must produce the same normalized plan digest as a later write.

- [ ] Implement `tools/verify.py generated PATH --state PATH/.2718lab/template-state.json` to re-hash all recorded files, reject missing/extra generated files outside an explicit ignored set, scan all UTF-8 text for unresolved tokens, and report stable rule IDs.

- [ ] Run GREEN:

```powershell
uv run pytest tests/integration/test_init_cli.py tests/integration/test_verify_cli.py -q
uv run python tools/init.py --profile python --name sample-project --target "$env:CODEX_TASK_TEMP\sample-python" --year 2026 --dry-run --json
```

Expected: tests pass; dry-run exits 0 and emits one JSON object with `status: "planned"` and a 64-hex `tree_sha256`.

- [ ] Commit:

```powershell
git add tools/init.py tools/verify.py tools/template_tools/cli.py tests/integration blueprint/core blueprint/profiles/python blueprint/packs
git commit -m "feat: expose deterministic generator cli"
```

## Task 7: Add thin PowerShell and Bash wrappers

**Files:**

- Modify: `scripts/init.ps1`
- Modify: `scripts/init.sh`
- Create: `tests/integration/test_wrappers.py`

- [ ] Write failing tests that invoke each available shell wrapper with `--dry-run --json`, compare its parsed JSON to direct `python tools/init.py`, verify exit-code propagation, and prove paths with spaces work. Skip Bash only when `bash` is not installed and report the skip explicitly.

- [ ] Run the RED:

```powershell
uv run pytest tests/integration/test_wrappers.py -q
```

Expected: wrapper contract failures.

- [ ] Implement `scripts/init.ps1` without changing argument semantics:

```powershell
[CmdletBinding()]
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
$repoRoot = Split-Path -Parent $PSScriptRoot
& python (Join-Path $repoRoot 'tools\init.py') @Arguments
exit $LASTEXITCODE
```

- [ ] Implement `scripts/init.sh` without argument rewriting:

```bash
#!/usr/bin/env bash
set -euo pipefail
repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 "$repo_root/tools/init.py" "$@"
```

- [ ] Run GREEN:

```powershell
uv run pytest tests/integration/test_wrappers.py -q
```

Expected: PowerShell path passes; Bash passes or has one environment-only skip.

- [ ] Commit:

```powershell
git add scripts tests/integration/test_wrappers.py
git commit -m "feat: add portable generator wrappers"
```

## Task 8: Phase 1 regression and handoff

- [ ] Run the complete phase suite:

```powershell
uv run pytest tests/unit tests/integration/test_init_cli.py tests/integration/test_verify_cli.py tests/integration/test_wrappers.py -q
uv run ruff check tools tests
uv run pyright tools tests
```

Expected: all executed tests pass, with at most the documented Bash availability skip; static checks exit 0.

- [ ] Generate the same fixture twice into two distinct empty targets and compare normalized file hashes:

```powershell
$one = Join-Path $env:CODEX_TASK_TEMP 'determinism-one'
$two = Join-Path $env:CODEX_TASK_TEMP 'determinism-two'
uv run python tools/init.py --profile python --name determinism --target $one --year 2026 --json
uv run python tools/init.py --profile python --name determinism --target $two --year 2026 --json
uv run python tools/verify.py generated $one
uv run python tools/verify.py generated $two
```

Expected: both verify commands pass and both state files contain the same `tree_sha256`.

- [ ] Confirm the requested targets refuse a second generation attempt without losing their original state.

- [ ] Inspect `git status --short`, `git diff --check`, and `git log --oneline -8`. Preserve unrelated files and stop on unexpected changes.

- [ ] If the phase has several green commits, retain them. If it has uncommitted intended changes, commit them with:

```powershell
git add pyproject.toml uv.lock template.yaml tools scripts blueprint/licenses blueprint/core blueprint/profiles/python blueprint/packs tests
git commit -m "feat: add deterministic template generator core"
```

- [ ] Report exact commands, pass counts, skips, current commit, changed paths, and any remaining Phase 2 dependency. Phase 1 status is `PASS` only if the worktree is clean and all required checks are current.
