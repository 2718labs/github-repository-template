"""Subprocess contract tests for generated-repository verification."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest
from template_tools.verification import verification_main

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "tools" / "init.py"
VERIFY = ROOT / "tools" / "verify.py"
PYTHON = sys.executable


def _environment() -> dict[str, str]:
    environment = dict(os.environ)
    environment.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    return environment


def _run(entry_point: Path, arguments: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, str(entry_point), *arguments],
        cwd=ROOT,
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


def _run_verification_public_subprocess(
    arguments: list[str],
) -> subprocess.CompletedProcess[bytes]:
    encoded = base64.b64encode(json.dumps(arguments, ensure_ascii=True).encode("ascii")).decode(
        "ascii"
    )
    source = (
        "import base64,json; "
        "from template_tools.verification import verification_main; "
        f"arguments=json.loads(base64.b64decode('{encoded}')); "
        "raise SystemExit(verification_main(arguments))"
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


def _generate(tmp_path: Path, *, name: str = "Verified Project") -> Path:
    target = tmp_path / "generated target with spaces"
    result = _run(
        INIT,
        [
            "--profile",
            "python",
            "--name",
            name,
            "--target",
            str(target),
            "--year",
            "2026",
            "--codeowner",
            "@2718labs/maintainers",
            "--no-default-packs",
            "--json",
        ],
    )
    assert result.returncode == 0, result.stderr
    return target


def _verify(target: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return _run(VERIFY, ["generated", str(target), *extra])


def _canonical(payload: dict[str, object]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode(
        "utf-8"
    )


def _tree_sha256(files: list[dict[str, object]]) -> str:
    return hashlib.sha256(
        json.dumps(files, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _record_file(target: Path, relative: str, payload: bytes, *, mode: int = 0o644) -> None:
    path = target.joinpath(*relative.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    if os.name != "nt":
        path.chmod(mode)
    state_path = target / ".2718lab" / "template-state.json"
    state = json.loads(state_path.read_bytes())
    files = cast(list[dict[str, object]], state["files"])
    files.append({"mode": mode, "path": relative, "sha256": hashlib.sha256(payload).hexdigest()})
    files.sort(key=lambda item: cast(str, item["path"]))
    state["tree_sha256"] = _tree_sha256(files)
    state_path.write_bytes(_canonical(cast(dict[str, object], state)))


def _replace_recorded_file(target: Path, relative: str, payload: bytes) -> None:
    path = target.joinpath(*relative.split("/"))
    path.write_bytes(payload)
    state_path = target / ".2718lab" / "template-state.json"
    state = json.loads(state_path.read_bytes())
    files = cast(list[dict[str, object]], state["files"])
    item = next(item for item in files if item["path"] == relative)
    item["sha256"] = hashlib.sha256(payload).hexdigest()
    state["tree_sha256"] = _tree_sha256(files)
    state_path.write_bytes(_canonical(cast(dict[str, object], state)))


def _assert_failure(result: subprocess.CompletedProcess[str], rule: str) -> None:
    assert result.returncode == 20
    assert result.stdout == ""
    assert f"[{rule}]" in result.stderr
    assert result.stderr.count(rule) == 1


def test_verification_entry_point_is_importable() -> None:
    assert callable(verification_main)


def test_verify_usage_requires_generated_subcommand_and_path() -> None:
    for arguments in ([], ["generated"]):
        result = _run(VERIFY, arguments)
        assert result.returncode == 2
        assert result.stdout == ""
        assert "usage:" in result.stderr.casefold()


@pytest.mark.parametrize(
    ("arguments", "forbidden_values"),
    (
        (["--json"], ()),
        (["--json", "generated"], ()),
        (["generated", "--json"], ()),
        (["--json", "unknown-command-value"], ("unknown-command-value",)),
        (
            [
                "generated",
                "sensitive-target-value",
                "--json",
                "--unknown-option",
                "sensitive-user-value",
            ],
            ("sensitive-target-value", "sensitive-user-value"),
        ),
        (
            ["--json", "generated", "sensitive-target-value", "--state"],
            ("sensitive-target-value",),
        ),
    ),
)
def test_verify_json_usage_errors_are_canonical_and_value_free(
    arguments: list[str], forbidden_values: tuple[str, ...]
) -> None:
    result = _run_raw(VERIFY, arguments)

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
    assert not result.stdout.endswith(b"\r\n")
    diagnostic = result.stderr.decode("utf-8")
    assert "usage:" in diagnostic.casefold()
    assert "Traceback" not in diagnostic
    assert all(value not in diagnostic for value in forbidden_values)


@pytest.mark.parametrize(
    "arguments",
    (
        ["--json", "generated", "\ud800"],
        ["generated", "sensitive-target-value", "--state", "\ud800", "--json"],
    ),
)
def test_verification_public_entry_rejects_non_utf8_argv_as_usage(
    capfd: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    with pytest.raises(SystemExit) as exit_error:
        verification_main(arguments)

    assert exit_error.value.code == 2
    stdout, stderr = capfd.readouterr()
    payload = json.loads(stdout)
    assert payload == {"code": 2, "error": "CLI_USAGE", "status": "error"}
    assert (
        stdout
        == json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    )
    assert "Traceback" not in stderr
    assert "sensitive-target-value" not in stderr


@pytest.mark.parametrize(
    "arguments",
    (
        ["--json", "generated", "\ud800"],
        ["generated", "sensitive-target-value", "--state", "\ud800", "--json"],
    ),
)
def test_verification_subprocess_rejects_constructed_non_utf8_argv_without_traceback(
    arguments: list[str],
) -> None:
    result = _run_verification_public_subprocess(arguments)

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
    assert "sensitive-target-value" not in diagnostic


def test_default_and_explicit_canonical_state_verification_succeed(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    state_path = target / ".2718lab" / "template-state.json"

    default = _verify(target, "--json")
    explicit = _verify(target, "--state", str(state_path), "--json")

    assert default.returncode == explicit.returncode == 0
    assert default.stderr == explicit.stderr == ""
    payload = json.loads(default.stdout)
    assert payload == json.loads(explicit.stdout)
    assert set(payload) == {"profile", "status", "tree_sha256"}
    assert payload["status"] == "verified"
    assert payload["profile"] == "python"
    assert default.stdout == (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    )
    assert str(target) not in default.stdout


def test_explicit_state_must_be_the_same_canonical_lexical_file(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    alternate = tmp_path / "alternate-state.json"
    alternate.write_bytes(target.joinpath(".2718lab", "template-state.json").read_bytes())

    _assert_failure(_verify(target, "--state", str(alternate)), "GENERATED_PATH_SAFETY")


def test_explicit_state_rejects_lexical_aliases_before_path_conversion(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    canonical = str(target / ".2718lab" / "template-state.json")
    parent = str(target / ".2718lab")
    alternate_separator = "/" if os.sep == "\\" else "\\"
    aliases = (
        canonical + os.sep,
        parent + os.sep + "." + os.sep + "template-state.json",
        parent + os.sep + ".." + os.sep + ".2718lab" + os.sep + "template-state.json",
        canonical.replace(os.sep, os.sep * 2, 1),
        canonical.replace(os.sep, alternate_separator, 1),
        canonical.swapcase(),
        canonical + " ",
    )

    for alias in aliases:
        result = _verify(target, "--state", alias, "--json")
        assert result.returncode == 20
        payload = json.loads(result.stdout)
        assert payload == {"rule": "GENERATED_PATH_SAFETY", "status": "failed"}
        assert canonical not in result.stdout
        assert canonical not in result.stderr
        assert alias not in result.stdout
        assert alias not in result.stderr
        assert "Traceback" not in result.stderr


def test_missing_or_noncanonical_state_fails_with_generated_state_rule(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    state_path = target / ".2718lab" / "template-state.json"
    state_path.unlink()

    _assert_failure(_verify(target), "GENERATED_STATE")


@pytest.mark.parametrize("mutation", ("missing", "extra", "empty-directory"))
def test_file_set_drift_has_stable_rule(tmp_path: Path, mutation: str) -> None:
    target = _generate(tmp_path)
    if mutation == "missing":
        (target / "README.md").unlink()
    elif mutation == "extra":
        (target / "extra.txt").write_text("extra\n", encoding="utf-8")
    else:
        (target / "unrecorded-empty").mkdir()

    _assert_failure(_verify(target), "GENERATED_FILE_SET")


def test_json_failure_is_one_canonical_object_with_diagnostics_on_stderr(
    tmp_path: Path,
) -> None:
    target = _generate(tmp_path)
    (target / "extra.txt").write_text("extra\n", encoding="utf-8")

    result = _verify(target, "--json")

    assert result.returncode == 20
    payload = json.loads(result.stdout)
    assert payload == {"rule": "GENERATED_FILE_SET", "status": "failed"}
    assert result.stdout == (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    )
    assert "[GENERATED_FILE_SET]" in result.stderr
    assert result.stderr.count("GENERATED_FILE_SET") == 1
    assert str(target) not in result.stdout
    assert str(target) not in result.stderr
    assert "Traceback" not in result.stderr


def test_json_success_and_failure_use_one_physical_lf_byte(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    success = _run_raw(VERIFY, ["generated", str(target), "--json"])
    (target / "extra.txt").write_text("extra\n", encoding="utf-8")
    failure = _run_raw(VERIFY, ["generated", str(target), "--json"])

    for result, expected_code in ((success, 0), (failure, 20)):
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


def test_recorded_file_digest_drift_has_stable_rule(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    (target / "README.md").write_text("tampered\n", encoding="utf-8")

    _assert_failure(_verify(target), "GENERATED_FILE_DIGEST")


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode verification is unavailable on Windows")
def test_recorded_file_mode_drift_has_stable_rule(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    (target / "README.md").chmod(0o755)

    _assert_failure(_verify(target), "GENERATED_FILE_MODE")


def test_state_tree_digest_drift_has_stable_rule(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    state_path = target / ".2718lab" / "template-state.json"
    state = json.loads(state_path.read_bytes())
    state["tree_sha256"] = "0" * 64
    state_path.write_bytes(_canonical(cast(dict[str, object], state)))

    _assert_failure(_verify(target), "GENERATED_TREE_DIGEST")


def test_frozen_ignored_set_accepts_unrecorded_cache_and_build_artifacts(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    ignored_files = (
        ".git/objects/00/object",
        ".venv/runtime.bin",
        ".pytest_cache/v/cache/nodeids",
        ".ruff_cache/cache",
        "pkg/__pycache__/module.pyc",
        "pkg/module.pyo",
        ".coverage",
        "htmlcov/index.html",
        "node_modules/pkg/index.js",
        "dist/artifact.whl",
        "build/output.bin",
        "coverage/lcov.info",
        "playwright-report/index.html",
        "test-results/result.json",
    )
    for relative in ignored_files:
        path = target.joinpath(*relative.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"ignored\n")

    result = _verify(target)

    assert result.returncode == 0, result.stderr


def test_recorded_file_wins_over_ignore_rules(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    _record_file(target, "dist/recorded.txt", b"recorded\n")
    assert _verify(target).returncode == 0

    target.joinpath("dist", "recorded.txt").write_bytes(b"tampered\n")

    _assert_failure(_verify(target), "GENERATED_FILE_DIGEST")


def test_token_residue_scans_utf8_extensionless_recorded_files(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    _record_file(target, "NOTICE", b"__2718LAB_UNKNOWN__\n")

    _assert_failure(_verify(target), "GENERATED_TOKEN_RESIDUE")


def test_token_residue_scans_the_nonignored_canonical_state_file(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    state_path = target / ".2718lab" / "template-state.json"
    state = json.loads(state_path.read_bytes())
    state["inputs"]["description"] = "__2718LAB_UNKNOWN__"
    state_path.write_bytes(_canonical(cast(dict[str, object], state)))

    _assert_failure(_verify(target), "GENERATED_TOKEN_RESIDUE")


def test_token_residue_is_reported_before_digest_for_existing_recorded_text(
    tmp_path: Path,
) -> None:
    target = _generate(tmp_path)
    (target / "README.md").write_text("__2718LAB_UNKNOWN__\n", encoding="utf-8")

    _assert_failure(_verify(target), "GENERATED_TOKEN_RESIDUE")


def test_invalid_utf8_extensionless_recorded_file_is_treated_as_binary(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    _record_file(target, "blob", b"\xff__2718LAB_UNKNOWN__\x00")

    result = _verify(target)

    assert result.returncode == 0, result.stderr


def test_recorded_ignored_file_is_still_scanned_for_tokens(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    _record_file(target, "dist/recorded.txt", b"clean\n")
    _replace_recorded_file(target, "dist/recorded.txt", b"__2718LAB_UNKNOWN__\n")

    _assert_failure(_verify(target), "GENERATED_TOKEN_RESIDUE")


def test_ignored_link_is_rejected_when_capability_is_available(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    external = tmp_path / "external.txt"
    external.write_text("outside\n", encoding="utf-8")
    link = target / ".git" / "linked"
    link.parent.mkdir()
    try:
        os.symlink(external, link, target_is_directory=False)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error.__class__.__name__}")

    _assert_failure(_verify(target), "GENERATED_PATH_SAFETY")


def test_state_file_link_is_rejected_when_capability_is_available(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    state_path = target / ".2718lab" / "template-state.json"
    external = tmp_path / "external-state.json"
    external.write_bytes(state_path.read_bytes())
    state_path.unlink()
    try:
        os.symlink(external, state_path, target_is_directory=False)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error.__class__.__name__}")

    _assert_failure(_verify(target), "GENERATED_PATH_SAFETY")


def test_target_directory_link_is_rejected_when_capability_is_available(tmp_path: Path) -> None:
    target = _generate(tmp_path)
    alias = tmp_path / "target-alias"
    try:
        os.symlink(target, alias, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error.__class__.__name__}")

    _assert_failure(_verify(alias), "GENERATED_PATH_SAFETY")
