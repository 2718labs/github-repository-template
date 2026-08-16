import ast
import subprocess
import sys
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


def test_python_entry_points_are_import_only_and_exit_safely() -> None:
    for relative_path in ("tools/init.py", "tools/verify.py"):
        path = ROOT / relative_path
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assert len(tree.body) == 2
        assert isinstance(tree.body[0], ast.ImportFrom)
        guard = tree.body[1]
        assert isinstance(guard, ast.If)
        assert len(guard.body) == 1
        statement = guard.body[0]
        assert isinstance(statement, ast.Raise)
        assert isinstance(statement.exc, ast.Call)
        assert isinstance(statement.exc.func, ast.Name)
        assert statement.exc.func.id == "SystemExit"
        assert len(statement.exc.args) == 1
        assert isinstance(statement.exc.args[0], ast.Call)
        assert isinstance(statement.exc.args[0].func, ast.Name)
        assert statement.exc.args[0].func.id == "main"
        assert not any(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            for node in ast.walk(tree)
        )
        assert any(isinstance(node, (ast.Import, ast.ImportFrom)) for node in tree.body)
        assert any(
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__"
            and any(
                isinstance(comparator, ast.Constant) and comparator.value == "__main__"
                for comparator in node.test.comparators
            )
            and any(isinstance(child, ast.Call) for child in ast.walk(node))
            for node in tree.body
        )
        result = subprocess.run(
            [sys.executable, str(path)],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
