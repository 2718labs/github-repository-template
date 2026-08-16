"""Cross-PR contracts for the integrated Phase 2 profile wave."""

from __future__ import annotations

import hashlib
import json
import re
import stat
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import cast

import pytest

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "tools" / "init.py"
VERIFY = ROOT / "tools" / "verify.py"
CODEOWNER = "@2718labs/maintainers"
ASTRBOT_OVERRIDES = {
    "astrbot": [
        ".github/ISSUE_TEMPLATE/bug.yml",
        ".github/profile-ci.json",
        "pyproject.toml",
    ]
}
LICENSE_REMOVALS = {"python": ["LICENSE"], "node": ["LICENSE"]}
PROFILE_LAYERS = {
    "python": ("python",),
    "astrbot": ("python", "astrbot"),
    "node": ("node",),
}
MANIFEST_CHECK_COMMANDS = {
    "python": ["uv", "run", "pytest", "-q"],
    "astrbot": ["uv", "run", "pytest", "-q"],
    "node": ["pnpm", "test", "--", "--run"],
}
PROFILE_CI_CHECK_COMMANDS = {
    "python": ["uv", "run", "pytest", "-q"],
    "astrbot": ["python", "-m", "pytest", "-q"],
    "node": ["pnpm", "test", "--", "--run"],
}
CORE_FILES = frozenset(
    (ROOT / "tests" / "fixtures" / "expected" / "core-content-files.txt")
    .read_text(encoding="utf-8")
    .splitlines()
)
TOKEN_PATTERN = re.compile(rb"__2718LAB_[A-Z0-9_]+__")
SOURCE_SENTINELS = frozenset({".2718lab-pack", ".2718lab-profile"})
CACHE_PARTS = frozenset({".pytest_cache", ".ruff_cache", "__pycache__"})
ARCHIVE_SUFFIXES = frozenset({".7z", ".gz", ".rar", ".tar", ".whl", ".zip"})
PRIVATE_MARKERS = (b"c:\\users\\", b"/users/", b"/home/", b"appdata")


def _arguments(
    profile: str,
    target: Path,
    *,
    license_name: str,
    codeowner: str | None = CODEOWNER,
) -> list[str]:
    arguments = [
        "--profile",
        profile,
        "--name",
        f"p2-{profile}-sample",
        "--description",
        f"Integrated {profile} profile fixture.",
        "--owner",
        "2718labs",
        "--target",
        str(target),
        "--year",
        "2026",
        "--license",
        license_name,
        "--no-default-packs",
        "--json",
    ]
    if codeowner is not None:
        arguments.extend(("--codeowner", codeowner))
    return arguments


def _run(entry_point: Path, arguments: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, str(entry_point), *arguments],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=False,
        shell=False,
    )


def _generate(
    profile: str,
    target: Path,
    *,
    license_name: str = "AGPL-3.0-only",
    codeowner: str | None = CODEOWNER,
    dry_run: bool = False,
) -> subprocess.CompletedProcess[bytes]:
    arguments = _arguments(
        profile,
        target,
        license_name=license_name,
        codeowner=codeowner,
    )
    if dry_run:
        arguments.append("--dry-run")
    return _run(INIT, arguments)


def _json_result(result: subprocess.CompletedProcess[bytes]) -> dict[str, object]:
    raw = json.loads(result.stdout)
    assert isinstance(raw, dict)
    payload = cast(dict[str, object], raw)
    assert result.stdout == (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        + b"\n"
    )
    assert b"\r" not in result.stdout
    return payload


def _state(target: Path) -> dict[str, object]:
    raw = json.loads((target / ".2718lab" / "template-state.json").read_bytes())
    assert isinstance(raw, dict)
    return cast(dict[str, object], raw)


