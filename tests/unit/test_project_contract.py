import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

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


def test_posix_wrapper_is_tracked_executable() -> None:
    result = subprocess.run(
        ["git", "ls-files", "--stage", "--", "scripts/init.sh"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.startswith("100755 ")


@pytest.mark.parametrize(
    ("tool", "arguments"),
    (("pwsh", ("-NoProfile", "-File", "scripts/init.ps1")), ("sh", ("scripts/init.sh",))),
)
def test_shell_wrappers_exit_safely(tool: str, arguments: tuple[str, ...]) -> None:
    executable = shutil.which(tool)
    if executable is None:
        pytest.skip(f"{tool} is unavailable in the current environment")
    result = subprocess.run(
        [executable, *arguments], cwd=ROOT, check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_python_entry_points_are_import_only_and_exit_safely() -> None:
    for relative_path in ("tools/init.py", "tools/verify.py"):
        path = ROOT / relative_path
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assert len(tree.body) == 2
        import_statement = tree.body[0]
        assert isinstance(import_statement, ast.ImportFrom)
        assert import_statement.level == 0
        assert import_statement.module == "template_tools"
        assert len(import_statement.names) == 1
        assert import_statement.names[0].name == "main"
        assert import_statement.names[0].asname is None
        guard = tree.body[1]
        assert isinstance(guard, ast.If)
        assert isinstance(guard.test, ast.Compare)
        assert isinstance(guard.test.left, ast.Name)
        assert guard.test.left.id == "__name__"
        assert len(guard.test.ops) == 1
        assert isinstance(guard.test.ops[0], ast.Eq)
        assert len(guard.test.comparators) == 1
        assert isinstance(guard.test.comparators[0], ast.Constant)
        assert guard.test.comparators[0].value == "__main__"
        assert guard.orelse == []
        assert len(guard.body) == 1
        statement = guard.body[0]
        assert isinstance(statement, ast.Raise)
        assert isinstance(statement.exc, ast.Call)
        assert isinstance(statement.exc.func, ast.Name)
        assert statement.exc.func.id == "SystemExit"
        assert statement.exc.keywords == []
        assert len(statement.exc.args) == 1
        assert isinstance(statement.exc.args[0], ast.Call)
        assert isinstance(statement.exc.args[0].func, ast.Name)
        assert statement.exc.args[0].func.id == "main"
        assert statement.exc.args[0].args == []
        assert statement.exc.args[0].keywords == []
        assert not any(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            for node in ast.walk(tree)
        )
        result = subprocess.run(
            [sys.executable, str(path)],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
