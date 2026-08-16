"""End-to-end contract for a generated Python profile."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "tools" / "init.py"
UV = os.environ.get("UV_EXECUTABLE") or shutil.which("uv")


def _run(command: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, check=False, capture_output=True, text=True)


def test_python_profile_generates_a_locked_checked_and_buildable_project(tmp_path: Path) -> None:
    target = tmp_path / "python-profile"
    generated = _run(
        [
            sys.executable,
            str(INIT),
            "--profile",
            "python",
            "--name",
            "Python Profile Fixture",
            "--description",
            "A generated Python profile fixture.",
            "--codeowner",
            "@2718labs/maintainers",
            "--year",
            "2026",
            "--no-default-packs",
            "--target",
            str(target),
            "--json",
        ],
        cwd=ROOT,
    )

    assert generated.returncode == 0, generated.stderr
    assert (target / "pyproject.toml").is_file()
    assert (target / "uv.lock").is_file()
    assert (target / "src" / "python_profile_fixture" / "__init__.py").is_file()
    assert (target / "tests" / "test_smoke.py").is_file()

    public_contract = _run(
        [
            sys.executable,
            "-c",
            (
                "import json, sys; "
                "sys.path.insert(0, sys.argv[1]); "
                "import python_profile_fixture as package; "
                "print(json.dumps({'docstring': package.__doc__, "
                "'version': package.__version__, 'hello': package.hello()}))"
            ),
            str(target / "src"),
        ],
        cwd=target,
    )
    assert public_contract.returncode == 0, public_contract.stderr
    assert json.loads(public_contract.stdout) == {
        "docstring": "Python Profile Fixture public package.",
        "version": "0.1.0",
        "hello": "Hello from Python Profile Fixture!",
    }

    profile_ci = json.loads((target / ".github" / "profile-ci.json").read_text(encoding="utf-8"))
    assert profile_ci == {
        "artifact_patterns": ["dist/*.tar.gz", "dist/*.whl"],
        "commands": [
            ["uv", "sync", "--locked", "--all-groups"],
            ["uv", "run", "ruff", "check", "."],
            ["uv", "run", "pyright"],
            ["uv", "run", "pytest", "-q"],
            ["uv", "build"],
        ],
        "schema_version": 1,
    }

    assert UV is not None, "a runnable uv executable is required for generated-profile acceptance"
    for command in profile_ci["commands"]:
        result = _run([UV, *command[1:]], cwd=target)
        assert result.returncode == 0, f"{' '.join(command)}\n{result.stdout}\n{result.stderr}"
