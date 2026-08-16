"""Subprocess contract tests for the canonical repository generator."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import template_tools.cli as cli_module
import template_tools.paths as paths_module
import template_tools.render as render_module
from template_tools.cli import generator_main
from template_tools.models import GenerationRequest, TemplateManifest
from template_tools.render import RenderPlan

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "tools" / "init.py"
PYTHON = sys.executable
CODEOWNER = "@2718labs/maintainers"


def _environment(overrides: dict[str, str] | None = None) -> dict[str, str]:
    environment = dict(os.environ)
    environment.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    if overrides is not None:
        environment.update(overrides)
    return environment


def _run(
    entry_point: Path,
    arguments: list[str],
    *,
    cwd: Path = ROOT,
    environment_overrides: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, str(entry_point), *arguments],
        cwd=cwd,
        env=_environment(environment_overrides),
        check=False,
        capture_output=True,
        text=True,
        shell=False,
    )


def _run_raw(entry_point: Path, arguments: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [PYTHON, str(entry_point), *arguments],
        cwd=ROOT,
        env=_environment(),
        check=False,
        capture_output=True,
        text=False,
        shell=False,
    )


def _run_generator_public_subprocess(arguments: list[str]) -> subprocess.CompletedProcess[bytes]:
    encoded = base64.b64encode(json.dumps(arguments, ensure_ascii=True).encode("ascii")).decode(
        "ascii"
    )
    source = (
        "import base64,json; "
        "from template_tools.cli import generator_main; "
        f"arguments=json.loads(base64.b64decode('{encoded}')); "
        "raise SystemExit(generator_main(arguments))"
    )
    environment = _environment()
    current_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = str(ROOT / "tools") + (
        os.pathsep + current_pythonpath if current_pythonpath else ""
    )
    return subprocess.run(
        [PYTHON, "-c", source],
        cwd=ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=False,
        shell=False,
    )


def _arguments(
    target: Path,
    *,
    profile: str = "python",
    name: str = "Sample Project",
    year: str = "2026",
    codeowner: str | None = CODEOWNER,
) -> list[str]:
    arguments = [
        "--profile",
        profile,
        "--name",
        name,
        "--target",
        str(target),
        "--year",
        year,
    ]
    if codeowner is not None:
        arguments.extend(("--codeowner", codeowner))
    return arguments


def _json_result(result: subprocess.CompletedProcess[str]) -> dict[str, object]:
    payload = json.loads(result.stdout)
    assert isinstance(payload, dict)
    value = cast(dict[str, object], payload)
    assert result.stdout == (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    )
    return value


def _assert_json_error(result: subprocess.CompletedProcess[str], *, code: int, error: str) -> None:
    assert result.returncode == code
    assert _json_result(result) == {"code": code, "error": error, "status": "error"}
    assert "Traceback" not in result.stderr


def _tree_snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _copy_cli_repository(
    tmp_path: Path,
    *,
    manifest_bytes: bytes | None = None,
    name: str = "copied repository",
) -> Path:
    repository = tmp_path / name
    shutil.copytree(
        ROOT / "tools",
        repository / "tools",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )
    shutil.copytree(ROOT / "blueprint", repository / "blueprint")
    shutil.copytree(ROOT / "governance", repository / "governance")
    (repository / "template.yaml").write_bytes(
        ROOT.joinpath("template.yaml").read_bytes() if manifest_bytes is None else manifest_bytes
    )
    shutil.copy2(ROOT / ".gitignore", repository / ".gitignore")
    return repository


def _git_environment() -> dict[str, str]:
    environment = {
        key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")
    }
    environment.update({"LC_ALL": "C", "LANG": "C", "LANGUAGE": "C"})
    return environment


def _git(repository: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [
            "git",
            "-c",
            f"safe.directory={repository}",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.autocrlf=false",
            "-C",
            str(repository),
            *arguments,
        ],
        env=_git_environment(),
        check=False,
        capture_output=True,
        text=True,
        shell=False,
    )
    assert result.returncode == 0, result.stderr
    return result


def _committed_cli_repository(tmp_path: Path, *, name: str) -> Path:
    repository = _copy_cli_repository(tmp_path, name=name)
    ignore_path = repository / ".gitignore"
    ignore_path.write_bytes(ignore_path.read_bytes() + b"\n*.authority-ignored\n")
    _git(repository, "init")
    _git(repository, "config", "user.email", "fixture@example.invalid")
    _git(repository, "config", "user.name", "Fixture")
    _git(repository, "add", ".")
    _git(repository, "commit", "-m", f"fixture {name}")
    return repository


def test_cli_fixture_copy_excludes_worktree_git_pointer(tmp_path: Path) -> None:
    repository = _copy_cli_repository(tmp_path, name="git pointer exclusion")

    assert not repository.joinpath(".git").exists()


def _head(repository: Path) -> str:
    return _git(repository, "rev-parse", "--verify", "HEAD^{commit}").stdout.strip()


@pytest.mark.skipif(os.name != "nt", reason="Windows safe.directory syntax regression")
def test_git_normalizes_only_the_safe_directory_argument(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "source authority"
    repository.mkdir()
    invocations: list[tuple[list[str], dict[str, object]]] = []

    def capture_run(arguments: list[str], **options: object) -> subprocess.CompletedProcess[bytes]:
        invocations.append((arguments, options))
        return subprocess.CompletedProcess(arguments, 0, stdout=b"ok\n", stderr=b"")

    monkeypatch.setattr(cli_module.subprocess, "run", capture_run)
    git_command = cli_module.__dict__["_git"]

    assert git_command(repository, "status", "--porcelain") == b"ok\n"

    assert len(invocations) == 1
    command, options = invocations[0]
    assert command[2] == f"safe.directory={repository.resolve().as_posix()}"
    assert command[command.index("-C") + 1] == str(repository)
    assert options["shell"] is False


@pytest.mark.parametrize("control", ("\x00", "\r", "\n", "\x1f", "\x7f"))
def test_git_rejects_control_character_in_safe_directory_before_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, control: str
) -> None:
    repository = Path(f"{tmp_path}{os.sep}authority{control}safe.directory=*")

    def capture_run(arguments: list[str], **options: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(arguments, 0, stdout=b"ok\n", stderr=b"")

    monkeypatch.setattr(cli_module.subprocess, "run", capture_run)
    git_command = cli_module.__dict__["_git"]

    with pytest.raises(cli_module.StateError, match="repository path is invalid"):
        git_command(repository, "status", "--porcelain")


def _tamper_render_output(source: Path) -> None:
    original = source.read_text(encoding="utf-8")
    needle = 'b"__2718LAB_REPOSITORY_NAME__": request.repository_name,'
    replacement = 'b"__2718LAB_REPOSITORY_NAME__": request.repository_name + "-tampered",'
    assert needle in original
    source.write_text(original.replace(needle, replacement, 1), encoding="utf-8")


def test_generator_entry_point_is_importable() -> None:
    assert callable(generator_main)


def test_help_lists_stably_sorted_legal_profiles_licenses_and_packs() -> None:
    result = _run(INIT, ["--help"])

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert "{astrbot,node,python,web}" in result.stdout
    assert "{AGPL-3.0-only,Apache-2.0,MIT}" in result.stdout
    assert "{automation-max,fun}" in result.stdout
    assert "--year" in result.stdout
    assert "--codeowner" in result.stdout


def test_repeatable_codeowner_is_normalized_and_recorded_independently_of_owner(
    tmp_path: Path,
) -> None:
    repository = _committed_cli_repository(tmp_path, name="codeowner normalization source")
    target = tmp_path / "codeowner target"
    result = _run(
        repository / "tools" / "init.py",
        [
            *_arguments(target),
            "--owner",
            "Unrelated-Owner",
            "--codeowner",
            "@Zed",
            "--codeowner",
            "@2718Labs/Maintainers",
            "--codeowner",
            "@zed",
            "--no-default-packs",
            "--json",
        ],
        cwd=repository,
    )

    assert result.returncode == 0, result.stderr
    state = json.loads(target.joinpath(".2718lab", "template-state.json").read_bytes())
    assert state["inputs"]["github_owner"] == "unrelated-owner"
    assert state["inputs"]["codeowners"] == ["@2718labs/maintainers", "@zed"]


@pytest.mark.parametrize(
    "handle",
    ("owner", " @owner", "@owner@example.com", "@org/", "@org/team-", "@org/*"),
)
def test_invalid_codeowner_is_cli_usage_without_publish(tmp_path: Path, handle: str) -> None:
    target = tmp_path / "invalid codeowner target"

    result = _run(INIT, [*_arguments(target), "--codeowner", handle, "--json"])

    _assert_json_error(result, code=2, error="CLI_USAGE")
    assert "codeowner" in result.stderr
    assert not target.exists()


def test_codeowners_token_requires_explicit_codeowner_before_publication(tmp_path: Path) -> None:
    repository = _committed_cli_repository(tmp_path, name="codeowners source")
    source = repository / "blueprint" / "core" / "CODEOWNERS"
    source.write_text("* __2718LAB_CODEOWNERS__\n", encoding="utf-8")
    _git(repository, "add", "blueprint/core/CODEOWNERS")
    _git(repository, "commit", "-m", "add codeowners token")
    target = tmp_path / "missing codeowners target"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target, codeowner=None), "--owner", "Unrelated-Owner", "--json"],
        cwd=repository,
    )

    _assert_json_error(result, code=12, error="RENDER_INVALID")
    assert "CODEOWNERS token requires at least one explicit --codeowner" in result.stderr
    assert not target.exists()


@pytest.mark.parametrize(
    "arguments",
    (
        [],
        ["--profile", "ghost", "--name", "sample", "--target", "x", "--year", "2026"],
        ["--profile", "python", "--name", "sample", "--target", "x", "--year", "1969"],
        ["--profile", "python", "--name", "sample", "--target", "x", "--year", "10000"],
        ["--profile", "python", "--name", "sample", "--target", "x", "--year", "now"],
        [
            "--profile",
            "python",
            "--name",
            "sample",
            "--target",
            "x",
            "--year",
            "2026",
            "--pack",
            "ghost",
        ],
    ),
)
def test_usage_errors_exit_two(arguments: list[str]) -> None:
    result = _run(INIT, arguments)

    assert result.returncode == 2
    assert result.stdout == ""
    assert "usage:" in result.stderr.casefold()


@pytest.mark.parametrize(
    "arguments",
    (
        ["--json"],
        ["--json", "--profile", "ghost", "--name", "sample", "--target", "x", "--year", "2026"],
        [
            "--json",
            "--profile",
            "python",
            "--name",
            "sample",
            "--target",
            "x",
            "--year",
            "not-a-year",
        ],
    ),
)
def test_json_usage_errors_emit_one_canonical_object(arguments: list[str]) -> None:
    result = _run(INIT, arguments)

    _assert_json_error(result, code=2, error="CLI_USAGE")
    assert "usage:" in result.stderr.casefold()


def test_json_success_and_failure_use_one_physical_lf_byte(tmp_path: Path) -> None:
    target = tmp_path / "raw byte target with spaces"
    success = _run_raw(INIT, [*_arguments(target), "--dry-run", "--json"])
    failure = _run_raw(INIT, ["--json"])

    for result, expected_code in ((success, 0), (failure, 2)):
        assert result.returncode == expected_code
        payload = json.loads(result.stdout)
        expected = (
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
            + b"\n"
        )
        assert result.stdout == expected
        assert not result.stdout.endswith(b"\r\n")


def test_normalization_error_is_usage_error_and_does_not_create_target(tmp_path: Path) -> None:
    target = tmp_path / "target with spaces"

    result = _run(INIT, [*_arguments(target, name="___"), "--json"])

    _assert_json_error(result, code=2, error="CLI_USAGE")
    assert "invalid command-line arguments" in result.stderr
    assert str(target) not in result.stdout
    assert str(target) not in result.stderr
    assert not target.exists()


def _arguments_with_surrogate(target: Path, field: str) -> list[str]:
    arguments = _arguments(target)
    if field == "name":
        arguments[arguments.index("--name") + 1] = "\ud800"
    elif field == "target":
        arguments[arguments.index("--target") + 1] = "\ud800"
    else:
        option = "--description" if field == "description" else "--owner"
        arguments.extend((option, "\ud800"))
    return [*arguments, "--json"]


@pytest.mark.parametrize("field", ("name", "description", "owner", "target"))
def test_generator_public_entry_rejects_non_utf8_argv_as_usage(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], field: str
) -> None:
    target = tmp_path / "surrogate input target"

    with pytest.raises(SystemExit) as exit_error:
        generator_main(_arguments_with_surrogate(target, field))

    assert exit_error.value.code == 2
    stdout, stderr = capfd.readouterr()
    payload = json.loads(stdout)
    assert payload == {"code": 2, "error": "CLI_USAGE", "status": "error"}
    assert (
        stdout
        == json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    )
    assert "Traceback" not in stderr
    assert str(target) not in stdout
    assert str(target) not in stderr
    assert not target.exists()


def test_generator_utf8_argv_boundary_precedes_manifest_loading(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def unexpected_manifest_load(path: Path) -> TemplateManifest:
        raise AssertionError(f"manifest loader must not receive invalid argv: {path.name}")

    monkeypatch.setattr(cli_module, "load_manifest", unexpected_manifest_load)

    with pytest.raises(SystemExit) as exit_error:
        generator_main(["--name", "\ud800", "--json"])

    assert exit_error.value.code == 2
    stdout, stderr = capfd.readouterr()
    assert json.loads(stdout) == {"code": 2, "error": "CLI_USAGE", "status": "error"}
    assert "Traceback" not in stderr


@pytest.mark.parametrize("field", ("description", "target"))
def test_generator_subprocess_rejects_constructed_non_utf8_argv_without_traceback(
    tmp_path: Path, field: str
) -> None:
    target = tmp_path / "subprocess surrogate target"

    result = _run_generator_public_subprocess(_arguments_with_surrogate(target, field))

    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload == {"code": 2, "error": "CLI_USAGE", "status": "error"}
    expected = (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        + b"\n"
    )
    assert result.stdout == expected
    diagnostic = result.stderr.decode("utf-8")
    assert "Traceback" not in diagnostic
    assert str(target) not in diagnostic
    assert not target.exists()


@pytest.mark.parametrize(
    ("extra", "expected"),
    (
        ([], ["automation-max", "fun"]),
        (["--pack", "fun"], ["automation-max", "fun"]),
        (["--no-default-packs"], []),
        (["--no-default-packs", "--pack", "fun"], ["fun"]),
        (
            ["--no-default-packs", "--pack", "fun", "--pack", "automation-max"],
            ["automation-max", "fun"],
        ),
    ),
)
def test_pack_selection_is_canonicalized_in_manifest_order(
    tmp_path: Path, extra: list[str], expected: list[str]
) -> None:
    target = tmp_path / "target with spaces"

    result = _run(INIT, [*_arguments(target), *extra, "--dry-run", "--json"])

    assert result.returncode == 0, result.stderr
    payload = _json_result(result)
    assert payload["packs"] == expected
    assert payload["status"] == "planned"
    assert not target.exists()


@pytest.mark.parametrize(
    "explicit",
    (
        ["--pack", "fun", "--pack", "fun"],
        ["--pack", "fun", "--pack", "FUN"],
    ),
)
def test_explicit_pack_duplicates_are_usage_errors_before_union(
    tmp_path: Path, explicit: list[str]
) -> None:
    target = tmp_path / "duplicate pack target"

    result = _run(INIT, [*_arguments(target), *explicit, "--dry-run"])

    assert result.returncode == 2
    assert result.stdout == ""
    assert "duplicate explicit pack" in result.stderr
    assert not target.exists()


@pytest.mark.parametrize(
    ("profile", "license_name", "expected_code"),
    (("python", "AGPL-3.0-only", 0), ("python", "MIT", 0), ("astrbot", "MIT", 13)),
)
def test_license_selection_and_astrbot_derivative_policy(
    tmp_path: Path, profile: str, license_name: str, expected_code: int
) -> None:
    target = tmp_path / f"{profile} {license_name}"
    result = _run(
        INIT,
        [
            *_arguments(target, profile=profile),
            "--license",
            license_name,
            "--owner",
            "Example-Org",
            "--no-default-packs",
            "--json",
        ],
    )

    assert result.returncode == expected_code, result.stderr
    if expected_code != 0:
        _assert_json_error(result, code=13, error="STATE_INVALID")
        assert "STATE_INVALID" in result.stderr
        assert str(target) not in result.stdout
        assert str(target) not in result.stderr
        assert not target.exists()
        return

    payload = _json_result(result)
    state_bytes = target.joinpath(".2718lab", "template-state.json").read_bytes()
    state = json.loads(state_bytes)
    assert payload["license"] == license_name
    assert state["license"] == license_name
    assert any(item["path"] == "LICENSE" for item in state["files"])
    assert payload["tree_sha256"] == state["tree_sha256"]
    if license_name == "MIT":
        assert b"2026 example-org" in target.joinpath("LICENSE").read_bytes()
    else:
        assert (
            target.joinpath("LICENSE").read_bytes()
            == ROOT.joinpath("blueprint", "licenses", "AGPL-3.0-only.txt").read_bytes()
        )


def test_dry_run_and_write_have_identical_plan_fields_and_no_absolute_paths(
    tmp_path: Path,
) -> None:
    target = tmp_path / "generated target with spaces"
    arguments = [
        *_arguments(target, name=" Example_Project "),
        "--description",
        "面向研究者的 deterministic sample",
        "--owner",
        "2718Labs",
        "--json",
    ]

    dry_result = _run(INIT, [*arguments, "--dry-run"])
    assert dry_result.returncode == 0, dry_result.stderr
    dry = _json_result(dry_result)
    assert dry["status"] == "planned"
    assert not target.exists()

    write_result = _run(INIT, arguments)
    assert write_result.returncode == 0, write_result.stderr
    written = _json_result(write_result)
    assert written["status"] == "generated"
    assert {key: value for key, value in dry.items() if key != "status"} == {
        key: value for key, value in written.items() if key != "status"
    }
    assert set(written) == {
        "files",
        "license",
        "packs",
        "profile",
        "state_sha256",
        "status",
        "tree_sha256",
    }
    assert str(target) not in write_result.stdout
    assert all(not Path(path).is_absolute() for path in cast(list[str], written["files"]))
    state_path = target / ".2718lab" / "template-state.json"
    assert written["state_sha256"] == hashlib.sha256(state_path.read_bytes()).hexdigest()


def test_state_binds_exact_git_commit_and_normalized_inputs(tmp_path: Path) -> None:
    target = tmp_path / "generated"
    result = _run(INIT, [*_arguments(target, name="My Project"), "--no-default-packs"])
    assert result.returncode == 0, result.stderr
    expected_commit = subprocess.run(
        [
            "git",
            "-c",
            f"safe.directory={ROOT}",
            "-C",
            str(ROOT),
            "rev-parse",
            "--verify",
            "HEAD^{commit}",
        ],
        check=True,
        capture_output=True,
        text=True,
        shell=False,
    ).stdout.strip()
    state = json.loads(target.joinpath(".2718lab", "template-state.json").read_bytes())

    assert state["template_source_commit"] == expected_commit
    assert state["inputs"]["repository_name"] == "my-project"
    assert state["inputs"]["package_import"] == "my_project"
    assert state["inputs"]["display_name"] == "My Project"
    assert state["inputs"]["year"] == 2026


def test_duplicate_initialization_exits_thirteen_without_mutation(tmp_path: Path) -> None:
    target = tmp_path / "generated"
    arguments = [*_arguments(target), "--json"]
    first = _run(INIT, arguments)
    assert first.returncode == 0, first.stderr
    before = _tree_snapshot(target)

    duplicate = _run(INIT, arguments)

    _assert_json_error(duplicate, code=13, error="STATE_INVALID")
    assert "STATE_INVALID" in duplicate.stderr
    assert str(target) not in duplicate.stdout
    assert str(target) not in duplicate.stderr
    assert _tree_snapshot(target) == before


@pytest.mark.parametrize(
    "mutation",
    ("missing", "malformed", "noncanonical", "tree-digest"),
)
def test_invalid_or_missing_canonical_state_falls_back_to_path_unsafe_without_mutation(
    tmp_path: Path, mutation: str
) -> None:
    target = tmp_path / "generated"
    arguments = [*_arguments(target), "--json"]
    generated = _run(INIT, arguments)
    assert generated.returncode == 0, generated.stderr
    state_path = target / ".2718lab" / "template-state.json"
    if mutation == "missing":
        state_path.unlink()
    elif mutation == "malformed":
        state_path.write_bytes(b"{\n")
    elif mutation == "noncanonical":
        state_path.write_bytes(state_path.read_bytes() + b" ")
    else:
        state = json.loads(state_path.read_bytes())
        state["tree_sha256"] = "0" * 64
        state_path.write_bytes(
            (json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
        )
    before = _tree_snapshot(target)

    duplicate = _run(INIT, arguments)

    _assert_json_error(duplicate, code=11, error="PATH_UNSAFE")
    assert str(target) not in duplicate.stdout
    assert str(target) not in duplicate.stderr
    assert _tree_snapshot(target) == before


def test_linked_canonical_state_falls_back_to_path_unsafe_when_available(
    tmp_path: Path,
) -> None:
    target = tmp_path / "generated"
    arguments = [*_arguments(target), "--json"]
    generated = _run(INIT, arguments)
    assert generated.returncode == 0, generated.stderr
    state_path = target / ".2718lab" / "template-state.json"
    external = tmp_path / "external-state.json"
    external.write_bytes(state_path.read_bytes())
    state_path.unlink()
    try:
        os.symlink(external, state_path, target_is_directory=False)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error.__class__.__name__}")
    before = _tree_snapshot(target)

    duplicate = _run(INIT, arguments)

    _assert_json_error(duplicate, code=11, error="PATH_UNSAFE")
    assert _tree_snapshot(target) == before


def test_nonempty_target_and_missing_parent_exit_eleven_without_mutation(tmp_path: Path) -> None:
    nonempty = tmp_path / "nonempty"
    nonempty.mkdir()
    marker = nonempty / ".keep"
    marker.write_text("keep\n", encoding="utf-8")
    missing = tmp_path / "missing-parent" / "generated"

    first = _run(INIT, [*_arguments(nonempty), "--json"])
    second = _run(INIT, _arguments(missing))

    _assert_json_error(first, code=11, error="PATH_UNSAFE")
    assert second.returncode == 11
    assert str(nonempty) not in first.stdout
    assert str(nonempty) not in first.stderr
    assert marker.read_text(encoding="utf-8") == "keep\n"
    assert not missing.parent.exists()


def test_repository_overlap_exits_eleven_without_write(tmp_path: Path) -> None:
    repository = _copy_cli_repository(tmp_path)
    target = repository / "forbidden generated target"

    result = _run(repository / "tools" / "init.py", _arguments(target), cwd=repository)

    assert result.returncode == 11
    assert not target.exists()


def test_symlink_target_exits_eleven_when_capability_is_available(tmp_path: Path) -> None:
    actual = tmp_path / "actual"
    actual.mkdir()
    target = tmp_path / "target-link"
    try:
        os.symlink(actual, target, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error.__class__.__name__}")

    result = _run(INIT, _arguments(target))

    assert result.returncode == 11
    assert list(actual.iterdir()) == []


def test_token_shaped_input_exits_twelve_before_publish(tmp_path: Path) -> None:
    target = tmp_path / "generated"

    result = _run(
        INIT,
        [*_arguments(target), "--description", "__2718LAB_UNKNOWN__", "--json"],
    )

    _assert_json_error(result, code=12, error="RENDER_INVALID")
    assert "RENDER_INVALID" in result.stderr
    assert str(target) not in result.stdout
    assert str(target) not in result.stderr
    assert not target.exists()


def test_invalid_manifest_exits_ten_before_publish(tmp_path: Path) -> None:
    repository = _copy_cli_repository(tmp_path, manifest_bytes=b"profiles: {}\n")
    target = tmp_path / "generated"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
    )

    _assert_json_error(result, code=10, error="MANIFEST_INVALID")
    assert "MANIFEST_INVALID" in result.stderr
    assert str(target) not in result.stdout
    assert str(target) not in result.stderr
    assert not target.exists()


def test_missing_git_repository_exits_thirteen_before_publish(tmp_path: Path) -> None:
    repository = _copy_cli_repository(tmp_path)
    target = tmp_path / "generated"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
    )

    _assert_json_error(result, code=13, error="STATE_INVALID")
    assert "STATE_INVALID" in result.stderr
    assert str(target) not in result.stdout
    assert str(target) not in result.stderr
    assert not target.exists()


@pytest.mark.parametrize("mutation", ("dirty", "staged", "untracked", "ignored"))
def test_template_authority_must_match_head_before_planning(tmp_path: Path, mutation: str) -> None:
    repository = _committed_cli_repository(tmp_path, name=f"authority {mutation}")
    source = repository / "blueprint" / "core" / "README.md"
    if mutation == "dirty":
        source.write_bytes(source.read_bytes() + b"\ndirty authority\n")
    elif mutation == "staged":
        original = source.read_bytes()
        source.write_bytes(original + b"\nstaged authority\n")
        _git(repository, "add", "blueprint/core/README.md")
        source.write_bytes(original)
    elif mutation == "untracked":
        (repository / "blueprint" / "core" / "untracked-authority.txt").write_text(
            "untracked\n", encoding="utf-8"
        )
    else:
        (repository / "blueprint" / "core" / "hidden.authority-ignored").write_text(
            "ignored\n", encoding="utf-8"
        )
    target = tmp_path / f"generated {mutation}"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
    )

    _assert_json_error(result, code=13, error="STATE_INVALID")
    assert str(target) not in result.stdout
    assert str(target) not in result.stderr
    assert not target.exists()


@pytest.mark.parametrize("mutation", ("dirty", "staged"))
def test_runtime_source_that_changes_output_exits_thirteen_without_publish(
    tmp_path: Path, mutation: str
) -> None:
    repository = _committed_cli_repository(tmp_path, name=f"runtime {mutation}")
    source = repository / "tools" / "template_tools" / "render.py"
    _tamper_render_output(source)
    if mutation == "staged":
        _git(repository, "add", "tools/template_tools/render.py")
    target = tmp_path / f"generated from {mutation} runtime"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
    )

    _assert_json_error(result, code=13, error="STATE_INVALID")
    assert not target.exists()


@pytest.mark.parametrize("ignored", (False, True), ids=("untracked", "ignored"))
def test_repository_local_runtime_shadow_exits_thirteen_without_publish(
    tmp_path: Path, ignored: bool
) -> None:
    repository = _committed_cli_repository(tmp_path, name=f"runtime shadow {ignored}")
    shadow = repository / "tools" / "hashlib.py"
    if ignored:
        exclude = repository / ".git" / "info" / "exclude"
        exclude.write_text("tools/hashlib.py\n", encoding="utf-8")
    shadow.write_text("raise RuntimeError('repository shadow executed')\n", encoding="utf-8")
    target = tmp_path / f"generated from runtime shadow {ignored}"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
    )

    _assert_json_error(result, code=13, error="STATE_INVALID")
    assert "repository shadow executed" not in result.stderr
    assert not target.exists()


def test_stable_blueprint_modify_read_restore_exits_thirteen_without_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    repository = _committed_cli_repository(tmp_path, name="stable blueprint swap")
    source = repository / "blueprint" / "core" / "README.md"
    original = source.read_bytes()
    target = tmp_path / "generated from stable blueprint swap"
    original_build_plan = cli_module._build_plan  # pyright: ignore[reportPrivateUsage]

    def swapped_build_plan(*args: Any, **kwargs: Any) -> RenderPlan:
        source.write_bytes(original + b"\nstable swap payload\n")
        try:
            return original_build_plan(*args, **kwargs)
        finally:
            source.write_bytes(original)

    monkeypatch.setattr(cli_module, "_repository_root", lambda: repository)
    monkeypatch.setattr(cli_module, "_build_plan", swapped_build_plan)

    code = generator_main([*_arguments(target), "--json"])

    assert code == 13
    stdout, stderr = capfd.readouterr()
    assert json.loads(stdout) == {"code": 13, "error": "STATE_INVALID", "status": "error"}
    assert "Traceback" not in stderr
    assert not target.exists()


@pytest.mark.parametrize("dry_run", (False, True), ids=("write", "dry-run"))
def test_selected_layer_stable_remove_enumerate_restore_exits_thirteen_without_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    dry_run: bool,
) -> None:
    repository = _committed_cli_repository(tmp_path, name=f"stable enumeration {dry_run}")
    layer = repository / "blueprint" / "core"
    source = layer / "README.md"
    held = tmp_path / f"held README {dry_run}.md"
    target = tmp_path / f"generated after stable enumeration {dry_run}"
    original_iter_regular_files = render_module.iter_regular_files
    triggered = False

    def omitting_iter_regular_files(candidate: Path) -> list[Path]:
        nonlocal triggered
        if not triggered and Path(os.path.abspath(candidate)) == Path(os.path.abspath(layer)):
            triggered = True
            source.replace(held)
            try:
                return original_iter_regular_files(candidate)
            finally:
                held.replace(source)
        return original_iter_regular_files(candidate)

    monkeypatch.setattr(cli_module, "_repository_root", lambda: repository)
    monkeypatch.setattr(render_module, "iter_regular_files", omitting_iter_regular_files)
    arguments = [*_arguments(target), "--json"]
    if dry_run:
        arguments.append("--dry-run")

    code = generator_main(arguments)

    assert triggered
    assert code == 13
    stdout, stderr = capfd.readouterr()
    assert json.loads(stdout) == {"code": 13, "error": "STATE_INVALID", "status": "error"}
    assert "Traceback" not in stderr
    assert source.is_file()
    assert not held.exists()
    assert not target.exists()


def test_selected_layer_transient_untracked_add_read_remove_exits_thirteen_without_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    repository = _committed_cli_repository(tmp_path, name="transient selected layer add")
    transient = repository / "blueprint" / "core" / "transient-untracked.txt"
    target = tmp_path / "generated from transient selected layer add"
    original_build_plan = cli_module._build_plan  # pyright: ignore[reportPrivateUsage]

    def transient_build_plan(*args: Any, **kwargs: Any) -> RenderPlan:
        transient.write_text("transient\n", encoding="utf-8")
        try:
            return original_build_plan(*args, **kwargs)
        finally:
            transient.unlink(missing_ok=True)

    monkeypatch.setattr(cli_module, "_repository_root", lambda: repository)
    monkeypatch.setattr(cli_module, "_build_plan", transient_build_plan)

    code = generator_main([*_arguments(target), "--json"])

    assert code == 13
    stdout, stderr = capfd.readouterr()
    assert json.loads(stdout) == {"code": 13, "error": "STATE_INVALID", "status": "error"}
    assert "Traceback" not in stderr
    assert not transient.exists()
    assert not target.exists()


def test_selected_layer_stable_sentinel_replace_restore_exits_thirteen_without_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    repository = _committed_cli_repository(tmp_path, name="stable sentinel replacement")
    sentinel = repository / "blueprint" / "packs" / "automation-max" / ".2718lab-pack"
    original = sentinel.read_bytes()
    target = tmp_path / "generated from stable sentinel replacement"
    original_build_plan = cli_module._build_plan  # pyright: ignore[reportPrivateUsage]

    def replaced_build_plan(*args: Any, **kwargs: Any) -> RenderPlan:
        sentinel.write_bytes(original + b"transient replacement\n")
        try:
            return original_build_plan(*args, **kwargs)
        finally:
            sentinel.write_bytes(original)

    monkeypatch.setattr(cli_module, "_repository_root", lambda: repository)
    monkeypatch.setattr(cli_module, "_build_plan", replaced_build_plan)

    code = generator_main([*_arguments(target), "--json"])

    assert code == 13
    stdout, stderr = capfd.readouterr()
    assert json.loads(stdout) == {"code": 13, "error": "STATE_INVALID", "status": "error"}
    assert "Traceback" not in stderr
    assert sentinel.read_bytes() == original
    assert not target.exists()


@pytest.mark.parametrize(
    ("relative_source", "extra_arguments"),
    (
        ("template.yaml", ()),
        ("governance/actions.lock.json", ()),
        ("blueprint/licenses/MIT.txt", ("--license", "MIT")),
    ),
    ids=("manifest", "action-lock", "license"),
)
def test_stable_non_layer_consumption_swap_exits_thirteen_without_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    relative_source: str,
    extra_arguments: tuple[str, ...],
) -> None:
    repository = _committed_cli_repository(tmp_path, name=f"stable {relative_source}")
    source = repository.joinpath(*relative_source.split("/"))
    original = source.read_bytes()
    target = tmp_path / f"generated from stable {source.name} swap"
    original_build_plan = cli_module._build_plan  # pyright: ignore[reportPrivateUsage]

    def swapped_build_plan(*args: Any, **kwargs: Any) -> RenderPlan:
        source.write_bytes(original + b" ")
        try:
            return original_build_plan(*args, **kwargs)
        finally:
            source.write_bytes(original)

    monkeypatch.setattr(cli_module, "_repository_root", lambda: repository)
    monkeypatch.setattr(cli_module, "_build_plan", swapped_build_plan)

    code = generator_main([*_arguments(target), *extra_arguments, "--json"])

    assert code == 13
    stdout, stderr = capfd.readouterr()
    assert json.loads(stdout) == {"code": 13, "error": "STATE_INVALID", "status": "error"}
    assert "Traceback" not in stderr
    assert not target.exists()


@pytest.mark.parametrize(
    ("git_mode", "expected_mode"),
    (("100644", 0o644), ("100755", 0o755)),
)
def test_committed_blueprint_git_mode_controls_planned_state_on_windows(
    tmp_path: Path, git_mode: str, expected_mode: int
) -> None:
    repository = _committed_cli_repository(tmp_path, name=f"blueprint mode {git_mode}")
    if git_mode == "100755":
        _git(repository, "update-index", "--chmod=+x", "blueprint/core/README.md")
        _git(repository, "commit", "-m", "make blueprint executable")
    target = tmp_path / f"generated from blueprint mode {git_mode}"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
    )

    assert result.returncode == 0, result.stderr
    state = json.loads(target.joinpath(".2718lab", "template-state.json").read_bytes())
    readme = next(item for item in state["files"] if item["path"] == "README.md")
    assert readme["mode"] == expected_mode


def test_template_authority_rejects_source_link_before_planning_when_available(
    tmp_path: Path,
) -> None:
    repository = _committed_cli_repository(tmp_path, name="authority link")
    external = tmp_path / "external-authority.txt"
    external.write_text("external\n", encoding="utf-8")
    source_link = repository / "blueprint" / "core" / "linked-authority.txt"
    try:
        os.symlink(external, source_link, target_is_directory=False)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error.__class__.__name__}")
    target = tmp_path / "generated from linked authority"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
    )

    _assert_json_error(result, code=13, error="STATE_INVALID")
    assert not target.exists()


@pytest.mark.parametrize("injected_kind", ("symlink", "reparse", "special"))
def test_template_authority_rejects_injected_nested_unsafe_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    injected_kind: str,
) -> None:
    repository = _committed_cli_repository(tmp_path, name=f"metadata {injected_kind}")
    nested_source = repository / "blueprint" / "core" / "README.md"
    original_scandir = os.scandir

    class _InjectedEntry:
        def __init__(self, entry: os.DirEntry[str]) -> None:
            self._entry = entry

        @property
        def name(self) -> str:
            return self._entry.name

        def stat(self, *, follow_symlinks: bool = True) -> Any:
            metadata = self._entry.stat(follow_symlinks=follow_symlinks)
            if Path(os.path.abspath(self._entry.path)) != Path(os.path.abspath(nested_source)):
                return metadata
            if injected_kind == "symlink":
                mode = stat.S_IFLNK | 0o777
                attributes = 0
            elif injected_kind == "reparse":
                mode = metadata.st_mode
                attributes = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
            else:
                mode = stat.S_IFIFO | 0o600
                attributes = 0
            return SimpleNamespace(st_mode=mode, st_file_attributes=attributes)

    class _InjectedScandir:
        def __init__(self, inner: Any) -> None:
            self._inner = inner
            self._entries: Iterator[os.DirEntry[str]] | None = None

        def __enter__(self) -> _InjectedScandir:
            self._entries = iter(self._inner.__enter__())
            return self

        def __exit__(self, *arguments: object) -> object:
            return self._inner.__exit__(*arguments)

        def __iter__(self) -> Iterator[_InjectedEntry]:
            if self._entries is None:
                raise RuntimeError("scandir context was not entered")
            return (_InjectedEntry(entry) for entry in self._entries)

    def injected_scandir(path: str | bytes | os.PathLike[str] | os.PathLike[bytes]) -> Any:
        return _InjectedScandir(original_scandir(path))

    monkeypatch.setattr(paths_module.os, "scandir", injected_scandir)
    monkeypatch.setattr(cli_module, "_repository_root", lambda: repository)
    target = tmp_path / f"generated from {injected_kind} metadata"

    code = generator_main([*_arguments(target), "--json"])

    assert code == 13
    assert not target.exists()


def test_template_repository_must_have_its_own_git_metadata(tmp_path: Path) -> None:
    outer = tmp_path / "outer repository"
    outer.mkdir()
    repository = _copy_cli_repository(outer, name="nested template authority")
    _git(outer, "init")
    _git(outer, "config", "user.email", "fixture@example.invalid")
    _git(outer, "config", "user.name", "Fixture")
    _git(outer, "add", ".")
    _git(outer, "commit", "-m", "outer fixture")
    target = tmp_path / "generated outside outer repository"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
    )

    _assert_json_error(result, code=13, error="STATE_INVALID")
    assert not target.exists()


def test_generator_clears_hostile_caller_git_environment(tmp_path: Path) -> None:
    repository = _committed_cli_repository(tmp_path, name="source authority")
    alternate = _committed_cli_repository(tmp_path, name="alternate authority")
    expected_commit = _head(repository)
    assert _head(alternate) != expected_commit
    alternate_git = alternate / ".git"
    injected = {
        "GIT_DIR": str(alternate_git),
        "GIT_WORK_TREE": str(alternate),
        "GIT_OBJECT_DIRECTORY": str(alternate_git / "objects"),
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(alternate_git / "objects"),
        "GIT_COMMON_DIR": str(alternate_git),
        "GIT_INDEX_FILE": str(alternate_git / "index"),
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.bare",
        "GIT_CONFIG_VALUE_0": "true",
        "GIT_CONFIG_GLOBAL": str(tmp_path / "hostile-global-config"),
        "GIT_CONFIG_SYSTEM": str(tmp_path / "hostile-system-config"),
    }
    target = tmp_path / "generated with hostile git environment"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
        environment_overrides=injected,
    )

    assert result.returncode == 0, result.stderr
    state = json.loads(target.joinpath(".2718lab", "template-state.json").read_bytes())
    assert state["template_source_commit"] == expected_commit


def test_authority_raw_byte_checks_do_not_invoke_git_filters_or_autocrlf(
    tmp_path: Path,
) -> None:
    repository = _committed_cli_repository(tmp_path, name="raw authority")
    _git(repository, "config", "core.autocrlf", "true")
    _git(repository, "config", "filter.authority.clean", "missing-authority-filter")
    _git(repository, "config", "filter.authority.smudge", "missing-authority-filter")
    _git(repository, "config", "filter.authority.required", "true")
    attributes = repository / ".git" / "info" / "attributes"
    attributes.write_text("blueprint/** filter=authority\n", encoding="utf-8")
    target = tmp_path / "generated without filters"

    result = _run(
        repository / "tools" / "init.py",
        [*_arguments(target), "--json"],
        cwd=repository,
    )

    assert result.returncode == 0, result.stderr
    assert target.joinpath(".2718lab", "template-state.json").is_file()


@pytest.mark.parametrize("drift", ("source", "head"))
@pytest.mark.parametrize("dry_run", (False, True), ids=("write", "dry-run"))
def test_generator_rechecks_source_authority_after_complete_planning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    drift: str,
    dry_run: bool,
) -> None:
    repository = _committed_cli_repository(tmp_path, name=f"planning {drift}")
    target = tmp_path / f"generated after {drift} drift"
    original_plan_render = cli_module.plan_render

    def drifting_plan_render(
        manifest: TemplateManifest, request: GenerationRequest, repo_root: Path
    ) -> RenderPlan:
        plan = original_plan_render(manifest, request, repo_root)
        if drift == "source":
            source = repository / "blueprint" / "core" / "README.md"
            source.write_bytes(source.read_bytes() + b"\nplanning drift\n")
        else:
            _git(repository, "commit", "--allow-empty", "-m", "planning drift")
        return plan

    monkeypatch.setattr(cli_module, "_repository_root", lambda: repository)
    monkeypatch.setattr(cli_module, "plan_render", drifting_plan_render)

    arguments = [*_arguments(target), "--json"]
    if dry_run:
        arguments.append("--dry-run")
    code = generator_main(arguments)

    assert code == 13
    stdout, stderr = capfd.readouterr()
    assert json.loads(stdout) == {"code": 13, "error": "STATE_INVALID", "status": "error"}
    assert "Traceback" not in stderr
    assert str(target) not in stdout
    assert str(target) not in stderr
    assert not target.exists()
