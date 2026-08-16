"""Contract tests for fail-closed template generation paths."""

import os
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import cast

import pytest
from template_tools.errors import PathSafetyError
from template_tools.paths import (
    ensure_safe_target,
    ensure_within,
    iter_regular_files,
    normalize_output_path,
)


def assert_path_unsafe(action: Callable[[], object]) -> None:
    """Assert the stable public error category without path disclosure."""
    with pytest.raises(PathSafetyError, match=r"^PATH_UNSAFE:"):
        action()


def create_symlink(link: Path, target: Path, *, is_directory: bool) -> None:
    """Create a real symlink or skip only when this platform denies it."""
    try:
        os.symlink(target, link, target_is_directory=is_directory)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error.__class__.__name__}")


def _junction_command(link: Path, target: Path) -> tuple[str, ...]:
    return ("cmd", "/d", "/c", "mklink", "/J", str(link), str(target))


def create_junction(link: Path, target: Path) -> None:
    """Create a real Windows junction or skip only when the host cannot do so."""
    if os.name != "nt":
        pytest.skip("junctions are only available on Windows")
    try:
        result = subprocess.run(
            _junction_command(link, target), check=False, capture_output=True, text=True
        )
    except OSError as error:
        pytest.skip(f"junction creation unavailable: {error.__class__.__name__}")
    if result.returncode != 0:
        pytest.skip("junction creation unavailable")


def test_safe_target_accepts_absent_target_with_existing_parent(tmp_path: Path) -> None:
    repo_root = tmp_path / "template"
    repo_root.mkdir()
    target = tmp_path / "destinations" / "generated"
    target.parent.mkdir()

    assert ensure_safe_target(repo_root, target) == target.resolve()
    assert not target.exists()


def test_safe_target_accepts_existing_empty_real_directory(tmp_path: Path) -> None:
    repo_root = tmp_path / "template"
    repo_root.mkdir()
    target = tmp_path / "generated"
    target.mkdir()

    assert ensure_safe_target(repo_root, target) == target.resolve()


def test_safe_target_rejects_missing_parent(tmp_path: Path) -> None:
    repo_root = tmp_path / "template"
    repo_root.mkdir()
    target = tmp_path / "missing-parent" / "generated"

    assert_path_unsafe(lambda: ensure_safe_target(repo_root, target))
    assert not target.parent.exists()


def test_safe_target_rejects_nonempty_directory_including_hidden_file(tmp_path: Path) -> None:
    repo_root = tmp_path / "template"
    repo_root.mkdir()
    target = tmp_path / "generated"
    target.mkdir()
    (target / ".keep").write_text("present", encoding="utf-8")

    assert_path_unsafe(lambda: ensure_safe_target(repo_root, target))


@pytest.mark.parametrize("relative", (".", "blueprint", "blueprint/nested"))
def test_safe_target_rejects_repository_root_and_source_contents(
    tmp_path: Path, relative: str
) -> None:
    repo_root = tmp_path / "template"
    (repo_root / "blueprint" / "nested").mkdir(parents=True)

    assert_path_unsafe(lambda: ensure_safe_target(repo_root, repo_root / relative))


def test_safe_target_rejects_symlink_target(tmp_path: Path) -> None:
    repo_root = tmp_path / "template"
    repo_root.mkdir()
    destination = tmp_path / "destination"
    destination.mkdir()
    target = tmp_path / "generated"
    create_symlink(target, destination, is_directory=True)

    assert_path_unsafe(lambda: ensure_safe_target(repo_root, target))


def test_safe_target_rejects_symlink_ancestor_of_repository_root(tmp_path: Path) -> None:
    source = tmp_path / "source"
    actual_root = source / "template"
    source.mkdir()
    actual_root.mkdir()
    root_alias = tmp_path / "source-alias"
    create_symlink(root_alias, source, is_directory=True)
    target = tmp_path / "generated"

    assert_path_unsafe(lambda: ensure_safe_target(root_alias / "template", target))


