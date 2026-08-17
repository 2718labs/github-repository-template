"""Public subprocess contracts for the portable generator wrappers."""

from __future__ import annotations

import base64
import os
import shutil
import stat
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


def _powershell_session_runner(native_error_preference: bool | None = None) -> Run:
    executable = shutil.which("pwsh")
    if executable is None:
        pytest.skip("pwsh is unavailable in the current environment")

    def run(arguments: list[str], cwd: Path) -> subprocess.CompletedProcess[bytes]:
        environment = _environment()
        environment["PATH"] = str(PYTHON.parent) + os.pathsep + environment.get("PATH", "")
        return _run_powershell_session(
            executable,
            arguments,
            cwd,
            environment,
            native_error_preference=native_error_preference,
        )

    return run


def _powershell_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _powershell_boolean(value: bool) -> str:
    return "$true" if value else "$false"


def _powershell_wrapper_command(
    arguments: list[str], native_error_preference: bool | None
) -> str:
    argument_literals = ",".join(_powershell_literal(argument) for argument in arguments)
    argument_expression = "@(" + argument_literals + ")"
    preference_setup = ""
    preference_check = ""
    if native_error_preference is not None:
        preference = _powershell_boolean(native_error_preference)
        preference_setup = f"$PSNativeCommandUseErrorActionPreference = {preference}; "
        preference_check = (
            f"if ($PSNativeCommandUseErrorActionPreference -ne {preference}) {{ "
            "[Console]::Error.WriteLine('caller native preference changed'); exit 251 }; "
        )
    return (
        preference_setup
        + f"$wrapper = {_powershell_literal(str(POWERSHELL_WRAPPER))}; "
        + f"$arguments = {argument_expression}; "
        + "& $wrapper @arguments; "
        + "$wrapperExitCode = $LASTEXITCODE; "
        + preference_check
        + "exit $wrapperExitCode"
    )


def _run_powershell_session(
    executable: str,
    arguments: list[str],
    cwd: Path,
    environment: dict[str, str],
    *,
    native_error_preference: bool | None = None,
) -> subprocess.CompletedProcess[bytes]:
    command = _powershell_wrapper_command(arguments, native_error_preference)
    encoded_command = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    return subprocess.run(
        [executable, "-NoProfile", "-EncodedCommand", encoded_command],
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=False,
        shell=False,
    )


def _run_powershell_file_bootstrap(
    executable: str,
    arguments: list[str],
    cwd: Path,
    environment: dict[str, str],
    bootstrap_path: Path,
    *,
    native_error_preference: bool,
) -> subprocess.CompletedProcess[bytes]:
    bootstrap_path.write_text(
        _powershell_wrapper_command(arguments, native_error_preference),
        encoding="utf-8",
        newline="\n",
    )
    return subprocess.run(
        [executable, "-NoProfile", "-File", str(bootstrap_path)],
        cwd=cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=False,
        shell=False,
    )


def _is_executable_file(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _is_windows_wsl_bash(path: Path) -> bool:
    system_root = os.environ.get("SYSTEMROOT")
    if system_root is None:
        return False
    wsl_stub = Path(system_root) / "System32" / "bash.exe"
    return os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(wsl_stub))


def _windows_git_bash_candidates() -> tuple[Path, ...]:
    program_files = (
        os.environ.get("PROGRAMFILES"),
        os.environ.get("PROGRAMW6432"),
        os.environ.get("PROGRAMFILES(X86)"),
        os.environ.get("LOCALAPPDATA"),
    )
    return (
        *(Path(directory) / "Git" / "bin" / "bash.exe" for directory in program_files if directory),
        *(
            Path(directory) / "Programs" / "Git" / "bin" / "bash.exe"
            for directory in program_files
            if directory
        ),
    )


def _bash_executable() -> str | None:
    resolved_path = shutil.which("bash")
    if resolved_path is not None:
        candidate = Path(resolved_path)
        if _is_executable_file(candidate) and not _is_windows_wsl_bash(candidate):
            return str(candidate)
    for candidate in _windows_git_bash_candidates():
        if _is_executable_file(candidate):
            return str(candidate)
    return None


def _bash_runner(tmp_path: Path) -> Run:
    executable = _bash_executable()
    if executable is None:
        pytest.skip("Git Bash is unavailable; Windows WSL bash stubs do not satisfy this contract")
    shim = tmp_path / "python3"
    shim_contents = f"#!/usr/bin/env bash\nexec '{PYTHON.as_posix()}' \"$@\"\n"
    shim.write_text(shim_contents, encoding="utf-8", newline="\n")
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)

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
        "--codeowner",
        "@2718labs/maintainers",
        *extra,
    ]


