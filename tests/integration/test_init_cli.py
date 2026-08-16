"""Subprocess contract tests for the canonical repository generator."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest
from template_tools.cli import generator_main

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "tools" / "init.py"
PYTHON = sys.executable


def _environment() -> dict[str, str]:
    environment = dict(os.environ)
    environment.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    return environment


def _run(
    entry_point: Path,
    arguments: list[str],
    *,
    cwd: Path = ROOT,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, str(entry_point), *arguments],
        cwd=cwd,
        env=_environment(),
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


def _arguments(
    target: Path,
    *,
    profile: str = "python",
    name: str = "Sample Project",
    year: str = "2026",
) -> list[str]:
    return [
        "--profile",
        profile,
        "--name",
        name,
        "--target",
        str(target),
        "--year",
        year,
    ]


def _json_result(result: subprocess.CompletedProcess[str]) -> dict[str, object]:
    payload = json.loads(result.stdout)
    assert isinstance(payload, dict)
    value = cast(dict[str, object], payload)
    assert result.stdout == (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    )
    return value


def _assert_json_error(
    result: subprocess.CompletedProcess[str], *, code: int, error: str
) -> None:
    assert result.returncode == code
    assert _json_result(result) == {"code": code, "error": error, "status": "error"}
    assert "Traceback" not in result.stderr


def _tree_snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _copy_cli_repository(tmp_path: Path, *, manifest_bytes: bytes | None = None) -> Path:
    repository = tmp_path / "copied repository"
    shutil.copytree(
        ROOT / "tools",
        repository / "tools",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )
    shutil.copytree(ROOT / "blueprint", repository / "blueprint")
    shutil.copytree(ROOT / "governance", repository / "governance")
    (repository / "template.yaml").write_bytes(
        ROOT.joinpath("template.yaml").read_bytes()
        if manifest_bytes is None
        else manifest_bytes
    )
    return repository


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
        expected = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8") + b"\n"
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


@pytest.mark.parametrize(
    ("extra", "expected"),
    (
        ([], ["automation-max", "fun"]),
        (
            ["--pack", "fun", "--pack", "automation-max", "--pack", "fun"],
            ["automation-max", "fun"],
        ),
        (["--no-default-packs"], []),
        (["--no-default-packs", "--pack", "fun", "--pack", "fun"], ["fun"]),
        (
            ["--no-default-packs", "--pack", "fun", "--pack", "automation-max"],
            ["automation-max", "fun"],
        ),
    ),
)
def test_pack_selection_is_deduplicated_in_manifest_order(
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
        assert target.joinpath("LICENSE").read_bytes() == ROOT.joinpath(
            "blueprint", "licenses", "AGPL-3.0-only.txt"
        ).read_bytes()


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