def test_safe_target_rejects_symlink_ancestor_of_target_parent(tmp_path: Path) -> None:
    repo_root = tmp_path / "template"
    target_source = tmp_path / "target-source"
    target_parent = target_source / "parent"
    repo_root.mkdir()
    target_parent.mkdir(parents=True)
    target_alias = tmp_path / "target-alias"
    create_symlink(target_alias, target_source, is_directory=True)

    assert_path_unsafe(lambda: ensure_safe_target(repo_root, target_alias / "parent" / "generated"))


@pytest.mark.parametrize(
    "value",
    (
        "",
        "   ",
        ".",
        "./file",
        "folder/../file",
        "folder/./file",
        "folder//file",
        "folder/",
        "/absolute/file",
        "C:\\output\\file",
        "C:/output/file",
        "\\\\server\\share\\file",
        "folder\\file",
        "file\x00name",
        "name:part",
        "bad<name",
        "bad>name",
        'bad"name',
        "bad|name",
        "bad?name",
        "bad*name",
        "control\x1fname",
        "dir/leaf. ",
        "trailing.",
        "trailing ",
        "CON",
        "PRN.txt",
        "NUL.txt",
        "AUX.log",
        "COM1",
        "COM9.ext",
        "LPT1",
        "LPT9.ext",
        "CONIN$",
        "CONOUT$.txt",
        "C:relative",
    ),
)
def test_normalize_output_path_rejects_unsafe_syntax(value: str) -> None:
    assert_path_unsafe(lambda: normalize_output_path(value))


def test_normalize_output_path_rejects_non_string_values() -> None:
    assert_path_unsafe(lambda: normalize_output_path(42))  # type: ignore[arg-type]


def test_normalize_output_path_returns_stable_relative_posix_path() -> None:
    normalized = normalize_output_path("docs/guide.md")

    assert normalized == PurePosixPath("docs/guide.md")
    assert type(normalized) is PurePosixPath


def test_normalize_output_path_allows_unicode_file_names() -> None:
    assert normalize_output_path("资料/éclair-文档.txt") == PurePosixPath("资料/éclair-文档.txt")


def test_ensure_within_returns_resolved_contained_path(tmp_path: Path) -> None:
    root = tmp_path / "root"
    candidate = root / "file.txt"
    candidate.parent.mkdir(parents=True)
    candidate.write_text("ok", encoding="utf-8")

    assert ensure_within(root, candidate) == (root / "file.txt").resolve()