def _external_dry_run_target(tmp_path: Path) -> Path:
    target = ROOT.parent.parent / f"p1-t7-wrapper-{tmp_path.name}"
    assert not target.exists()
    return target


def _assert_repository_external(target: Path) -> None:
    common_git = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "--git-common-dir"],
        cwd=ROOT,
        env=_environment(),
        check=False,
        capture_output=True,
        text=True,
        shell=False,
    )
    assert common_git.returncode == 0, common_git.stderr
    common_git_path = Path(common_git.stdout.strip())
    if not common_git_path.is_absolute():
        common_git_path = ROOT / common_git_path

    worktrees = subprocess.run(
        ["git", "-C", str(ROOT), "worktree", "list", "--porcelain"],
        cwd=ROOT,
        env=_environment(),
        check=False,
        capture_output=True,
        text=True,
        shell=False,
    )
    assert worktrees.returncode == 0, worktrees.stderr

    target_path = target.resolve()
    unsafe_roots = (
        ROOT.resolve(),
        common_git_path.resolve(),
        *(Path(line.removeprefix("worktree ")).resolve()
          for line in worktrees.stdout.splitlines()
          if line.startswith("worktree ")),
    )
    for unsafe_root in unsafe_roots:
        assert target_path != unsafe_root
        assert unsafe_root not in target_path.parents


def _powershell_case_arguments(case: str, tmp_path: Path) -> list[str]:
    if case == "success":
        return _arguments(_external_dry_run_target(tmp_path), "--dry-run", "--json")
    if case == "usage":
        return ["--json"]
    return _arguments(ROOT, "--json")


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
    target = _external_dry_run_target(tmp_path)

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
    sentinel = target / "existing.bin"
    sentinel_bytes = b"existing\x00sentinel\n"
    sentinel.write_bytes(sentinel_bytes)
    before = {
        path.relative_to(target): path.read_bytes() for path in target.rglob("*") if path.is_file()
    }
    _assert_repository_external(target)

    assert target.is_dir()
    assert sentinel.read_bytes() == sentinel_bytes

    result = _assert_equivalent(wrapper, _arguments(target, "--json"), caller_cwd)

    assert result.returncode == 11
    assert sentinel.read_bytes() == sentinel_bytes
    assert {
        path.relative_to(target): path.read_bytes() for path in target.rglob("*") if path.is_file()
    } == before


def test_wrapper_preserves_repeated_pack_arguments(wrapper: Run, tmp_path: Path) -> None:
    caller_cwd = tmp_path / "caller cwd with spaces"
    caller_cwd.mkdir()
    target = _external_dry_run_target(tmp_path)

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
    target = _external_dry_run_target(tmp_path)

    result = _assert_equivalent(
        wrapper, _arguments(target, "--dry-run", "--json", name="项目 名称"), caller_cwd
    )

    assert result.returncode == 2


@pytest.mark.parametrize(
    ("native_error_preference", "case", "expected_code"),
    (
        (False, "success", 0),
        (False, "usage", 2),
        (False, "path", 11),
        (True, "success", 0),
        (True, "usage", 2),
        (True, "path", 11),
    ),
)
def test_powershell_call_operator_preserves_direct_cli_result_for_native_preference(
    native_error_preference: bool, case: str, expected_code: int, tmp_path: Path
) -> None:
    caller_cwd = tmp_path / "caller cwd with spaces"
    caller_cwd.mkdir()
    command_arguments = _powershell_case_arguments(case, tmp_path)

    result = _assert_equivalent(
        _powershell_session_runner(native_error_preference), command_arguments, caller_cwd
    )

    assert result.returncode == expected_code


@pytest.mark.parametrize(
    ("native_error_preference", "case", "expected_code"),
    (
        (False, "success", 0),
        (False, "usage", 2),
        (False, "path", 11),
        (True, "success", 0),
        (True, "usage", 2),
        (True, "path", 11),
    ),
)
def test_powershell_file_bootstrap_preserves_direct_cli_result_for_native_preference(
    native_error_preference: bool, case: str, expected_code: int, tmp_path: Path
) -> None:
    executable = shutil.which("pwsh")
    if executable is None:
        pytest.skip("pwsh is unavailable in the current environment")
    caller_cwd = tmp_path / "caller cwd with spaces"
    caller_cwd.mkdir()
    environment = _environment()
    environment["PATH"] = str(PYTHON.parent) + os.pathsep + environment.get("PATH", "")
    command_arguments = _powershell_case_arguments(case, tmp_path)
    direct = _direct(command_arguments, caller_cwd)
    wrapped = _run_powershell_file_bootstrap(
        executable,
        command_arguments,
        caller_cwd,
        environment,
        tmp_path / "native-preference-bootstrap.ps1",
        native_error_preference=native_error_preference,
    )

    assert wrapped.returncode == direct.returncode == expected_code
    assert wrapped.stdout == direct.stdout
    assert wrapped.stderr == direct.stderr


