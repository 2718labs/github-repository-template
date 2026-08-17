"""Deterministic, transport-agnostic GitHub operation plans."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import cast
from urllib.parse import unquote

_PLAN_KEYS = frozenset(
    {
        "schema_version",
        "target",
        "source_commit",
        "desired_state_sha256",
        "operations",
        "plan_sha256",
    }
)
_OPERATION_KEYS = frozenset({"kind", "resource", "method", "path", "before_sha256", "body"})
_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_TARGET = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,99})\Z")
_KIND = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+\Z")
_TOKEN = re.compile(r"(?i)(?:github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]+|bearer\s+\S+)")
_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)(?:^|[/?&#;,(\s])"
    r"(?:authorization|proxy[-_]?authorization|token|access[-_]?token|api[-_]?key|"
    r"password|secret|client[-_]?secret|private[-_]?key|credential|cookie|set[-_]?cookie)"
    r"\s*(?:=|:)\s*\S+"
)
_PRIVATE_PATH = re.compile(r"""(?i)(?:[A-Z]:[\\/]|\\\\|(?:\A|[\s"'=,(])/(?!/))""")
_TRAVERSAL = re.compile(r"(?:^|[\\/])\.\.(?:[\\/]|\Z)")
_DOUBLE_SLASH_BOUNDARIES = frozenset("\"'=,(")
_SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "token",
        "access_token",
        "api_key",
        "password",
        "secret",
        "client_secret",
        "private_key",
        "credential",
        "cookie",
        "set_cookie",
    }
)
_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_KIND_ORDER = {"update": 0, "patch": 0, "create": 1, "delete": 2}
_KIND_METHOD = {"update": "PATCH", "create": "POST", "delete": "DELETE"}
_MAX_DEPTH = 32
_MAX_NODES = 16_384
_MAX_STRING = 4096
_MAX_BODY_BYTES = 65_536
_MAX_OPERATIONS = 512
_MAX_CANONICAL_BYTES = 1_048_576


class PlanError(ValueError):
    """Stable validation failure for an operation plan."""

    def __init__(self, message: str) -> None:
        super().__init__(f"PLAN_INVALID: {message}")


class PublicTextError(ValueError):
    """Non-leaking reason returned by the shared public-text boundary."""


class _DuplicateKeyError(ValueError):
    pass


JsonScalar = str | int | float | bool | None
FrozenJson = JsonScalar | tuple["FrozenJson", ...] | Mapping[str, "FrozenJson"]


def _exact_keys(value: Mapping[str, object], expected: frozenset[str], label: str) -> None:
    unknown = sorted(set(value).difference(expected))
    missing = sorted(expected.difference(value))
    if unknown:
        raise PlanError(f"{label} has unknown keys: {', '.join(unknown)}")
    if missing:
        raise PlanError(f"{label} is missing keys: {', '.join(missing)}")


