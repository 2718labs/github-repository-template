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