def test_powershell_missing_python_returns_portable_failure(tmp_path: Path) -> None:
    executable = shutil.which("pwsh")
    if executable is None:
        pytest.skip("pwsh is unavailable in the current environment")
    caller_cwd = tmp_path / "caller cwd"
    caller_cwd.mkdir()
    environment = _environment()
    environment["PATH"] = str(caller_cwd)

    result = subprocess.run(
        [executable, "-NoProfile", "-File", str(POWERSHELL_WRAPPER)],
        cwd=caller_cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=False,
        shell=False,
    )

    diagnostic = result.stderr.decode("utf-8", errors="replace")
    assert result.returncode == 127
    assert result.stdout == b""
    assert "python" in diagnostic.casefold()
    assert len(diagnostic) <= 256
    assert str(ROOT) not in diagnostic


@pytest.mark.parametrize("native_error_preference", (False, True))
def test_powershell_call_operator_missing_python_returns_portable_failure(
    native_error_preference: bool, tmp_path: Path
) -> None:
    executable = shutil.which("pwsh")
    if executable is None:
        pytest.skip("pwsh is unavailable in the current environment")
    caller_cwd = tmp_path / "caller cwd"
    caller_cwd.mkdir()
    environment = _environment()
    environment["PATH"] = str(caller_cwd)

    result = _run_powershell_session(
        executable,
        [],
        caller_cwd,
        environment,
        native_error_preference=native_error_preference,
    )

    diagnostic = result.stderr.decode("utf-8", errors="replace")
    assert result.returncode == 127
    assert result.stdout == b""
    assert "python" in diagnostic.casefold()
    assert len(diagnostic) <= 256
    assert str(ROOT) not in diagnostic


@pytest.mark.parametrize("native_error_preference", (False, True))
def test_powershell_file_bootstrap_missing_python_returns_portable_failure(
    native_error_preference: bool, tmp_path: Path
) -> None:
    executable = shutil.which("pwsh")
    if executable is None:
        pytest.skip("pwsh is unavailable in the current environment")
    caller_cwd = tmp_path / "caller cwd"
    caller_cwd.mkdir()
    environment = _environment()
    environment["PATH"] = str(caller_cwd)

    result = _run_powershell_file_bootstrap(
        executable,
        [],
        caller_cwd,
        environment,
        tmp_path / "missing-python-bootstrap.ps1",
        native_error_preference=native_error_preference,
    )

    diagnostic = result.stderr.decode("utf-8", errors="replace")
    assert result.returncode == 127
    assert result.stdout == b""
    assert "python" in diagnostic.casefold()
    assert len(diagnostic) <= 256
    assert str(ROOT) not in diagnostic


def test_bash_missing_python3_returns_127(tmp_path: Path) -> None:
    executable = _bash_executable()
    if executable is None:
        pytest.skip("an executable Bash capability is unavailable in the current environment")
    caller_cwd = tmp_path / "caller cwd"
    caller_cwd.mkdir()
    no_python_path = tmp_path / "no python path"
    no_python_path.mkdir()
    environment = _environment()
    environment["PATH"] = str(no_python_path)

    result = subprocess.run(
        [executable, str(BASH_WRAPPER)],
        cwd=caller_cwd,
        env=environment,
        check=False,
        capture_output=True,
        text=False,
        shell=False,
    )

    assert result.returncode == 127
    assert result.stdout == b""
    assert b"python3" in result.stderr.lower()


def test_bash_resolver_accepts_executable_bash_from_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    executable = tmp_path / "bash"
    executable.write_text("#!/usr/bin/env bash\n", encoding="utf-8", newline="\n")
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)

    def fake_which(name: str, mode: int = os.F_OK | os.X_OK, path: str | None = None) -> str | None:
        del mode, path
        return str(executable) if name == "bash" else None

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr("test_wrappers._windows_git_bash_candidates", lambda: ())

    assert _bash_executable() == str(executable)


def test_bash_runner_creates_an_executable_python3_shim(tmp_path: Path) -> None:
    _bash_runner(tmp_path)

    if os.name == "nt":
        pytest.skip("Windows does not expose POSIX execute bits through pathlib.stat")
    assert (tmp_path / "python3").stat().st_mode & stat.S_IXUSR
