"""Canonical generation-state construction and verification."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import cast

from template_tools.errors import PathSafetyError, StateError
from template_tools.licenses import select_license
from template_tools.models import GenerationRequest, TemplateManifest
from template_tools.paths import ensure_within, normalize_output_path
from template_tools.render import PlannedState, RenderPlan

_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "template_source_commit",
        "template_manifest_sha256",
        "action_lock_sha256",
        "profile",
        "packs",
        "license",
        "inputs",
        "files",
        "tree_sha256",
    }
)
_FILE_KEYS = frozenset({"path", "mode", "sha256"})
_STATE_PATH = PurePosixPath(".2718lab/template-state.json")
_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


def _invalid(message: str) -> StateError:
    return StateError(message)


def _exact_keys(value: Mapping[str, object], expected: frozenset[str], label: str) -> None:
    unknown = sorted(set(value).difference(expected))
    missing = sorted(expected.difference(value))
    if unknown:
        raise _invalid(f"{label} has unknown keys: {', '.join(unknown)}")
    if missing:
        raise _invalid(f"{label} is missing keys: {', '.join(missing)}")


def _is_link_or_reparse(metadata: os.stat_result) -> bool:
    attributes = getattr(metadata, "st_file_attributes", 0) or 0
    return stat.S_ISLNK(metadata.st_mode) or bool(attributes & 0x0400)


def _identity(metadata: os.stat_result) -> tuple[int, int, int, int, int]:
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_mode,
    )


def _directory_identity(metadata: os.stat_result) -> tuple[int, int, int]:
    return (metadata.st_dev, metadata.st_ino, metadata.st_mode)


def _read_regular(path: Path, label: str) -> tuple[bytes, os.stat_result]:
    try:
        before = path.lstat()
        if _is_link_or_reparse(before) or not stat.S_ISREG(before.st_mode):
            raise _invalid(f"{label} is not a regular non-link file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if _is_link_or_reparse(opened) or not stat.S_ISREG(opened.st_mode):
                raise _invalid(f"opened {label} is not a regular non-link file")
            if _identity(before) != _identity(opened):
                raise _invalid(f"{label} identity changed before open")
            data = stream.read()
            after = os.fstat(stream.fileno())
            if _is_link_or_reparse(after) or not stat.S_ISREG(after.st_mode):
                raise _invalid(f"{label} changed type during read")
            if _identity(opened) != _identity(after):
                raise _invalid(f"{label} identity changed during read")
            return data, opened
    except OSError:
        raise _invalid(f"cannot read {label}") from None


def _read_bytes(path: Path, label: str) -> bytes:
    return _read_regular(path, label)[0]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hex(value: object, length: int, label: str) -> str:
    pattern = _HEX40 if length == 40 else _HEX64
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise _invalid(f"{label} must be lowercase {length}-hex")
    return value


def _string(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise _invalid(f"{label} must be a non-empty string")
    return value


def _integer(value: object, label: str) -> int:
    if type(value) is not int:
        raise _invalid(f"{label} must be an integer")
    return value


def _normalize_json(value: object, label: str) -> object:
    if value is None or type(value) in {bool, int} or isinstance(value, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise _invalid(f"{label} contains a non-finite number")
        return value
    if isinstance(value, (list, tuple)):
        values = cast(list[object] | tuple[object, ...], value)
        return tuple(_normalize_json(item, label) for item in values)
    if isinstance(value, Mapping):
        mapping = cast(Mapping[object, object], value)
        normalized: dict[str, object] = {}
        for key, item in mapping.items():
            if not isinstance(key, str):
                raise _invalid(f"{label} contains a non-string key")
            normalized[key] = _normalize_json(item, label)
        return MappingProxyType(normalized)
    raise _invalid(f"{label} contains a non-JSON value")


def _json_value(value: object) -> object:
    if isinstance(value, Mapping):
        mapping = cast(Mapping[str, object], value)
        return {key: _json_value(item) for key, item in mapping.items()}
    if isinstance(value, tuple):
        values = cast(tuple[object, ...], value)
        return [_json_value(item) for item in values]
    return value


def _encode(payload: Mapping[str, object]) -> bytes:
    try:
        text = json.dumps(
            _json_value(payload),
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        )
    except (TypeError, ValueError):
        raise _invalid("state payload is not JSON-safe") from None
    return f"{text}\n".encode()


@dataclass(frozen=True)
class StateFile:
    path: PurePosixPath
    mode: int
    sha256: str

    def to_payload(self) -> dict[str, object]:
        return {"path": self.path.as_posix(), "mode": self.mode, "sha256": self.sha256}


@dataclass(frozen=True)
class GenerationState:
    schema_version: int
    template_source_commit: str
    template_manifest_sha256: str
    action_lock_sha256: str
    profile: str
    packs: tuple[str, ...]
    license: str
    inputs: Mapping[str, object]
    files: tuple[StateFile, ...]
    tree_sha256: str

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "template_source_commit": self.template_source_commit,
            "template_manifest_sha256": self.template_manifest_sha256,
            "action_lock_sha256": self.action_lock_sha256,
            "profile": self.profile,
            "packs": list(self.packs),
            "license": self.license,
            "inputs": _json_value(self.inputs),
            "files": [item.to_payload() for item in self.files],
            "tree_sha256": self.tree_sha256,
        }

    def to_bytes(self) -> bytes:
        return _encode(self.to_payload())


def _tree_sha256(files: tuple[StateFile, ...]) -> str:
    encoded = json.dumps(
        [item.to_payload() for item in files],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return _sha256(encoded)


def _state_files(plan: RenderPlan) -> tuple[StateFile, ...]:
    previous = ""
    casefold_paths: set[str] = set()
    result: list[StateFile] = []
    for item in plan.files:
        try:
            normalized = normalize_output_path(item.output_path.as_posix())
        except PathSafetyError:
            raise _invalid("plan contains an unsafe output path") from None
        output = normalized.as_posix()
        if normalized != item.output_path:
            raise _invalid("plan contains a non-normalized output path")
        if previous and output <= previous:
            raise _invalid("plan file paths are not strictly sorted")
        previous = output
        casefold = output.casefold()
        if casefold in casefold_paths:
            raise _invalid("plan contains a case-insensitive collision")
        if any(
            casefold.startswith(f"{existing}/") or existing.startswith(f"{casefold}/")
            for existing in casefold_paths
        ):
            raise _invalid("plan contains a file-directory collision")
        if (
            casefold == _STATE_PATH.as_posix().casefold()
            or casefold.startswith(f"{_STATE_PATH.as_posix().casefold()}/")
            or _STATE_PATH.as_posix().casefold().startswith(f"{casefold}/")
        ):
            raise _invalid("plan contains the reserved state path")
        casefold_paths.add(casefold)
        if item.mode not in {0o644, 0o755}:
            raise _invalid("plan contains a non-canonical file mode")
        digest = _hex(item.sha256, 64, "plan file sha256")
        if _sha256(item.rendered_bytes) != digest:
            raise _invalid("plan file hash mismatch")
        result.append(StateFile(path=normalized, mode=item.mode, sha256=digest))
    files = tuple(result)
    _hex(plan.tree_sha256, 64, "plan tree sha256")
    if _tree_sha256(files) != plan.tree_sha256:
        raise _invalid("plan tree digest mismatch")
    return files


def _default_inputs(request: GenerationRequest) -> Mapping[str, object]:
    return {
        "repository_name": request.repository_name,
        "package_import": request.package_import,
        "display_name": request.display_name,
        "description": request.description,
        "github_owner": request.github_owner,
        "default_branch": request.default_branch,
        "year": request.year,
    }


def _verify_provenance_file(
    manifest: TemplateManifest, path: Path, expected_digest: str, label: str
) -> str:
    expected = _hex(expected_digest, 64, f"{label} sha256")
    try:
        safe_path = ensure_within(manifest.repository_root, path)
    except PathSafetyError:
        raise _invalid(f"{label} provenance path is unsafe") from None
    if _sha256(_read_bytes(safe_path, label)) != expected:
        raise _invalid(f"{label} provenance drift detected")
    return expected


def build_state(
    plan: RenderPlan,
    manifest: TemplateManifest,
    request: GenerationRequest,
    *,
    template_source_commit: str,
    inputs: Mapping[str, object] | Mapping[object, object] | None = None,
) -> PlannedState:
    if plan.state is not None:
        raise _invalid("plan already has state")
    if manifest.schema_version != 1:
        raise _invalid("unsupported manifest schema_version")
    if plan.request != request:
        raise _invalid("generation provenance request mismatch")
    try:
        plan_root = plan.repository_root.resolve(strict=False)
        manifest_root = manifest.repository_root.resolve(strict=False)
        roots_match = plan_root == manifest_root
    except OSError:
        raise _invalid("generation provenance roots cannot be resolved") from None
    if not roots_match:
        raise _invalid("generation provenance repository root mismatch")
    if request.profile not in manifest.profiles:
        raise _invalid("generation provenance contains an unknown profile")
    if any(pack not in manifest.packs for pack in request.packs):
        raise _invalid("generation provenance contains an unknown pack")
    if request.license not in manifest.licenses:
        raise _invalid("generation provenance contains an unknown license")
    commit = _hex(template_source_commit, 40, "template source commit")
    license_files = tuple(
        item for item in plan.files if item.output_path.as_posix().casefold() == "license"
    )
    if len(license_files) != 1:
        raise _invalid("render plan must contain exactly one LICENSE")
    expected_license = select_license(manifest, request).as_planned_file()
    if license_files[0] != expected_license:
        raise _invalid("render plan LICENSE does not match the canonical selection")
    files = _state_files(plan)
    manifest_sha256 = _verify_provenance_file(
        manifest, manifest.path, manifest.manifest_sha256, "template manifest"
    )
    action_lock_sha256 = _verify_provenance_file(
        manifest, manifest.action_lock, manifest.action_lock_sha256, "action lock"
    )
    requested_inputs: object = _default_inputs(request) if inputs is None else inputs
    normalized_inputs = _normalize_json(requested_inputs, "inputs")
    if not isinstance(normalized_inputs, Mapping):
        raise _invalid("inputs must be an object")
    state = GenerationState(
        schema_version=manifest.schema_version,
        template_source_commit=commit,
        template_manifest_sha256=manifest_sha256,
        action_lock_sha256=action_lock_sha256,
        profile=request.profile,
        packs=tuple(request.packs),
        license=request.license,
        inputs=cast(Mapping[str, object], normalized_inputs),
        files=files,
        tree_sha256=plan.tree_sha256,
    )
    encoded = state.to_bytes()
    return PlannedState(rendered_bytes=encoded, sha256=_sha256(encoded))


def attach_state(
    plan: RenderPlan,
    state: PlannedState,
    *,
    manifest: TemplateManifest,
    request: GenerationRequest,
    template_source_commit: str,
    inputs: Mapping[str, object] | Mapping[object, object] | None = None,
) -> RenderPlan:
    if plan.state is not None:
        raise _invalid("plan already has state")
    if _sha256(state.rendered_bytes) != _hex(state.sha256, 64, "state sha256"):
        raise _invalid("state payload hash mismatch")
    expected_files = _state_files(plan)
    parsed = parse_state(state.rendered_bytes)
    if parsed.files != expected_files:
        raise _invalid("state files do not match the render plan")
    if parsed.tree_sha256 != plan.tree_sha256:
        raise _invalid("state tree does not match the render plan")
    expected = build_state(
        plan,
        manifest,
        request,
        template_source_commit=template_source_commit,
        inputs=inputs,
    )
    if state != expected:
        raise _invalid("state provenance does not match generation inputs")
    return replace(plan, state=state)


def _reject_constant(value: str) -> None:
    raise _invalid(f"state contains a non-finite number: {value}")


def _parse_file(value: object, index: int) -> StateFile:
    if not isinstance(value, dict):
        raise _invalid(f"files[{index}] must be an object")
    item = cast(dict[str, object], value)
    _exact_keys(item, _FILE_KEYS, f"files[{index}]")
    raw_path = _string(item["path"], f"files[{index}].path")
    try:
        path = normalize_output_path(raw_path)
    except PathSafetyError:
        raise _invalid(f"files[{index}].path is unsafe") from None
    path_casefold = path.as_posix().casefold()
    state_casefold = _STATE_PATH.as_posix().casefold()
    if path.as_posix() != raw_path:
        raise _invalid(f"files[{index}].path is not canonical")
    if (
        path_casefold == state_casefold
        or path_casefold.startswith(f"{state_casefold}/")
        or state_casefold.startswith(f"{path_casefold}/")
    ):
        raise _invalid(f"files[{index}].path collides with the reserved state path")
    mode = _integer(item["mode"], f"files[{index}].mode")
    if mode not in {0o644, 0o755}:
        raise _invalid(f"files[{index}].mode is not canonical")
    return StateFile(
        path=path,
        mode=mode,
        sha256=_hex(item["sha256"], 64, f"files[{index}].sha256"),
    )


def parse_state(data: bytes) -> GenerationState:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _invalid("state is not UTF-8") from None
    if b"\r" in data or not data.endswith(b"\n") or data.endswith(b"\n\n"):
        raise _invalid("state has non-canonical newlines")
    try:
        raw = json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as error:
        raise _invalid(
            f"state is invalid JSON at line {error.lineno} column {error.colno}"
        ) from None
    if not isinstance(raw, dict):
        raise _invalid("state must be an object")
    payload = cast(dict[str, object], raw)
    _exact_keys(payload, _TOP_LEVEL_KEYS, "state")
    schema_version = _integer(payload["schema_version"], "schema_version")
    if schema_version != 1:
        raise _invalid("unsupported state schema_version")
    raw_packs = payload["packs"]
    if not isinstance(raw_packs, list):
        raise _invalid("packs must be an array of strings")
    pack_values = cast(list[object], raw_packs)
    if any(not isinstance(item, str) for item in pack_values):
        raise _invalid("packs must be an array of strings")
    packs = tuple(cast(list[str], pack_values))
    if len(set(packs)) != len(packs):
        raise _invalid("packs contains duplicates")
    raw_inputs = payload["inputs"]
    if not isinstance(raw_inputs, dict):
        raise _invalid("inputs must be an object")
    input_values = cast(dict[object, object], raw_inputs)
    normalized_inputs = _normalize_json(input_values, "inputs")
    if not isinstance(normalized_inputs, Mapping):
        raise _invalid("inputs must be an object")
    raw_files = payload["files"]
    if not isinstance(raw_files, list):
        raise _invalid("files must be an array")
    file_values = cast(list[object], raw_files)
    files = tuple(_parse_file(item, index) for index, item in enumerate(file_values))
    paths = [item.path.as_posix() for item in files]
    if paths != sorted(paths) or len(paths) != len(set(path.casefold() for path in paths)):
        raise _invalid("files must have unique strictly sorted paths")
    for index, path in enumerate(paths):
        casefold = path.casefold()
        if any(
            casefold.startswith(f"{prior.casefold()}/")
            or prior.casefold().startswith(f"{casefold}/")
            for prior in paths[:index]
        ):
            raise _invalid("files contains a file-directory collision")
    tree_sha256 = _hex(payload["tree_sha256"], 64, "tree_sha256")
    if _tree_sha256(files) != tree_sha256:
        raise _invalid("state tree digest does not match files")
    state = GenerationState(
        schema_version=schema_version,
        template_source_commit=_hex(
            payload["template_source_commit"], 40, "template_source_commit"
        ),
        template_manifest_sha256=_hex(
            payload["template_manifest_sha256"], 64, "template_manifest_sha256"
        ),
        action_lock_sha256=_hex(payload["action_lock_sha256"], 64, "action_lock_sha256"),
        profile=_string(payload["profile"], "profile"),
        packs=packs,
        license=_string(payload["license"], "license"),
        inputs=cast(Mapping[str, object], normalized_inputs),
        files=files,
        tree_sha256=tree_sha256,
    )
    if state.to_bytes() != data:
        raise _invalid("state bytes are not canonical JSON")
    return state


def verify_generated_state(target: Path) -> GenerationState:
    try:
        safe_target = ensure_within(target, target)
        target_metadata = safe_target.lstat()
        if _is_link_or_reparse(target_metadata) or not stat.S_ISDIR(target_metadata.st_mode):
            raise _invalid("generated target is not a directory")
    except PathSafetyError:
        raise _invalid("generated target has a link or reparse ancestor") from None
    except OSError:
        raise _invalid("generated target cannot be inspected") from None

    discovered: dict[str, tuple[PurePosixPath, bytes, os.stat_result]] = {}
    pending: list[tuple[Path, tuple[int, int, int] | None]] = [
        (safe_target, _directory_identity(target_metadata))
    ]
    try:
        while pending:
            directory, expected_identity = pending.pop()
            before = directory.lstat()
            if _is_link_or_reparse(before) or not stat.S_ISDIR(before.st_mode):
                raise _invalid("generated target contains a link or reparse point")
            if expected_identity is not None and _directory_identity(before) != expected_identity:
                raise _invalid("generated directory identity changed before traversal")
            try:
                with os.scandir(directory) as entries:
                    child_names = sorted(entry.name for entry in entries)
            except OSError:
                raise _invalid("generated directory traversal failed") from None
            for name in child_names:
                candidate = directory / name
                metadata = candidate.lstat()
                if _is_link_or_reparse(metadata):
                    raise _invalid("generated file is not a regular non-link file")
                if stat.S_ISDIR(metadata.st_mode):
                    pending.append((candidate, _directory_identity(metadata)))
                    continue
                if not stat.S_ISREG(metadata.st_mode):
                    raise _invalid("generated target contains a non-regular file")
                payload, opened = _read_regular(candidate, "generated file")
                relative = candidate.relative_to(safe_target).as_posix()
                normalized = normalize_output_path(relative)
                key = normalized.as_posix()
                if key in discovered:
                    raise _invalid("generated target contains duplicate paths")
                discovered[key] = (normalized, payload, opened)
            after = directory.lstat()
            if _directory_identity(before) != _directory_identity(after):
                raise _invalid("generated directory identity changed during traversal")
    except StateError:
        raise
    except (OSError, PathSafetyError, ValueError):
        raise _invalid("generated target cannot be safely verified") from None

    state_key = _STATE_PATH.as_posix()
    state_entry = discovered.pop(state_key, None)
    if state_entry is None:
        raise _invalid("generated state is missing")
    state = parse_state(state_entry[1])
    expected = {item.path.as_posix(): item for item in state.files}
    actual: dict[str, StateFile] = {}
    for key, (normalized, payload, opened) in discovered.items():
        expected_item = expected.get(key)
        mode = (
            expected_item.mode
            if os.name == "nt" and expected_item is not None
            else (0o755 if stat.S_IMODE(opened.st_mode) & 0o111 else 0o644)
        )
        actual[key] = StateFile(path=normalized, mode=mode, sha256=_sha256(payload))
    actual_files = tuple(actual[path] for path in sorted(actual))
    if actual_files != state.files:
        expected_paths = set(expected)
        actual_paths = set(actual)
        if expected_paths != actual_paths:
            raise _invalid("generated file set does not match state")
        if any(actual[path].mode != expected[path].mode for path in expected):
            raise _invalid("generated file mode does not match state")
        raise _invalid("generated file digest does not match state")
    if _tree_sha256(actual_files) != state.tree_sha256:
        raise _invalid("generated tree digest does not match state")
    return state
