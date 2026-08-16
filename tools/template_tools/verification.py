"""Generated-repository verification and its command-line entry point."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import NoReturn

from template_tools.errors import StateError, VerificationError, VerificationRule
from template_tools.jsonio import arguments_are_utf8, error_result, write_canonical_json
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


class _VerificationParser(argparse.ArgumentParser):
    json_output = False

    def error(self, message: str) -> NoReturn:
        if self.json_output:
            self.print_usage(sys.stderr)
            self.exit(2, f"{self.prog}: error: invalid command-line arguments\n")
        super().error(message)


def _failure(rule: VerificationRule, message: str) -> VerificationError:
    return VerificationError(rule, message)


def _path_text(value: str | Path, label: str) -> str:
    try:
        text = os.fspath(value)
        text.encode("utf-8")
    except (TypeError, UnicodeEncodeError):
        raise _failure(VerificationRule.PATH_SAFETY, f"{label} is not valid UTF-8") from None
    if not text or "\x00" in text:
        raise _failure(VerificationRule.PATH_SAFETY, f"{label} is not lexical")
    return text


def _has_dot_segment(value: str) -> bool:
    return any(part in {".", ".."} for part in value.replace("\\", "/").split("/"))


def _canonical_paths(target: str | Path, state_path: str | Path | None) -> tuple[Path, Path]:
    target_text = _path_text(target, "target path")
    try:
        if _has_dot_segment(target_text):
            raise _failure(VerificationRule.PATH_SAFETY, "target path is not lexical")
        lexical_target_text = os.path.abspath(target_text)
        canonical_state_text = os.path.join(lexical_target_text, *STATE_PATH.parts)
        if state_path is None:
            return Path(lexical_target_text), Path(canonical_state_text)
        lexical_state_text = _path_text(state_path, "state path")
        if _has_dot_segment(lexical_state_text):
            raise _failure(VerificationRule.PATH_SAFETY, "state path is not canonical")
    except (OSError, ValueError):
        raise _failure(VerificationRule.PATH_SAFETY, "path cannot be normalized") from None
    if lexical_state_text != canonical_state_text:
        raise _failure(VerificationRule.PATH_SAFETY, "state path is not the canonical target state")
    return Path(lexical_target_text), Path(canonical_state_text)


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
        raise _failure(VerificationRule.STATE, "canonical generation state is missing")
    if os.name != "nt" and state_entry.mode != 0o644:
        raise _failure(VerificationRule.FILE_MODE, "generation state mode does not match")
    try:
        state_entry.payload.decode("utf-8")
    except UnicodeDecodeError:
        pass
    else:
        if TOKEN_PATTERN.search(state_entry.payload) is not None:
            raise _failure(
                VerificationRule.TOKEN_RESIDUE,
                "unresolved template token in canonical state",
            )
    try:
        return parse_state(state_entry.payload)
    except VerificationError:
        raise
    except StateError:
        raise _failure(VerificationRule.STATE, "canonical generation state is invalid") from None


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
            raise _failure(VerificationRule.TOKEN_RESIDUE, f"unresolved template token in {path}")

    if set(relevant) != set(expected):
        raise _failure(VerificationRule.FILE_SET, "generated file set does not match state")

    actual_files: list[StateFile] = []
    for path in sorted(expected):
        expected_item = expected[path]
        observed_item = relevant[path]
        if os.name != "nt" and observed_item.mode != expected_item.mode:
            raise _failure(
                VerificationRule.FILE_MODE, f"generated file mode does not match: {path}"
            )
        digest = hashlib.sha256(observed_item.payload).hexdigest()
        if digest != expected_item.sha256:
            raise _failure(
                VerificationRule.FILE_DIGEST,
                f"generated file digest does not match: {path}",
            )
        actual_files.append(
            StateFile(path=expected_item.path, mode=expected_item.mode, sha256=digest)
        )

    expected_directory_set = set(expected_directories(state))
    ignored_paths = {path for path in ordinary if path not in expected and _ignored(path)}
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
        raise _failure(VerificationRule.FILE_SET, "generated directory set does not match state")

    if state_tree_sha256(tuple(actual_files)) != state.tree_sha256:
        raise _failure(VerificationRule.TREE_DIGEST, "generated tree digest does not match state")


def verify_generated_repository(
    target: str | Path, *, state_path: str | Path | None = None
) -> GenerationState:
    """Verify a generated tree with a frozen ignored set and a double snapshot."""
    lexical_target, _ = _canonical_paths(target, state_path)
    try:
        first = snapshot_generated_tree(lexical_target)
    except StateError:
        raise _failure(
            VerificationRule.PATH_SAFETY, "generated target cannot be safely read"
        ) from None
    state = _parse_snapshot_state(first)
    _validate_snapshot(first, state)
    try:
        second = snapshot_generated_tree(lexical_target)
    except StateError:
        raise _failure(
            VerificationRule.PATH_SAFETY, "generated target cannot be safely re-read"
        ) from None
    if first != second:
        raise _failure(VerificationRule.PATH_SAFETY, "generated target changed during verification")
    second_state = _parse_snapshot_state(second)
    _validate_snapshot(second, second_state)
    if state != second_state:
        raise _failure(VerificationRule.STATE, "generation state changed during verification")
    return second_state


def _parser(*, json_output: bool) -> argparse.ArgumentParser:
    parser = _VerificationParser(
        prog="verify.py", description="Verify a generated 2718lab repository."
    )
    parser.json_output = json_output
    parser.add_argument("--json", action="store_true", help="emit canonical JSON")
    commands = parser.add_subparsers(dest="command", required=True)
    generated = commands.add_parser("generated", help="verify a generated repository")
    generated.json_output = json_output
    generated.add_argument("path")
    generated.add_argument("--state", default=None)
    generated.add_argument("--json", action="store_true", help="emit canonical JSON")
    return parser


def _emit(payload: dict[str, object], *, json_output: bool) -> None:
    if json_output:
        write_canonical_json(payload)
    else:
        print(f"{payload['status']}: tree_sha256={payload['tree_sha256']}")


def verification_main(argv: Sequence[str] | None = None) -> int:
    """Run the generated-repository verifier."""
    raw_arguments = tuple(sys.argv[1:] if argv is None else argv)
    json_output = "--json" in raw_arguments
    parser = _parser(json_output=json_output)
    try:
        if not arguments_are_utf8(raw_arguments):
            parser.error("arguments must be valid UTF-8 text")
        arguments = parser.parse_args(tuple(item for item in raw_arguments if item != "--json"))
    except SystemExit as error:
        if error.code != 0 and json_output:
            write_canonical_json(error_result(2, "CLI_USAGE"))
        raise
    try:
        state = verify_generated_repository(arguments.path, state_path=arguments.state)
    except VerificationError as error:
        if json_output:
            _emit({"rule": error.rule_id, "status": "failed"}, json_output=True)
        print(f"[{error.rule_id}] {error}", file=sys.stderr)
        return 20
    except StateError as error:
        fallback = _failure(VerificationRule.STATE, "generated state verification failed")
        if json_output:
            _emit({"rule": fallback.rule_id, "status": "failed"}, json_output=True)
        print(f"[{fallback.rule_id}] {error}", file=sys.stderr)
        return 20
    _emit(
        {"profile": state.profile, "status": "verified", "tree_sha256": state.tree_sha256},
        json_output=json_output,
    )
    return 0
