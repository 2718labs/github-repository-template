"""Immutable GitHub Action lock parsing, rendering, and resolution planning."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import cast

APPROVED_ACTIONS = (
    "actions/checkout",
    "actions/setup-node",
    "actions/setup-python",
    "actions/upload-artifact",
    "actions/download-artifact",
    "actions/dependency-review-action",
    "actions/attest-build-provenance",
    "github/codeql-action",
    "astral-sh/setup-uv",
    "pnpm/action-setup",
    "googleapis/release-please-action",
    "step-security/harden-runner",
    "actions/github-script",
)

REVIEWED_RELEASE_TAGS: Mapping[str, str] = MappingProxyType(
    {
        "actions/attest-build-provenance": "v4.2.2",
        "actions/checkout": "v7.0.1",
        "actions/dependency-review-action": "v5.0.0",
        "actions/download-artifact": "v8.0.1",
        "actions/github-script": "v9.0.0",
        "actions/setup-node": "v7.0.0",
        "actions/setup-python": "v7.0.0",
        "actions/upload-artifact": "v7.0.1",
        "astral-sh/setup-uv": "v10.0.1",
        "github/codeql-action": "v4.37.7",
        "googleapis/release-please-action": "v5.0.0",
        "pnpm/action-setup": "v6.0.10",
        "step-security/harden-runner": "v2.21.0",
    }
)

LOCK_TARGET = "governance/actions.lock.json"
_LOCK_KEYS = frozenset({"schema_version", "actions"})
_ENTRY_KEYS = frozenset({"repository", "tag", "commit", "tag_kind", "tag_object", "upstream_url"})
_PLAN_KEYS = frozenset(
    {"schema_version", "target", "previous_lock_sha256", "actions", "moved_tags"}
)
_PLAN_ENTRY_KEYS = frozenset(
    {
        "repository",
        "requested_tag",
        "resolved_commit",
        "previous_tag",
        "previous_commit",
        "previous_tag_kind",
        "previous_tag_object",
        "tag_kind",
        "tag_object",
        "upstream_url",
    }
)
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_TAG_RE = re.compile(r"^v?\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_USES_RE = re.compile(
    r"^\s*(?:-\s*)?uses:\s*"
    r"(?P<repository>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)"
    r"(?P<subpath>/[^@\s#]+)?@(?P<ref>[^\s#]+)"
    r"(?:\s+#\s*(?P<tag>\S+))?\s*$"
)


class ActionLockError(ValueError):
    """Stable, path-redacted action-lock validation failure."""

    def __init__(self, message: str) -> None:
        super().__init__(f"ACTION_LOCK_INVALID: {message}")


class _DuplicateKeyError(ValueError):
    pass


@dataclass(frozen=True)
class ActionResolution:
    """One reviewed tag and the immutable commit it resolves to."""

    repository: str
    tag: str
    commit: str
    tag_kind: str
    tag_object: str
    upstream_url: str


def canonical_json_bytes(payload: Mapping[str, object]) -> bytes:
    """Serialize a canonical compact UTF-8 JSON object with one final LF."""
    return (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        + b"\n"
    )


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError
        result[key] = value
    return result


def _mapping(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ActionLockError(f"{label} must be an object")
    return cast(dict[str, object], value)


def _exact_keys(value: Mapping[str, object], expected: frozenset[str], label: str) -> None:
    missing = sorted(expected.difference(value))
    unknown = sorted(set(value).difference(expected))
    if missing:
        raise ActionLockError(f"{label} is missing keys: {', '.join(missing)}")
    if unknown:
        raise ActionLockError(f"{label} has unknown keys: {', '.join(unknown)}")


def _string(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ActionLockError(f"{label} must be a non-empty string")
    return value


def _sha(value: object, label: str) -> str:
    text = _string(value, label)
    if _SHA_RE.fullmatch(text) is None:
        raise ActionLockError(f"{label} must be a lowercase 40-hex commit")
    return text


def _release_tag(value: object, label: str) -> str:
    text = _string(value, label)
    if _TAG_RE.fullmatch(text) is None:
        raise ActionLockError(f"{label} must be an immutable semantic release tag")
    return text


def _casefold_unique(values: Mapping[str, object], label: str) -> None:
    seen: set[str] = set()
    for value in values:
        folded = value.casefold()
        if folded in seen:
            raise ActionLockError(f"{label} contains a case-insensitive duplicate: {value}")
        seen.add(folded)


def _validate_repository(repository: str) -> None:
    if repository not in APPROVED_ACTIONS:
        raise ActionLockError(f"repository is outside the exact allowlist: {repository}")


def _validate_resolution_fields(
    repository_key: str,
    *,
    repository: object,
    tag: object,
    commit: object,
    tag_kind: object,
    tag_object: object,
    upstream_url: object,
) -> ActionResolution:
    _validate_repository(repository_key)
    canonical_repository = _string(repository, f"actions.{repository_key}.repository")
    if canonical_repository != repository_key:
        raise ActionLockError(
            f"actions.{repository_key}.repository must be the canonical repository identity"
        )
    canonical_tag = _release_tag(tag, f"actions.{repository_key}.tag")
    canonical_commit = _sha(commit, f"actions.{repository_key}.commit")
    kind = _string(tag_kind, f"actions.{repository_key}.tag_kind")
    if kind not in {"annotated", "lightweight"}:
        raise ActionLockError(f"actions.{repository_key}.tag kind must be annotated or lightweight")
    canonical_tag_object = _sha(tag_object, f"actions.{repository_key}.tag_object")
    if kind == "lightweight" and canonical_tag_object != canonical_commit:
        raise ActionLockError(f"actions.{repository_key} lightweight tag object must equal commit")
    if kind == "annotated" and canonical_tag_object == canonical_commit:
        raise ActionLockError(f"actions.{repository_key} annotated tag object must be dereferenced")
    canonical_url = _string(upstream_url, f"actions.{repository_key}.upstream_url")
    if canonical_url != f"https://github.com/{repository_key}":
        raise ActionLockError(f"actions.{repository_key}.upstream URL is not canonical")
    return ActionResolution(
        repository=canonical_repository,
        tag=canonical_tag,
        commit=canonical_commit,
        tag_kind=kind,
        tag_object=canonical_tag_object,
        upstream_url=canonical_url,
    )


def decode_json_object(raw: bytes, label: str) -> dict[str, object]:
    try:
        value = json.loads(raw, object_pairs_hook=_reject_duplicate_keys)
    except _DuplicateKeyError:
        raise ActionLockError(f"{label} contains a duplicate exact key") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ActionLockError(f"{label} is not canonical UTF-8 JSON") from None
    return _mapping(value, label)


def parse_action_lock(
    raw: bytes, *, require_complete: bool = True
) -> Mapping[str, ActionResolution]:
    """Parse and strictly validate action lock bytes without exposing a path."""
    payload = decode_json_object(raw, "action lock")
    _exact_keys(payload, _LOCK_KEYS, "action lock")
    if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
        raise ActionLockError("unsupported action lock schema_version")
    actions = _mapping(payload["actions"], "actions")
    _casefold_unique(actions, "actions")
    actual = set(actions)
    approved = set(APPROVED_ACTIONS)
    if not actual.issubset(approved):
        extra = sorted(actual.difference(approved))
        raise ActionLockError(f"actions allowlist has unapproved repositories: {', '.join(extra)}")
    if require_complete and actual != approved:
        missing = sorted(approved.difference(actual))
        raise ActionLockError(f"actions allowlist is incomplete: {', '.join(missing)}")

    parsed: dict[str, ActionResolution] = {}
    for repository in sorted(actions):
        entry = _mapping(actions[repository], f"actions.{repository}")
        _exact_keys(entry, _ENTRY_KEYS, f"actions.{repository}")
        parsed[repository] = _validate_resolution_fields(
            repository,
            repository=entry["repository"],
            tag=entry["tag"],
            commit=entry["commit"],
            tag_kind=entry["tag_kind"],
            tag_object=entry["tag_object"],
            upstream_url=entry["upstream_url"],
        )
    result: Mapping[str, ActionResolution] = MappingProxyType(parsed)
    canonical_entries: dict[str, object] = {}
    for repository in sorted(result):
        action = result[repository]
        canonical_entries[repository] = {
            "commit": action.commit,
            "repository": action.repository,
            "tag": action.tag,
            "tag_kind": action.tag_kind,
            "tag_object": action.tag_object,
            "upstream_url": action.upstream_url,
        }
    canonical = canonical_json_bytes({"actions": canonical_entries, "schema_version": 1})
    if raw != canonical:
        raise ActionLockError("action lock bytes must be canonical")
    return result


def load_action_lock(
    path: Path, *, require_complete: bool = True
) -> Mapping[str, ActionResolution]:
    """Load a strict action lock while keeping local paths out of failures."""
    try:
        raw = path.read_bytes()
    except OSError:
        raise ActionLockError("cannot read action lock") from None
    return parse_action_lock(raw, require_complete=require_complete)


def action_lock_payload(actions: Mapping[str, ActionResolution]) -> dict[str, object]:
    """Create the canonical schema-v1 payload for a complete reviewed lock."""
    if set(actions) != set(APPROVED_ACTIONS):
        raise ActionLockError("actions allowlist is incomplete")
    entries: dict[str, object] = {}
    for repository in sorted(actions):
        action = actions[repository]
        entries[repository] = {
            "commit": action.commit,
            "repository": action.repository,
            "tag": action.tag,
            "tag_kind": action.tag_kind,
            "tag_object": action.tag_object,
            "upstream_url": action.upstream_url,
        }
    return {"actions": entries, "schema_version": 1}


def parse_ls_remote(repository: str, tag: str, output: str) -> ActionResolution:
    """Parse complete exact-tag ls-remote evidence and peel annotated tags."""
    _validate_repository(repository)
    canonical_tag = _release_tag(tag, "requested tag")
    exact_ref = f"refs/tags/{canonical_tag}"
    peeled_ref = f"{exact_ref}^{{}}"
    refs: dict[str, str] = {}
    for line in output.splitlines():
        fields = line.split("\t")
        if len(fields) != 2 or _SHA_RE.fullmatch(fields[0]) is None:
            raise ActionLockError(f"invalid tag evidence for {repository}")
        object_id, ref = fields
        if ref not in {exact_ref, peeled_ref} or ref in refs:
            raise ActionLockError(f"invalid tag evidence for {repository}")
        refs[ref] = object_id
    if exact_ref not in refs or (peeled_ref in refs and refs[peeled_ref] == refs[exact_ref]):
        raise ActionLockError(f"invalid tag evidence for {repository}")
    tag_object = refs[exact_ref]
    commit = refs.get(peeled_ref, tag_object)
    kind = "annotated" if peeled_ref in refs else "lightweight"
    return ActionResolution(
        repository=repository,
        tag=canonical_tag,
        commit=commit,
        tag_kind=kind,
        tag_object=tag_object,
        upstream_url=f"https://github.com/{repository}",
    )


def _git_environment() -> dict[str, str]:
    allowed = ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP")
    environment = {name: os.environ[name] for name in allowed if name in os.environ}
    environment.update(
        {
            "GCM_INTERACTIVE": "Never",
            "GIT_ASKPASS": "",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return environment


def resolve_tag(repository: str, tag: str) -> ActionResolution:
    """Resolve one exact official GitHub tag without credentials or mutation."""
    _validate_repository(repository)
    canonical_tag = _release_tag(tag, "requested tag")
    git = shutil.which("git")
    if git is None:
        raise ActionLockError("git executable is unavailable")
    exact_ref = f"refs/tags/{canonical_tag}"
    try:
        result = subprocess.run(
            [
                git,
                "ls-remote",
                "--tags",
                f"https://github.com/{repository}.git",
                exact_ref,
                f"{exact_ref}^{{}}",
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            env=_git_environment(),
            timeout=45,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ActionLockError(f"failed to resolve official tag for {repository}") from None
    if result.returncode != 0:
        raise ActionLockError(f"failed to resolve official tag for {repository}")
    return parse_ls_remote(repository, canonical_tag, result.stdout)


def render_uses(
    repository: str,
    lock: Mapping[str, ActionResolution],
    *,
    subpath: str | None = None,
) -> str:
    """Render a commit-pinned uses value with its adjacent reviewed tag comment."""
    if repository not in lock:
        raise ActionLockError(f"repository is outside the exact allowlist: {repository}")
    suffix = ""
    if subpath is not None:
        if (
            not subpath
            or subpath.startswith("/")
            or any(part in {"", ".", ".."} for part in subpath.split("/"))
        ):
            raise ActionLockError("action subpath is not canonical")
        suffix = f"/{subpath}"
    action = lock[repository]
    return f"{repository}{suffix}@{action.commit} # {action.tag}"


def validate_uses_line(line: str, lock: Mapping[str, ActionResolution]) -> None:
    """Reject mutable, unapproved, drifted, or uncommented workflow uses lines."""
    match = _USES_RE.fullmatch(line)
    if match is None:
        raise ActionLockError("uses line is not canonical")
    repository = match.group("repository")
    if repository not in lock:
        raise ActionLockError(f"repository is outside the exact allowlist: {repository}")
    reference = match.group("ref")
    if _SHA_RE.fullmatch(reference) is None:
        raise ActionLockError("uses reference must be a lowercase 40-hex commit")
    tag = match.group("tag")
    if tag is None:
        raise ActionLockError("uses reference requires an adjacent tag comment")
    if _TAG_RE.fullmatch(tag) is None:
        raise ActionLockError("uses tag comment must be a semantic release tag")
    action = lock[repository]
    if reference != action.commit or tag != action.tag:
        raise ActionLockError(f"uses reference does not match the reviewed lock for {repository}")


def build_plan(
    current: Mapping[str, ActionResolution],
    current_raw: bytes,
    resolutions: Mapping[str, ActionResolution],
) -> dict[str, object]:
    """Build one sorted target-bound plan and surface every moved tag."""
    if set(resolutions) != set(APPROVED_ACTIONS):
        raise ActionLockError("resolved actions do not match the exact allowlist")
    actions: dict[str, object] = {}
    moved_tags: list[str] = []
    for repository in sorted(APPROVED_ACTIONS):
        resolution = resolutions[repository]
        validated = _validate_resolution_fields(
            repository,
            repository=resolution.repository,
            tag=resolution.tag,
            commit=resolution.commit,
            tag_kind=resolution.tag_kind,
            tag_object=resolution.tag_object,
            upstream_url=resolution.upstream_url,
        )
        previous = current.get(repository)
        previous_tag = previous.tag if previous is not None else None
        previous_commit = previous.commit if previous is not None else None
        previous_tag_kind = previous.tag_kind if previous is not None else None
        previous_tag_object = previous.tag_object if previous is not None else None
        if (
            previous is not None
            and previous.tag == validated.tag
            and (
                previous.commit != validated.commit
                or previous.tag_object != validated.tag_object
            )
        ):
            moved_tags.append(repository)
        actions[repository] = {
            "previous_commit": previous_commit,
            "previous_tag": previous_tag,
            "previous_tag_kind": previous_tag_kind,
            "previous_tag_object": previous_tag_object,
            "repository": repository,
            "requested_tag": validated.tag,
            "resolved_commit": validated.commit,
            "tag_kind": validated.tag_kind,
            "tag_object": validated.tag_object,
            "upstream_url": validated.upstream_url,
        }
    return {
        "actions": actions,
        "moved_tags": moved_tags,
        "previous_lock_sha256": hashlib.sha256(current_raw).hexdigest(),
        "schema_version": 1,
        "target": LOCK_TARGET,
    }


def validate_plan(payload: Mapping[str, object]) -> Mapping[str, ActionResolution]:
    """Validate a complete plan and return its proposed immutable lock."""
    _exact_keys(payload, _PLAN_KEYS, "plan")
    if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
        raise ActionLockError("unsupported plan schema_version")
    if payload["target"] != LOCK_TARGET:
        raise ActionLockError("plan target does not match the canonical action lock")
    previous_digest = _string(payload["previous_lock_sha256"], "plan.previous_lock_sha256")
    if _SHA256_RE.fullmatch(previous_digest) is None:
        raise ActionLockError("plan.previous_lock_sha256 must be lowercase 64-hex")
    actions = _mapping(payload["actions"], "plan.actions")
    _casefold_unique(actions, "plan.actions")
    if set(actions) != set(APPROVED_ACTIONS):
        raise ActionLockError("plan actions do not match the exact allowlist")
    proposed: dict[str, ActionResolution] = {}
    expected_moved: list[str] = []
    for repository in sorted(actions):
        entry = _mapping(actions[repository], f"plan.actions.{repository}")
        _exact_keys(entry, _PLAN_ENTRY_KEYS, f"plan.actions.{repository}")
        previous_tag_value = entry["previous_tag"]
        previous_commit_value = entry["previous_commit"]
        previous_tag_kind_value = entry["previous_tag_kind"]
        previous_tag_object_value = entry["previous_tag_object"]
        previous_values = (
            previous_tag_value,
            previous_commit_value,
            previous_tag_kind_value,
            previous_tag_object_value,
        )
        if any(value is None for value in previous_values) and not all(
            value is None for value in previous_values
        ):
            raise ActionLockError(
                f"plan.actions.{repository} previous tag identity must be wholly present or null"
            )
        if previous_tag_value is not None:
            previous_tag = _release_tag(
                previous_tag_value, f"plan.actions.{repository}.previous_tag"
            )
        else:
            previous_tag = None
        if previous_commit_value is not None:
            previous_commit = _sha(
                previous_commit_value, f"plan.actions.{repository}.previous_commit"
            )
        else:
            previous_commit = None
        if previous_tag_kind_value is not None:
            previous_tag_kind = _string(
                previous_tag_kind_value,
                f"plan.actions.{repository}.previous_tag_kind",
            )
            if previous_tag_kind not in {"annotated", "lightweight"}:
                raise ActionLockError(
                    f"plan.actions.{repository}.previous_tag_kind must be annotated or lightweight"
                )
        else:
            previous_tag_kind = None
        if previous_tag_object_value is not None:
            previous_tag_object = _sha(
                previous_tag_object_value,
                f"plan.actions.{repository}.previous_tag_object",
            )
        else:
            previous_tag_object = None
        if previous_tag_kind == "lightweight" and previous_tag_object != previous_commit:
            raise ActionLockError(
                f"plan.actions.{repository} previous lightweight tag object must equal commit"
            )
        if previous_tag_kind == "annotated" and previous_tag_object == previous_commit:
            raise ActionLockError(
                f"plan.actions.{repository} previous annotated tag object must be dereferenced"
            )
        resolution = _validate_resolution_fields(
            repository,
            repository=entry["repository"],
            tag=entry["requested_tag"],
            commit=entry["resolved_commit"],
            tag_kind=entry["tag_kind"],
            tag_object=entry["tag_object"],
            upstream_url=entry["upstream_url"],
        )
        if (
            previous_tag == resolution.tag
            and previous_commit is not None
            and (
                previous_commit != resolution.commit
                or previous_tag_object != resolution.tag_object
            )
        ):
            expected_moved.append(repository)
        proposed[repository] = resolution
    moved = payload["moved_tags"]
    if not isinstance(moved, list):
        raise ActionLockError("plan.moved_tags must be a string array")
    moved_items = cast(list[object], moved)
    if any(not isinstance(item, str) for item in moved_items):
        raise ActionLockError("plan.moved_tags must be a string array")
    if cast(list[str], moved_items) != expected_moved:
        raise ActionLockError("plan moved-tag evidence is not canonical")
    return MappingProxyType(proposed)


def plan_sha256(payload: Mapping[str, object]) -> str:
    """Hash the exact canonical plan representation."""
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()
