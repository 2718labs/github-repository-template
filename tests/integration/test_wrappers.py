"""Public subprocess contracts for the portable generator wrappers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "tools" / "init.py"
POWERSHELL_WRAPPER = ROOT / "scripts" / "init.ps1"
BASH_WRAPPER = ROOT / "scripts" / "init.sh"
PYTHON = Path(sys.executable)
Run = Callable[[list[str], Path], subprocess.CompletedProcess[bytes]]


def _environment() -> dict[str, str]:
    environment = dict(os.environ)
    environment.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    return environment


def _direct(arguments: list[str], cwd: Path) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [str(PYTHON), str(INIT), *arguments],
        cwd=cwd,
        env=_environment(),
        check=False,
        capture_output=True,
        text=False,
        shell=False,
    )


def _powershell_runner() -> Run:
    executable = shutil.which("pwsh")
    if executable is None:
        pytest.skip("pwsh is unavailable in the current environment")

    def run(arguments: list[str], cwd: Path) -> subprocess.CompletedProcess[bytes]:
        environment = _environment()
        environment["PATH"] = str(PYTHON.parent) + os.pathsep + environment.get("PATH", "")
        return subprocess.run(
            [executable, "-NoProfile", "-File", str(POWERSHELL_WRAPPER), *arguments],
            cwd=cwd,
            env=environment,
            check=False,
            capture_output=True,
            text=False,
            shell=False,
        )

    return run


def _git_bash() -> str | None:
    program_files = (
        os.environ.get("PROGRAMFILES"),
        os.environ.get("PROGRAMW6432"),
        os.environ.get("PROGRAMFILES(X86)"),
        os.environ.get("LOCALAPPDATA"),
    )
    candidates = (
        *(Path(directory) / "Git" / "bin" / "bash.exe" for directory in program_files if directory),
        *(
            Path(directory) / "Programs" / "Git" / "bin" / "bash.exe"
            for directory in program_files
            if directory
        ),
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _bash_runner(tmp_path: Path) -> Run:
    executable = _git_bash()
    if executable is None:
        pytest.skip("Git Bash is unavailable; Windows WSL bash stubs do not satisfy this contract")
    shim = tmp_path / "python3"
    shim_contents = f"#!/usr/bin/env bash\nexec '{PYTHON.as_posix()}' \"$@\"\n"
    shim.write_text(shim_contents, encoding="utf-8", newline="\n")

    def run(arguments: list[str], cwd: Path) -> subprocess.CompletedProcess[bytes]:
        environment = _environment()
        environment["PATH"] = str(tmp_path) + os.pathsep + environment.get("PATH", "")
        return subprocess.run(
            [executable, str(BASH_WRAPPER), *arguments],
            cwd=cwd,
            env=environment,
            check=False,
            capture_output=True,
            text=False,
            shell=False,
        )

    return run


@pytest.fixture(params=("powershell", "bash"))
def wrapper(request: pytest.FixtureRequest, tmp_path: Path) -> Run:
    if request.param == "powershell":
        return _powershell_runner()
    return _bash_runner(tmp_path)


def _arguments(target: Path, *extra: str, name: str = "project name") -> list[str]:
    return [
        "--profile",
        "python",
        "--name",
        name,
        "--description",
        "描述 with spaces",
        "--target",
        str(target),
        "--year",
        "2026",
        *extra,
    ]


def _assert_equivalent(
    wrapper: Run, arguments: list[str], caller_cwd: Path
) -> subprocess.CompletedProcess[bytes]:
    direct = _direct(arguments, caller_cwd)
    wrapped = wrapper(arguments, caller_cwd)
    assert wrapped.returncode == direct.returncode
    assert wrapped.stdout == direct.stdout
    assert wrapped.stderr == direct.stderr
    return wrapped


def test_wrapper_preserves_dry_run_json_and_raw_lf_from_foreign_cwd(
    wrapper: Run, tmp_path: Path
) -> None:
    caller_cwd = tmp_path / "caller cwd with spaces"
    caller_cwd.mkdir()
    target = tmp_path / "目标 target with spaces"

    result = _assert_equivalent(
        wrapper, _arguments(target, "--dry-run", "--json"), caller_cwd
    )

    assert result.returncode == 0
    assert result.stdout.endswith(b"\n")
    assert not result.stdout.endswith(b"\r\n")
    assert not target.exists()


def test_wrapper_preserves_json_usage_exit_two(wrapper: Run, tmp_path: Path) -> None:
    caller_cwd = tmp_path / "caller cwd with spaces"
    caller_cwd.mkdir()

    result = _assert_equivalent(wrapper, ["--json"], caller_cwd)

    assert result.returncode == 2
    assert result.stdout == b'{"code":2,"error":"CLI_USAGE","status":"error"}\n'


def test_wrapper_preserves_nonempty_target_exit_eleven(wrapper: Run, tmp_path: Path) -> None:
    caller_cwd = tmp_path / "caller cwd with spaces"
    caller_cwd.mkdir()
    target = tmp_path / "nonempty target"
    target.mkdir()
    target.joinpath("existing.txt").write_text("existing", encoding="utf-8")

    result = _assert_equivalent(wrapper, _arguments(target, "--json"), caller_cwd)

    assert result.returncode == 11


def test_wrapper_preserves_repeated_pack_arguments(wrapper: Run, tmp_path: Path) -> None:
    caller_cwd = tmp_path / "caller cwd with spaces"
    caller_cwd.mkdir()
    target = tmp_path / "target with spaces"

    result = _assert_equivalent(
        wrapper,
        _arguments(
            target,
            "--no-default-packs",
            "--pack",
            "fun",
            "--pack",
            "automation-max",
            "--dry-run",
            "--json",
        ),
        caller_cwd,
    )

    assert result.returncode == 0
    assert not target.exists()


def test_wrapper_preserves_unicode_name_usage_error(wrapper: Run, tmp_path: Path) -> None:
    caller_cwd = tmp_path / "caller cwd with spaces"
    caller_cwd.mkdir()
    target = tmp_path / "目标 target with spaces"

    result = _assert_equivalent(
        wrapper, _arguments(target, "--dry-run", "--json", name="项目 名称"), caller_cwd
    )

    assert result.returncode == 2