def _strict_text(value: object, label: str, *, limit: int = _MAX_STRING) -> str:
    if not isinstance(value, str) or not value or len(value) > limit:
        raise PlanError(f"{label} must be a bounded non-empty string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise PlanError(f"{label} is not strict UTF-8") from None
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise PlanError(f"{label} contains a control character")
    return value


def validate_public_text(
    value: str,
    *,
    sensitive_key: bool = False,
    allow_repository_path: bool = False,
) -> None:
    """Reject secrets, private paths, and traversal before public serialization."""
    candidates = [value]
    decoded = value
    for _ in range(4):
        try:
            next_value = unquote(decoded, encoding="utf-8", errors="strict")
        except UnicodeDecodeError:
            raise PublicTextError("contains non-canonical percent encoding") from None
        if next_value == decoded:
            break
        candidates.append(next_value)
        decoded = next_value
    else:
        try:
            still_decoded = unquote(decoded, encoding="utf-8", errors="strict")
        except UnicodeDecodeError:
            raise PublicTextError("contains non-canonical percent encoding") from None
        if still_decoded != decoded:
            raise PublicTextError("contains excessive percent encoding")
    for candidate in candidates:
        if _TOKEN.search(candidate) or _SENSITIVE_ASSIGNMENT.search(candidate):
            raise PublicTextError("contains sensitive material")
        search_from = 0
        while (double_slash := candidate.find("//", search_from)) >= 0:
            if double_slash == 0:
                raise PublicTextError("contains a private path")
            preceding = candidate[double_slash - 1]
            if preceding.isspace() or preceding in _DOUBLE_SLASH_BOUNDARIES:
                raise PublicTextError("contains a private path")
            search_from = double_slash + 2
        private_path = _PRIVATE_PATH.search(candidate)
        if private_path is not None:
            allowed_path = (
                allow_repository_path
                and private_path.start() == 0
                and candidate.startswith("/repos/")
            )
            if not allowed_path:
                raise PublicTextError("contains a private path")
        if _TRAVERSAL.search(candidate):
            raise PublicTextError("contains traversal")
        if sensitive_key:
            normalized_key = re.sub(r"[^a-z0-9]+", "_", candidate.casefold()).strip("_")
            if normalized_key in _SENSITIVE_KEYS:
                raise PublicTextError("contains a sensitive key")


def _reject_sensitive_text(
    value: str,
    label: str,
    *,
    sensitive_key: bool = False,
    allow_repository_path: bool = False,
) -> None:
    try:
        validate_public_text(
            value,
            sensitive_key=sensitive_key,
            allow_repository_path=allow_repository_path,
        )
    except PublicTextError as error:
        raise PlanError(f"{label} {error}") from None


def _hex(value: object, length: int, label: str) -> str:
    pattern = _HEX40 if length == 40 else _HEX64
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise PlanError(f"{label} must be lowercase {length}-hex")
    return value


def _normalize_json(value: object, label: str) -> object:
    """Validate and copy bounded JSON iteratively before any serializer sees it."""
    holder: list[object] = [None]
    pending: list[tuple[object, int, list[object] | dict[str, object], int | str]] = [
        (value, 0, holder, 0)
    ]
    seen_containers: set[int] = set()
    nodes = 0
    while pending:
        item, depth, parent, slot = pending.pop()
        nodes += 1
        if nodes > _MAX_NODES:
            raise PlanError(f"{label} exceeds the JSON node limit")
        if depth > _MAX_DEPTH:
            raise PlanError(f"{label} exceeds the JSON depth limit")
        normalized: object
        if item is None or type(item) is bool:
            normalized = item
        elif type(item) is int:
            integer = item
            if integer < -(2**63) or integer > 2**63 - 1:
                raise PlanError(f"{label} contains an out-of-range integer")
            normalized = integer
        elif type(item) is float:
            number = item
            if not math.isfinite(number):
                raise PlanError(f"{label} contains a non-finite number")
            normalized = number
        elif isinstance(item, str):
            normalized = _strict_text(item, label)
        elif type(item) is list:
            source_list = cast(list[object], item)
            identity = id(source_list)
            if identity in seen_containers:
                raise PlanError(f"{label} contains a cyclic or aliased JSON value")
            seen_containers.add(identity)
            normalized_list: list[object] = [None] * len(source_list)
            normalized = normalized_list
            for index in range(len(source_list) - 1, -1, -1):
                pending.append((source_list[index], depth + 1, normalized_list, index))
        elif type(item) is dict:
            source_mapping = cast(dict[object, object], item)
            identity = id(source_mapping)
            if identity in seen_containers:
                raise PlanError(f"{label} contains a cyclic or aliased JSON value")
            seen_containers.add(identity)
            normalized_mapping: dict[str, object] = {}
            normalized = normalized_mapping
            entries: list[tuple[str, object]] = []
            folded_keys: set[str] = set()
            for key, child in source_mapping.items():
                if not isinstance(key, str):
                    raise PlanError(f"{label} contains a non-string JSON key")
                canonical_key = _strict_text(key, f"{label} key")
                folded_key = canonical_key.casefold()
                if folded_key in folded_keys:
                    raise PlanError(f"{label} contains a case-insensitive JSON key collision")
                folded_keys.add(folded_key)
                entries.append((canonical_key, child))
            for key, child in reversed(entries):
                pending.append((child, depth + 1, normalized_mapping, key))
        else:
            raise PlanError(f"{label} contains a non-JSON value")
        if isinstance(parent, list):
            assert isinstance(slot, int)
            parent[slot] = normalized
        else:
            assert isinstance(slot, str)
            parent[slot] = normalized
    return holder[0]


def _freeze_json(value: object) -> FrozenJson:
    if isinstance(value, dict):
        mapping = cast(dict[str, object], value)
        return MappingProxyType({key: _freeze_json(item) for key, item in mapping.items()})
    if isinstance(value, list):
        return tuple(_freeze_json(item) for item in cast(list[object], value))
    return cast(JsonScalar, value)


def _thaw_json(value: FrozenJson) -> object:
    if isinstance(value, Mapping):
        return {key: _thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_json(item) for item in value]
    return value


def _canonical_bytes(value: object) -> bytes:
    normalized = _normalize_json(value, "canonical payload")
    try:
        encoded = (
            json.dumps(
                normalized,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
            + b"\n"
        )
    except (UnicodeEncodeError, ValueError, RecursionError):
        raise PlanError("canonical payload is not JSON-safe") from None
    if len(encoded) > _MAX_CANONICAL_BYTES:
        raise PlanError("canonical payload exceeds the byte limit")
    return encoded


def _reject_sensitive_body(value: object) -> None:
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            mapping = cast(dict[str, object], item)
            for key, child in mapping.items():
                _reject_sensitive_text(key, "operation body", sensitive_key=True)
                pending.append(child)
        elif isinstance(item, list):
            pending.extend(cast(list[object], item))
        elif isinstance(item, str):
            _reject_sensitive_text(item, "operation body")


@dataclass(frozen=True)
class Operation:
    """One normalized mutation with an exact remote precondition."""

    kind: str
    resource: str
    method: str
    path: str
    before_sha256: str | None
    body: Mapping[str, FrozenJson]

    def to_payload(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "resource": self.resource,
            "method": self.method,
            "path": self.path,
            "before_sha256": self.before_sha256,
            "body": _thaw_json(self.body),
        }


@dataclass(frozen=True)
class OperationPlan:
    """One immutable plan bound to source, target, desired state, and hash."""

    schema_version: int
    target: str
    source_commit: str
    desired_state_sha256: str
    operations: tuple[Operation, ...]
    plan_sha256: str

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "target": self.target,
            "source_commit": self.source_commit,
            "desired_state_sha256": self.desired_state_sha256,
            "operations": [operation.to_payload() for operation in self.operations],
            "plan_sha256": self.plan_sha256,
        }

    def to_bytes(self) -> bytes:
        return _canonical_bytes(self.to_payload())


def desired_state_sha256(value: object) -> str:
    """Hash one bounded desired-state value using canonical JSON plus one LF."""
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _target(value: object) -> str:
    target = _strict_text(value, "plan target", limit=140)
    if _TARGET.fullmatch(target) is None or target.endswith(".git"):
        raise PlanError("plan target must be a canonical OWNER/REPOSITORY")
    return target


def _operation(value: object, target: str, index: int) -> Operation:
    if not isinstance(value, Mapping):
        raise PlanError(f"operations[{index}] must be an object")
    raw = cast(Mapping[str, object], value)
    _exact_keys(raw, _OPERATION_KEYS, f"operations[{index}]")
    kind = _strict_text(raw["kind"], f"operations[{index}].kind", limit=64)
    if _KIND.fullmatch(kind) is None:
        raise PlanError(f"operations[{index}].kind is not canonical")
    resource = _strict_text(raw["resource"], f"operations[{index}].resource", limit=256)
    _reject_sensitive_text(resource, f"operations[{index}].resource")
    method = _strict_text(raw["method"], f"operations[{index}].method", limit=8)
    if method not in _METHODS:
        raise PlanError(f"operations[{index}].method is not an allowed mutation method")
    kind_action = kind.rsplit(".", 1)[-1]
    expected_method = _KIND_METHOD.get(kind_action)
    if expected_method is not None and method != expected_method:
        raise PlanError(f"operations[{index}] kind/method pairing is not canonical")
    path = _strict_text(raw["path"], f"operations[{index}].path", limit=2048)
    if not path.isascii() or any(character.isspace() for character in path):
        raise PlanError(f"operations[{index}].path is not canonical")
    if "?" in path or "#" in path:
        raise PlanError(f"operations[{index}].path must not contain a query or fragment")
    if not path.startswith(f"/repos/{target}/"):
        raise PlanError(f"operations[{index}].path does not match the exact target")
    if (
        re.search(r"%(?![0-9A-F]{2})", path) is not None
        or re.search(r"%(?:0[0-9A-F]|1[0-9A-F]|23|2E|2F|3F|5C|7F)", path) is not None
    ):
        raise PlanError(f"operations[{index}].path has non-canonical percent encoding")
    _reject_sensitive_text(path, f"operations[{index}].path", allow_repository_path=True)
    if "\\" in path or "//" in path or any(part in {".", ".."} for part in path.split("/")):
        raise PlanError(f"operations[{index}].path is not canonical")
    before = raw["before_sha256"]
    before_sha256 = None if before is None else _hex(before, 64, f"operations[{index}].before")
    body = _normalize_json(raw["body"], f"operations[{index}].body")
    if not isinstance(body, dict):
        raise PlanError(f"operations[{index}].body must be a JSON object")
    body_mapping = cast(dict[str, object], body)
    _reject_sensitive_body(body_mapping)
    if len(_canonical_bytes(body_mapping)) > _MAX_BODY_BYTES:
        raise PlanError(f"operations[{index}].body exceeds the byte limit")
    frozen = _freeze_json(body_mapping)
    if not isinstance(frozen, Mapping):
        raise PlanError(f"operations[{index}].body must be a JSON object")
    return Operation(kind, resource, method, path, before_sha256, frozen)


def _validate_operations(values: Sequence[object], target: str) -> tuple[Operation, ...]:
    if len(values) > _MAX_OPERATIONS:
        raise PlanError("operations exceeds the operation limit")
    operations = tuple(_operation(value, target, index) for index, value in enumerate(values))
    sorted_operations = tuple(
        sorted(
            operations,
            key=lambda item: (
                _KIND_ORDER.get(item.kind.rsplit(".", 1)[-1], 1),
                item.kind,
                item.resource.casefold(),
                item.resource,
                item.method,
                item.path,
            ),
        )
    )
    exact_resources: set[str] = set()
    folded_resources: set[str] = set()
    paths: set[str] = set()
    for item in sorted_operations:
        if item.resource in exact_resources:
            raise PlanError(f"operations contains a duplicate resource: {item.resource}")
        folded = item.resource.casefold()
        if folded in folded_resources:
            raise PlanError(
                f"operations contains a case-insensitive resource collision: {item.resource}"
            )
        path = item.path.casefold()
        if path in paths:
            raise PlanError(f"operations contains a path collision: {item.path}")
        exact_resources.add(item.resource)
        folded_resources.add(folded)
        paths.add(path)
    return sorted_operations


def _plan_hash_payload(
    target: str,
    source_commit: str,
    desired_digest: str,
    operations: tuple[Operation, ...],
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "target": target,
        "source_commit": source_commit,
        "desired_state_sha256": desired_digest,
        "operations": [operation.to_payload() for operation in operations],
    }


def build_plan(
    target: str,
    source_commit: str,
    desired_state: object,
    operations: object,
) -> OperationPlan:
    """Normalize inputs and return one byte-stable hash-bound operation plan."""
    canonical_target = _target(target)
    commit = _hex(source_commit, 40, "source_commit")
    if isinstance(operations, (str, bytes)) or not isinstance(operations, Sequence):
        raise PlanError("operations must be an array")
    normalized_operations = _validate_operations(
        cast(Sequence[object], operations), canonical_target
    )
    desired_digest = desired_state_sha256(desired_state)
    hash_payload = _plan_hash_payload(
        canonical_target, commit, desired_digest, normalized_operations
    )
    digest = hashlib.sha256(_canonical_bytes(hash_payload)).hexdigest()
    return OperationPlan(1, canonical_target, commit, desired_digest, normalized_operations, digest)


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError
        result[key] = value
    return result


def _decode_object(data: bytes, label: str) -> dict[str, object]:
    if len(data) > _MAX_CANONICAL_BYTES:
        raise PlanError(f"{label} exceeds the byte limit")
    if data.startswith(b"\xef\xbb\xbf"):
        raise PlanError(f"{label} is not strict UTF-8")
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        raise PlanError(f"{label} is not strict UTF-8") from None
    if b"\r" in data or not data.endswith(b"\n") or data.endswith(b"\n\n"):
        raise PlanError(f"{label} has non-canonical newline bytes")
    try:
        value = json.loads(
            decoded,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=lambda constant: (_ for _ in ()).throw(ValueError(constant)),
        )
    except _DuplicateKeyError:
        raise PlanError(f"{label} contains a duplicate exact key") from None
    except (json.JSONDecodeError, ValueError, RecursionError):
        raise PlanError(f"{label} is invalid JSON") from None
    if not isinstance(value, dict):
        raise PlanError(f"{label} must be an object")
    return cast(dict[str, object], value)


def parse_plan(data: object) -> OperationPlan:
    """Parse exact canonical plan bytes and revalidate the embedded hash."""
    if not isinstance(data, bytes):
        raise PlanError("plan input must be bytes")
    payload = _decode_object(data, "plan")
    _exact_keys(payload, _PLAN_KEYS, "plan")
    if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
        raise PlanError("unsupported plan schema_version")
    target = _target(payload["target"])
    commit = _hex(payload["source_commit"], 40, "source_commit")
    desired_digest = _hex(payload["desired_state_sha256"], 64, "desired_state_sha256")
    raw_operations = payload["operations"]
    if not isinstance(raw_operations, list):
        raise PlanError("operations must be an array")
    original = tuple(
        _operation(value, target, index)
        for index, value in enumerate(cast(list[object], raw_operations))
    )
    operations = _validate_operations(cast(list[object], raw_operations), target)
    if original != operations:
        raise PlanError("operations are not in canonical stable order")
    supplied_hash = _hex(payload["plan_sha256"], 64, "plan_sha256")
    expected_hash = hashlib.sha256(
        _canonical_bytes(_plan_hash_payload(target, commit, desired_digest, operations))
    ).hexdigest()
    if supplied_hash != expected_hash:
        raise PlanError("embedded plan hash mismatch")
    plan = OperationPlan(1, target, commit, desired_digest, operations, supplied_hash)
    if plan.to_bytes() != data:
        raise PlanError("plan bytes are not canonical JSON")
    return plan


def validate_plan_for_apply(
    plan: OperationPlan,
    *,
    expected_plan_sha256: str,
    target: str,
    source_commit: str,
    desired_state: object,
    observed_before: object,
) -> tuple[Operation, ...]:
    """Reject every plan/binding/precondition drift before returning executable operations."""
    canonical = parse_plan(plan.to_bytes())
    if canonical != plan:
        raise PlanError("plan object drift detected")
    if expected_plan_sha256 != plan.plan_sha256:
        raise PlanError("expected plan hash mismatch")
    if _target(target) != plan.target:
        raise PlanError("plan target drift detected")
    if _hex(source_commit, 40, "source_commit") != plan.source_commit:
        raise PlanError("plan source commit drift detected")
    if desired_state_sha256(desired_state) != plan.desired_state_sha256:
        raise PlanError("plan desired-state drift detected")
    if not isinstance(observed_before, Mapping):
        raise PlanError("observed preconditions must be an object")
    observed_mapping = cast(Mapping[str, str | None], observed_before)
    expected_resources = {operation.resource for operation in plan.operations}
    if set(observed_mapping) != expected_resources:
        raise PlanError("observed precondition resource mismatch")
    folded: set[str] = set()
    for resource, observed in observed_mapping.items():
        canonical_resource = _strict_text(resource, "observed resource", limit=256)
        if canonical_resource.casefold() in folded:
            raise PlanError("observed resources contain a case-insensitive collision")
        folded.add(canonical_resource.casefold())
        if observed is not None:
            _hex(observed, 64, f"observed precondition for {canonical_resource}")
    for operation in plan.operations:
        if observed_mapping[operation.resource] != operation.before_sha256:
            raise PlanError(f"remote precondition drift detected for {operation.resource}")
    return plan.operations
