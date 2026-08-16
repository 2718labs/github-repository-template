"""Generated-repository verification and its command-line entry point."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from template_tools.errors import StateError, VerificationError
from template_tools.render import TOKEN_PATTERN
from template_tools.state import (
    STATE_PATH,
    GeneratedSnapshot,
    GenerationState,
    StateFile,
    expected_directories,
    parse_state,
    snapshot_generated_tree,
    state_tree_sha256,
)

RULE_GENERATED_STATE = "GENERATED_STATE"
RULE_PATH_SAFETY = "PATH_SAFETY"
RULE_FILE_SET = "FILE_SET"
RULE_FILE_MODE = "FILE_MODE"
RULE_FILE_DIGEST = "FILE_DIGEST"
RULE_TREE_DIGEST = "TREE_DIGEST"
RULE_TOKEN_RESIDUE = "TOKEN_RESIDUE"

_ROOT_IGNORED_NAMES = frozenset(
    {
        ".git",
        ".venv",
        ".pytest_cache",
        ".ruff_cache",
        ".coverage",
        "htmlcov",
        "node_modules",
        "dist",
        "build",
        "coverage",
        "playwright-report",
        "test-results",
    }
)
_IGNORED_SUFFIXES = frozenset({".pyc", ".pyo"})


def _json_line(payload: dict[str, object]) -> None:
    line = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8") + b"\n"
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()


def _failure(rule_id: str, message: str) -> VerificationError:
    return VerificationError(rule_id, message)


def _same_lexical_path(first: Path, second: Path) -> bool:
    try:
        return os.path.normcase(os.path.normpath(str(first))) == os.path.normcase(
            os.path.normpath(str(second))
        )
    except OSError:
        return False


def _canonical_paths(target: Path, state_path: Path | None) -> tuple[Path, Path]:
    try:
        if any(part in {".", ".."} for part in target.parts):
            raise _failure(RULE_PATH_SAFETY, "target path is not lexical")
        lexical_target = Path(os.path.abspath(target))
        canonical_state = lexical_target.joinpath(*STATE_PATH.parts)
        if state_path is None:
            return lexical_target, canonical_state
        if any(part in {".", ".."} for part in state_path.parts):
            raise _failure(RULE_PATH_SAFETY, "state path is not canonical")
        lexical_state = Path(os.path.abspath(state_path))
    except OSError:
        raise _failure(RULE_PATH_SAFETY, "path cannot be normalized") from None
    if not _same_lexical_path(lexical_state, canonical_state):
        raise _failure(RULE_PATH_SAFETY, "state path is not the canonical target state")
    return lexical_target, canonical_state


def _ignored(path: str) -> bool:
    parts = PurePosixPath(path).parts
    if not parts:
        return False
    if parts[0].casefold() in _ROOT_IGNORED_NAMES:
        return True
    if any(part.casefold() == "__pycache__" for part in parts[:-1]):
        return True
    return PurePosixPath(path).suffix.casefold() in _IGNORED_SUFFIXES


def _ignored_directory(path: str) -> bool:
    parts = PurePosixPath(path).parts
    if not parts:
        return False
    return parts[0].casefold() in _ROOT_IGNORED_NAMES or any(
        part.casefold() == "__pycache__" for part in parts
    )


def _ancestors(path: str) -> set[str]:
    parts = PurePosixPath(path).parts[:-1]
    return {PurePosixPath(*parts[:length]).as_posix() for length in range(1, len(parts) + 1)}


def _parse_snapshot_state(snapshot: GeneratedSnapshot) -> GenerationState:
    observed = {item.path.as_posix(): item for item in snapshot.files}
    state_entry = observed.get(STATE_PATH.as_posix())
    if state_entry is None:
        raise _failure(RULE_GENERATED_STATE, "canonical generation state is missing")
    if os.name != "nt" and state_entry.mode != 0o644:
        raise _failure(RULE_FILE_MODE, "generation state mode does not match")
    try:
        state_entry.payload.decode("utf-8")
    except UnicodeDecodeError:
        pass
    else:
        if TOKEN_PATTERN.search(state_entry.payload) is not None:
            raise _failure(RULE_TOKEN_RESIDUE, "unresolved template token in canonical state")
    try:
        return parse_state(state_entry.payload)
    except VerificationError:
        raise
    except StateError:
        raise _failure(RULE_GENERATED_STATE, "canonical generation state is invalid") from None


def _validate_snapshot(snapshot: GeneratedSnapshot, state: GenerationState) -> None:
    expected = {item.path.as_posix(): item for item in state.files}
    ordinary = {
        item.path.as_posix(): item
        for item in snapshot.files
        if item.path.as_posix() != STATE_PATH.as_posix()
    }
    relevant = {
        path: item for path, item in ordinary.items() if path in expected or not _ignored(path)
    }

    for path, item in relevant.items():
        try:
            item.payload.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if TOKEN_PATTERN.search(item.payload) is not None:
            raise _failure(RULE_TOKEN_RESIDUE, f"unresolved template token in {path}")

    if set(relevant) != set(expected):
        raise _failure(RULE_FILE_SET, "generated file set does not match state")

    actual_files: list[StateFile] = []
    for path in sorted(expected):
        expected_item = expected[path]
        observed_item = relevant[path]
        if os.name != "nt" and observed_item.mode != expected_item.mode:
            raise _failure(RULE_FILE_MODE, f"generated file mode does not match: {path}")
        digest = hashlib.sha256(observed_item.payload).hexdigest()
        if digest != expected_item.sha256:
            raise _failure(RULE_FILE_DIGEST, f"generated file digest does not match: {path}")
        actual_files.append(
            StateFile(path=expected_item.path, mode=expected_item.mode, sha256=digest)
        )

    expected_directory_set = set(expected_directories(state))
    ignored_paths = {
        path for path in ordinary if path not in expected and _ignored(path)
    }
    ignored_directories = {
        directory.path
        for directory in snapshot.directories
        if directory.path
        and directory.path not in expected_directory_set
        and _ignored_directory(directory.path)
    }
    ignored_ancestors: set[str] = set()
    for path in (*ignored_paths, *ignored_directories):
        ignored_ancestors.update(_ancestors(path))
    actual_directory_set = {
        item.path
        for item in snapshot.directories
        if item.path
        and (
            item.path in expected_directory_set
            or (item.path not in ignored_directories and item.path not in ignored_ancestors)
        )
    }
    if actual_directory_set != expected_directory_set:
        raise _failure(RULE_FILE_SET, "generated directory set does not match state")

    if state_tree_sha256(tuple(actual_files)) != state.tree_sha256:
        raise _failure(RULE_TREE_DIGEST, "generated tree digest does not match state")


def verify_generated_repository(
    target: Path, *, state_path: Path | None = None
) -> GenerationState:
    """Verify a generated tree with a frozen ignored set and a double snapshot."""
    lexical_target, _ = _canonical_paths(target, state_path)
    try:
        first = snapshot_generated_tree(lexical_target)
    except StateError:
        raise _failure(RULE_PATH_SAFETY, "generated target cannot be safely read") from None
    state = _parse_snapshot_state(first)
    _validate_snapshot(first, state)
    try:
        second = snapshot_generated_tree(lexical_target)
    except StateError:
        raise _failure(RULE_PATH_SAFETY, "generated target cannot be safely re-read") from None
    if first != second:
        raise _failure(RULE_PATH_SAFETY, "generated target changed during verification")
    second_state = _parse_snapshot_state(second)
    _validate_snapshot(second, second_state)
    if state != second_state:
        raise _failure(RULE_GENERATED_STATE, "generation state changed during verification")
    return second_state


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verify.py", description="Verify a generated 2718lab repository."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    generated = commands.add_parser("generated", help="verify a generated repository")
    generated.add_argument("path", type=Path)
    generated.add_argument("--state", type=Path, default=None)
    generated.add_argument("--json", action="store_true", dest="json_output")
    return parser


def _emit(payload: dict[str, object], *, json_output: bool) -> None:
    if json_output:
        _json_line(payload)
    else:
        print(f"{payload['status']}: tree_sha256={payload['tree_sha256']}")


def verification_main(argv: Sequence[str] | None = None) -> int:
    """Run the generated-repository verifier."""
    parser = _parser()
    arguments = parser.parse_args(argv)
    try:
        state = verify_generated_repository(arguments.path, state_path=arguments.state)
    except VerificationError as error:
        if arguments.json_output:
            _emit({"rule": error.rule_id, "status": "failed"}, json_output=True)
        print(f"[{error.rule_id}] {error}", file=sys.stderr)
        return 20
    except StateError as error:
        fallback = _failure(RULE_GENERATED_STATE, "generated state verification failed")
        if arguments.json_output:
            _emit({"rule": fallback.rule_id, "status": "failed"}, json_output=True)
        print(f"[{fallback.rule_id}] {error}", file=sys.stderr)
        return 20
    _emit(
        {"profile": state.profile, "status": "verified", "tree_sha256": state.tree_sha256},
        json_output=arguments.json_output,
    )
    return 0
