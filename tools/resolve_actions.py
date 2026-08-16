"""Hash-bound plan/apply/verify CLI for the canonical GitHub Action lock."""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

from template_tools.actions import (
    APPROVED_ACTIONS,
    LOCK_TARGET,
    REVIEWED_RELEASE_TAGS,
    ActionLockError,
    ActionResolution,
    action_lock_payload,
    build_plan,
    canonical_json_bytes,
    decode_json_object,
    load_action_lock,
    parse_action_lock,
    plan_sha256,
    resolve_tag,
    validate_plan,
)
from template_tools.jsonio import write_canonical_json

Resolver = Callable[[str, str], ActionResolution]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="resolve_actions.py", exit_on_error=False)
    subcommands = parser.add_subparsers(dest="command", required=True)
    plan = subcommands.add_parser("plan", exit_on_error=False)
    plan.add_argument("--out", required=True)
    apply = subcommands.add_parser("apply", exit_on_error=False)
    apply.add_argument("--plan", required=True)
    apply.add_argument("--expect-plan-sha256", required=True)
    apply.add_argument("--accept-tag-move", action="store_true")
    apply.add_argument("--confirm-tag-move-sha256")
    subcommands.add_parser("verify", exit_on_error=False)
    return parser


def _error(message: str, *, code: int = 2) -> int:
    write_canonical_json({"code": code, "error": message, "status": "error"})
    return code


def _read_bytes(path: Path, label: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        raise ActionLockError(f"cannot read {label}") from None


def _read_plan(path: Path) -> tuple[dict[str, object], bytes]:
    raw = _read_bytes(path, "plan")
    payload = decode_json_object(raw, "plan")
    validate_plan(payload)
    canonical = canonical_json_bytes(payload)
    if raw != canonical:
        raise ActionLockError("plan bytes are not canonical")
    return payload, raw


def _plan(
    repository_root: Path,
    out: Path,
    resolver: Resolver,
) -> int:
    lock_path = repository_root / LOCK_TARGET
    try:
        is_lock = out.resolve(strict=False) == lock_path.resolve(strict=False)
        if out.exists() and out.samefile(lock_path):
            is_lock = True
        if is_lock:
            raise ActionLockError(
                "plan output cannot replace the action lock without explicit apply"
            )
    except OSError:
        raise ActionLockError("cannot resolve requested plan output") from None
    current_raw = _read_bytes(lock_path, "action lock")
    current = parse_action_lock(current_raw, require_complete=False)
    resolutions = {
        repository: resolver(repository, REVIEWED_RELEASE_TAGS[repository])
        for repository in APPROVED_ACTIONS
    }
    payload = build_plan(current, current_raw, resolutions)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(canonical_json_bytes(payload))
    except OSError:
        raise ActionLockError("cannot write requested plan output") from None
    write_canonical_json(
        {
            "actions": len(APPROVED_ACTIONS),
            "moved_tags": payload["moved_tags"],
            "plan_sha256": plan_sha256(payload),
            "status": "planned",
        }
    )
    return 0


def _apply(
    repository_root: Path,
    plan_path: Path,
    expected_sha256: str,
    *,
    accept_tag_move: bool,
    confirm_tag_move_sha256: str | None,
) -> int:
    payload, raw_plan = _read_plan(plan_path)
    actual_plan_sha256 = hashlib.sha256(raw_plan).hexdigest()
    if expected_sha256 != actual_plan_sha256:
        raise ActionLockError("expected plan SHA-256 does not match exact plan bytes")
    proposed = validate_plan(payload)
    proposed_raw = canonical_json_bytes(action_lock_payload(proposed))
    lock_path = repository_root / LOCK_TARGET
    current_raw = _read_bytes(lock_path, "action lock")
    if current_raw == proposed_raw:
        write_canonical_json(
            {
                "changed": False,
                "lock_sha256": hashlib.sha256(current_raw).hexdigest(),
                "status": "applied",
            }
        )
        return 0
    if hashlib.sha256(current_raw).hexdigest() != payload["previous_lock_sha256"]:
        raise ActionLockError("target action lock no longer matches the plan base")
    current = parse_action_lock(current_raw, require_complete=False)
    planned_actions = cast(dict[str, object], payload["actions"])
    actual_moved: list[str] = []
    for repository in sorted(APPROVED_ACTIONS):
        previous = current.get(repository)
        entry = cast(dict[str, object], planned_actions[repository])
        if entry["previous_tag"] != (previous.tag if previous is not None else None) or entry[
            "previous_commit"
        ] != (previous.commit if previous is not None else None):
            raise ActionLockError("plan previous state does not match the current action lock")
        if (
            previous is not None
            and previous.tag == proposed[repository].tag
            and previous.commit != proposed[repository].commit
        ):
            actual_moved.append(repository)
    moved = cast(list[str], payload["moved_tags"])
    if moved != actual_moved:
        raise ActionLockError("plan moved-tag evidence does not match the current action lock")
    if moved and (not accept_tag_move or confirm_tag_move_sha256 != actual_plan_sha256):
        raise ActionLockError("moved tags require both explicit independent confirmations")
    try:
        lock_path.write_bytes(proposed_raw)
    except OSError:
        raise ActionLockError("cannot write canonical action lock") from None
    write_canonical_json(
        {
            "changed": True,
            "lock_sha256": hashlib.sha256(proposed_raw).hexdigest(),
            "status": "applied",
        }
    )
    return 0


def _verify(repository_root: Path, resolver: Resolver) -> int:
    lock_path = repository_root / LOCK_TARGET
    raw = _read_bytes(lock_path, "action lock")
    locked = load_action_lock(lock_path)
    for repository in APPROVED_ACTIONS:
        expected = locked[repository]
        current = resolver(repository, expected.tag)
        if current != expected:
            raise ActionLockError(f"official tag drift detected for {repository}")
    write_canonical_json(
        {
            "actions": len(locked),
            "lock_sha256": hashlib.sha256(raw).hexdigest(),
            "status": "verified",
        }
    )
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    repository_root: Path | None = None,
    resolver: Resolver = resolve_tag,
) -> int:
    """Execute one explicit action-lock operation and emit one canonical receipt."""
    root = repository_root or Path(__file__).resolve().parents[1]
    try:
        try:
            arguments = _parser().parse_args(argv)
        except (argparse.ArgumentError, SystemExit):
            return _error("an explicit valid subcommand is required")
        if arguments.command == "plan":
            return _plan(root, Path(cast(str, arguments.out)), resolver)
        if arguments.command == "apply":
            return _apply(
                root,
                Path(cast(str, arguments.plan)),
                cast(str, arguments.expect_plan_sha256),
                accept_tag_move=cast(bool, arguments.accept_tag_move),
                confirm_tag_move_sha256=cast(str | None, arguments.confirm_tag_move_sha256),
            )
        if arguments.command == "verify":
            return _verify(root, resolver)
        return _error("an explicit valid subcommand is required")
    except ActionLockError as error:
        return _error(str(error))


if __name__ == "__main__":
    sys.exit(main())