def _snapshot(target: Path) -> dict[str, tuple[int, str]]:
    return {
        path.relative_to(target).as_posix(): (
            stat.S_IMODE(path.stat().st_mode),
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in sorted(target.rglob("*"))
        if path.is_file()
    }


def _profile_files(profile: str, package_import: str) -> frozenset[str]:
    paths: set[str] = set()
    for layer in PROFILE_LAYERS[profile]:
        root = ROOT / "blueprint" / "profiles" / layer
        for path in root.rglob("*"):
            if not path.is_file() or path.name in SOURCE_SENTINELS:
                continue
            relative = path.relative_to(root).as_posix()
            paths.add(relative.replace("__2718LAB_PACKAGE_IMPORT__", package_import))
    return frozenset(paths)


def _expected_license(license_name: str) -> bytes:
    payload = (ROOT / "blueprint" / "licenses" / f"{license_name}.txt").read_bytes()
    if license_name == "MIT":
        payload = payload.replace(b"<year>", b"2026").replace(b"<copyright holders>", b"2718labs")
    return payload


def _assert_state_bound_license(target: Path, license_name: str) -> None:
    state = _state(target)
    raw_files = state["files"]
    assert isinstance(raw_files, list)
    files = cast(list[dict[str, object]], raw_files)
    license_entries = [item for item in files if item["path"] == "LICENSE"]
    assert len(license_entries) == 1
    payload = (target / "LICENSE").read_bytes()
    assert payload == _expected_license(license_name)
    assert license_entries[0] == {
        "mode": 0o644,
        "path": "LICENSE",
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    assert state["license"] == license_name


def _assert_exact_integrated_file_set(target: Path, profile: str) -> None:
    state = _state(target)
    raw_inputs = state["inputs"]
    assert isinstance(raw_inputs, dict)
    inputs = cast(dict[str, object], raw_inputs)
    package_import = inputs["package_import"]
    assert isinstance(package_import, str)
    expected = (
        CORE_FILES | _profile_files(profile, package_import) | {".2718lab/template-state.json"}
    )
    actual = {path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()}
    assert actual == expected

    raw_files = state["files"]
    assert isinstance(raw_files, list)
    files = cast(list[dict[str, object]], raw_files)
    assert [item["path"] for item in files] == sorted(expected - {".2718lab/template-state.json"})
    assert inputs["codeowners"] == [CODEOWNER]
    assert inputs["year"] == 2026


def _assert_clean_portable_bytes(target: Path) -> None:
    for path in target.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(target)
        assert not (set(relative.parts) & CACHE_PARTS)
        assert path.name not in SOURCE_SENTINELS
        assert path.suffix.casefold() not in ARCHIVE_SUFFIXES
        payload = path.read_bytes()
        assert TOKEN_PATTERN.search(payload) is None
        assert b"\r" not in payload
        lowered = payload.lower()
        assert not any(marker in lowered for marker in PRIVATE_MARKERS)


def _assert_profile_specific_winners(target: Path, profile: str) -> None:
    core = ROOT / "blueprint" / "core"
    profile_root = ROOT / "blueprint" / "profiles" / profile
    expected_bug = (
        profile_root / ".github" / "ISSUE_TEMPLATE" / "bug.yml"
        if profile == "astrbot"
        else core / ".github" / "ISSUE_TEMPLATE" / "bug.yml"
    )
    assert (target / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_bytes() == (
        expected_bug.read_bytes()
    )
    profile_ci_path = target / ".github" / "profile-ci.json"
    assert (
        profile_ci_path.read_bytes() == (profile_root / ".github" / "profile-ci.json").read_bytes()
    )
    profile_ci_raw = json.loads(profile_ci_path.read_bytes())
    assert isinstance(profile_ci_raw, dict)
    profile_ci = cast(dict[str, object], profile_ci_raw)
    commands = cast(list[object], profile_ci["commands"])
    assert PROFILE_CI_CHECK_COMMANDS[profile] in commands

    state = _state(target)
    inputs = cast(dict[str, object], state["inputs"])
    package_import = cast(str, inputs["package_import"])
    display_name = cast(str, inputs["display_name"])
    if profile == "python":
        source = (
            (
                ROOT
                / "blueprint"
                / "profiles"
                / "python"
                / "src"
                / "__2718LAB_PACKAGE_IMPORT__"
                / "__init__.py"
            )
            .read_bytes()
            .replace(b"__2718LAB_DISPLAY_NAME__", display_name.encode())
        )
        assert (target / "src" / package_import / "__init__.py").read_bytes() == source
    elif profile == "astrbot":
        project = tomllib.loads((target / "pyproject.toml").read_text(encoding="utf-8"))
        assert project["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == [package_import]
        assert (target / "src" / package_import / "__init__.py").is_file()
        assert (target / package_import / "__init__.py").is_file()
    else:
        package_raw = json.loads((target / "package.json").read_bytes())
        assert isinstance(package_raw, dict)
        package = cast(dict[str, object], package_raw)
        assert package["engines"] == {"node": ">=22.12.0 <23.0.0 || >=24.0.0 <25.0.0"}
        scripts = cast(dict[str, object], package["scripts"])
        assert scripts["test"] == "vitest --configLoader runner --run"
        assert (target / "pnpm-lock.yaml").read_bytes() == (
            profile_root / "pnpm-lock.yaml"
        ).read_bytes()
        test_source = (target / "tests" / "index.test.ts").read_text(encoding="utf-8")
        assert 'from "vitest"' in test_source
        assert "hello(" in test_source


def _assert_verified(target: Path) -> None:
    verified = _run(VERIFY, ["generated", str(target), "--json"])
    assert verified.returncode == 0, verified.stderr.decode(errors="replace")
    assert _json_result(verified)["status"] == "verified"


def test_manifest_declares_only_the_reviewed_cross_profile_policies() -> None:
    raw = json.loads((ROOT / "template.yaml").read_bytes())
    assert isinstance(raw, dict)
    manifest = cast(dict[str, object], raw)

    assert manifest["allowed_overrides"] == ASTRBOT_OVERRIDES
    assert manifest["removals"] == LICENSE_REMOVALS
    profiles = cast(dict[str, dict[str, object]], manifest["profiles"])
    for profile, command in MANIFEST_CHECK_COMMANDS.items():
        assert profiles[profile]["check_command"] == command


@pytest.mark.parametrize("profile", ("python", "astrbot", "node"))
def test_integrated_profile_is_deterministic_complete_and_verifiable(
    tmp_path: Path, profile: str
) -> None:
    first = tmp_path / f"{profile}-first"
    second = tmp_path / f"{profile}-second"

    dry_result = _generate(profile, first, dry_run=True)
    assert dry_result.returncode == 0, dry_result.stderr.decode(errors="replace")
    dry = _json_result(dry_result)
    assert dry["status"] == "planned"
    assert not first.exists()

    first_result = _generate(profile, first)
    second_result = _generate(profile, second)
    for result in (first_result, second_result):
        assert result.returncode == 0, result.stderr.decode(errors="replace")
    first_payload = _json_result(first_result)
    second_payload = _json_result(second_result)
    assert first_payload["status"] == second_payload["status"] == "generated"
    assert {key: value for key, value in dry.items() if key != "status"} == {
        key: value for key, value in first_payload.items() if key != "status"
    }
    assert first_payload == second_payload
    assert _snapshot(first) == _snapshot(second)

    for target in (first, second):
        _assert_state_bound_license(target, "AGPL-3.0-only")
        _assert_exact_integrated_file_set(target, profile)
        _assert_clean_portable_bytes(target)
        _assert_profile_specific_winners(target, profile)
        _assert_verified(target)


@pytest.mark.parametrize("profile", ("python", "node"))
def test_non_derivative_profiles_retain_mit_selection(tmp_path: Path, profile: str) -> None:
    target = tmp_path / profile

    result = _generate(profile, target, license_name="MIT")

    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert _json_result(result)["license"] == "MIT"
    _assert_state_bound_license(target, "MIT")
    _assert_verified(target)


@pytest.mark.parametrize("license_name", ("MIT", "Apache-2.0"))
def test_astrbot_rejects_non_agpl_before_publication(tmp_path: Path, license_name: str) -> None:
    target = tmp_path / license_name

    result = _generate("astrbot", target, license_name=license_name)

    assert result.returncode == 13
    assert _json_result(result) == {"code": 13, "error": "STATE_INVALID", "status": "error"}
    assert not target.exists()


def test_missing_codeowner_still_fails_before_publication(tmp_path: Path) -> None:
    target = tmp_path / "missing-codeowner"

    result = _generate("python", target, codeowner=None)

    assert result.returncode == 12
    assert _json_result(result) == {
        "code": 12,
        "error": "RENDER_INVALID",
        "status": "error",
    }
    assert not target.exists()