def test_ensure_within_rejects_lexical_parent_segment(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    candidate = root / "child" / ".." / "file.txt"

    assert_path_unsafe(lambda: ensure_within(root, candidate))


def test_ensure_within_rejects_symlink_ancestor_of_root(tmp_path: Path) -> None:
    source = tmp_path / "source"
    root = source / "root"
    source.mkdir()
    root.mkdir()
    source_alias = tmp_path / "source-alias"
    create_symlink(source_alias, source, is_directory=True)

    assert_path_unsafe(lambda: ensure_within(source_alias / "root", source_alias / "root" / "file"))


def test_ensure_within_rejects_escape_without_disclosing_absolute_paths(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    candidate = tmp_path / "outside" / "file.txt"

    with pytest.raises(PathSafetyError, match=r"^PATH_UNSAFE:") as error:
        ensure_within(root, candidate)

    assert str(root) not in str(error.value)
    assert str(candidate) not in str(error.value)


def test_iter_regular_files_returns_absolute_files_in_relative_posix_order(tmp_path: Path) -> None:
    layer = tmp_path / "layer"
    (layer / "nested").mkdir(parents=True)
    (layer / "z.txt").write_text("z", encoding="utf-8")
    (layer / "nested" / "b.txt").write_text("b", encoding="utf-8")
    (layer / "a.txt").write_text("a", encoding="utf-8")

    files = iter_regular_files(layer)

    assert files == [
        (layer / "a.txt").resolve(),
        (layer / "nested" / "b.txt").resolve(),
        (layer / "z.txt").resolve(),
    ]
    assert all(path.is_absolute() for path in files)


def test_iter_regular_files_rejects_symlink_layer_root(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    layer = tmp_path / "layer"
    create_symlink(layer, source, is_directory=True)

    assert_path_unsafe(lambda: iter_regular_files(layer))


def test_iter_regular_files_rejects_symlink_ancestor_of_layer(tmp_path: Path) -> None:
    source = tmp_path / "source"
    layer = source / "layer"
    source.mkdir()
    layer.mkdir()
    (layer / "file.txt").write_text("content", encoding="utf-8")
    source_alias = tmp_path / "source-alias"
    create_symlink(source_alias, source, is_directory=True)

    assert_path_unsafe(lambda: iter_regular_files(source_alias / "layer"))


def test_iter_regular_files_rejects_symlink_directory_entry(tmp_path: Path) -> None:
    layer = tmp_path / "layer"
    external = tmp_path / "external"
    layer.mkdir()
    external.mkdir()
    create_symlink(layer / "linked-directory", external, is_directory=True)

    assert_path_unsafe(lambda: iter_regular_files(layer))


def test_iter_regular_files_rejects_nested_symlink_directory_entry(tmp_path: Path) -> None:
    layer = tmp_path / "layer"
    external = tmp_path / "external"
    nested = layer / "ordinary"
    nested.mkdir(parents=True)
    external.mkdir()
    create_symlink(nested / "linked-directory", external, is_directory=True)

    assert_path_unsafe(lambda: iter_regular_files(layer))


def test_iter_regular_files_rejects_junction_ancestor_of_layer(tmp_path: Path) -> None:
    source = tmp_path / "source"
    layer = source / "layer"
    source.mkdir()
    layer.mkdir()
    (layer / "file.txt").write_text("content", encoding="utf-8")
    source_alias = tmp_path / "source-junction"
    create_junction(source_alias, source)

    assert_path_unsafe(lambda: iter_regular_files(source_alias / "layer"))


def test_iter_regular_files_rejects_symlink_file_entry(tmp_path: Path) -> None:
    layer = tmp_path / "layer"
    external = tmp_path / "external.txt"
    layer.mkdir()
    external.write_text("external", encoding="utf-8")
    create_symlink(layer / "linked.txt", external, is_directory=False)

    assert_path_unsafe(lambda: iter_regular_files(layer))


def test_iter_regular_files_rejects_special_file(tmp_path: Path) -> None:
    layer = tmp_path / "layer"
    layer.mkdir()
    fifo = layer / "special"
    fifo_creator = getattr(os, "mkfifo", None)
    if fifo_creator is None:
        pytest.skip("FIFO creation unavailable on this platform")
    create_fifo = cast(Callable[[str], None], fifo_creator)
    create_fifo(str(fifo))

    assert stat.S_ISFIFO(fifo.lstat().st_mode)
    assert_path_unsafe(lambda: iter_regular_files(layer))


def test_iter_regular_files_rejects_casefold_collision(tmp_path: Path) -> None:
    layer = tmp_path / "layer"
    layer.mkdir()
    (layer / "Alpha.txt").write_text("first", encoding="utf-8")
    try:
        (layer / "alpha.txt").write_text("second", encoding="utf-8")
    except OSError as error:
        pytest.skip(f"case-sensitive names unavailable: {error.__class__.__name__}")
    if len(list(layer.iterdir())) != 2:
        pytest.skip("case-sensitive names unavailable")

    assert_path_unsafe(lambda: iter_regular_files(layer))


def test_path_junction_helper_uses_separate_cmd_argv(tmp_path: Path) -> None:
    """ARGS_FORM: cmd receives mklink and both paths as distinct argv entries."""
    assert _junction_command(tmp_path / "link", tmp_path / "target") == (
        "cmd",
        "/d",
        "/c",
        "mklink",
        "/J",
        str(tmp_path / "link"),
        str(tmp_path / "target"),
    )
