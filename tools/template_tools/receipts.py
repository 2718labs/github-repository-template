"""Bounded, redacted receipts for hash-bound GitHub operation plans."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from template_tools.plans import (
    OperationPlan,
    PlanError,
    PublicTextError,
    parse_plan,
    validate_public_text,
)

_RECEIPT_KEYS = frozenset(
    {
        "schema_version",
        "target",
        "source_commit",
        "plan_sha256",
        "started_at",
        "finished_at",
        "actor",
        "operations",
        "verification",
        "status",
    }
)
_OUTCOME_KEYS = frozenset({"kind", "resource", "status", "error_code"})
_VERIFICATION_KEYS = frozenset(
    {"status", "desired_state_sha256", "observed_state_sha256", "error_code"}
)
_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_TARGET = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,99})\Z")
_ACTOR = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_.\[\]-]{0,63})\Z")
_ERROR_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,63}\Z")
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
_OUTCOME_STATUSES = frozenset({"applied", "already_satisfied", "failed", "not_attempted"})
_VERIFICATION_STATUSES = frozenset({"verified", "mismatch", "not_run"})
_RECEIPT_STATUSES = frozenset({"succeeded", "partial", "failed"})
_MAX_OPERATIONS = 512
_MAX_RECEIPT_BYTES = 1_048_576


class ReceiptError(ValueError):
    """Stable validation failure for an operation receipt."""

    def __init__(self, message: str) -> None:
        super().__init__(f"RECEIPT_INVALID: {message}")


class _DuplicateKeyError(ValueError):
    pass


def _exact_keys(value: Mapping[str, object], expected: frozenset[str], label: str) -> None:
    unknown = sorted(set(value).difference(expected))
    missing = sorted(expected.difference(value))
    if unknown:
        raise ReceiptError(f"{label} has unknown keys: {', '.join(unknown)}")
    if missing:
        raise ReceiptError(f"{label} is missing keys: {', '.join(missing)}")


def _text(value: object, label: str, *, limit: int = 256) -> str:
    if not isinstance(value, str) or not value or len(value) > limit:
        raise ReceiptError(f"{label} must be a bounded non-empty string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ReceiptError(f"{label} is not strict UTF-8") from None
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ReceiptError(f"{label} contains a control character")
    return value


def _public_text(value: object, label: str, *, limit: int = 256) -> str:
    text = _text(value, label, limit=limit)
    try:
        validate_public_text(text)
    except PublicTextError as error:
        raise ReceiptError(f"{label} {error}") from None
    return text


def _hex(value: object, length: int, label: str) -> str:
    pattern = _HEX40 if length == 40 else _HEX64
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise ReceiptError(f"{label} must be lowercase {length}-hex")
    return value


def _timestamp(value: object, label: str) -> tuple[str, datetime]:
    text = _text(value, label, limit=20)
    if _TIMESTAMP.fullmatch(text) is None:
        raise ReceiptError(f"{label} must be a canonical UTC timestamp")
    try:
        parsed = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise ReceiptError(f"{label} must be a valid UTC timestamp") from None
    return text, parsed


def _error_code(value: object, label: str, *, required: bool) -> str | None:
    if value is None:
        if required:
            raise ReceiptError(f"{label} is required")
        return None
    if not isinstance(value, str) or _ERROR_CODE.fullmatch(value) is None:
        raise ReceiptError(f"{label} must be a bounded stable error_code")
    _public_text(value, label, limit=64)
    if not required:
        raise ReceiptError(f"{label} must be null for a successful result")
    return value


def _canonical_bytes(payload: Mapping[str, object]) -> bytes:
    try:
        encoded = (
            json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
            + b"\n"
        )
    except (UnicodeEncodeError, ValueError, RecursionError):
        raise ReceiptError("receipt payload is not canonical JSON") from None
    if len(encoded) > _MAX_RECEIPT_BYTES:
        raise ReceiptError("receipt exceeds the byte limit")
    return encoded


@dataclass(frozen=True)
class OperationOutcome:
    """One redacted operation result; it intentionally contains no path or body."""

    kind: str
    resource: str
    status: str
    error_code: str | None

    def to_payload(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "resource": self.resource,
            "status": self.status,
            "error_code": self.error_code,
        }


@dataclass(frozen=True)
class VerificationResult:
    """Bounded evidence from an independent final-state read."""

    status: str
    desired_state_sha256: str
    observed_state_sha256: str | None
    error_code: str | None

    def to_payload(self) -> dict[str, object]:
        return {
            "status": self.status,
            "desired_state_sha256": self.desired_state_sha256,
            "observed_state_sha256": self.observed_state_sha256,
            "error_code": self.error_code,
        }


@dataclass(frozen=True)
class OperationReceipt:
    """A canonical plan-bound receipt with caller-injected identity and time."""

    schema_version: int
    target: str
    source_commit: str
    plan_sha256: str
    started_at: str
    finished_at: str
    actor: str
    operations: tuple[OperationOutcome, ...]
    verification: VerificationResult
    status: str

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "target": self.target,
            "source_commit": self.source_commit,
            "plan_sha256": self.plan_sha256,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "actor": self.actor,
            "operations": [operation.to_payload() for operation in self.operations],
            "verification": self.verification.to_payload(),
            "status": self.status,
        }

    def to_bytes(self) -> bytes:
        return _canonical_bytes(self.to_payload())


def _outcome(value: object, index: int) -> OperationOutcome:
    if not isinstance(value, Mapping):
        raise ReceiptError(f"operations[{index}] must be an object")
    raw = cast(Mapping[str, object], value)
    _exact_keys(raw, _OUTCOME_KEYS, f"operations[{index}]")
    kind = _public_text(raw["kind"], f"operations[{index}].kind", limit=64)
    resource = _public_text(raw["resource"], f"operations[{index}].resource")
    status = _text(raw["status"], f"operations[{index}].status", limit=32)
    if status not in _OUTCOME_STATUSES:
        raise ReceiptError(f"operations[{index}].status is unsupported")
    error = _error_code(
        raw["error_code"],
        f"operations[{index}].error_code",
        required=status in {"failed", "not_attempted"},
    )
    return OperationOutcome(kind, resource, status, error)


def _verification(value: object) -> VerificationResult:
    if not isinstance(value, Mapping):
        raise ReceiptError("verification must be an object")
    raw = cast(Mapping[str, object], value)
    _exact_keys(raw, _VERIFICATION_KEYS, "verification")
    status = _text(raw["status"], "verification.status", limit=16)
    if status not in _VERIFICATION_STATUSES:
        raise ReceiptError("verification.status is unsupported")
    desired = _hex(raw["desired_state_sha256"], 64, "verification.desired_state_sha256")
    observed_value = raw["observed_state_sha256"]
    observed = (
        None
        if observed_value is None
        else _hex(observed_value, 64, "verification.observed_state_sha256")
    )
    error = _error_code(
        raw["error_code"],
        "verification.error_code",
        required=status != "verified",
    )
    if status == "verified":
        if observed != desired:
            raise ReceiptError("verified final state does not match desired state")
    elif status == "mismatch":
        if observed is None or observed == desired:
            raise ReceiptError("mismatch verification requires a distinct observed state")
    elif observed is not None:
        raise ReceiptError("not_run verification cannot contain an observed state")
    return VerificationResult(status, desired, observed, error)


def _derived_status(
    operations: tuple[OperationOutcome, ...], verification: VerificationResult
) -> str:
    progressed = any(item.status in {"applied", "already_satisfied"} for item in operations)
    interrupted = any(item.status in {"failed", "not_attempted"} for item in operations)
    if interrupted:
        return "partial" if progressed else "failed"
    return "succeeded" if verification.status == "verified" else "failed"


def build_receipt(
    plan: OperationPlan,
    *,
    started_at: str,
    finished_at: str,
    actor: str,
    operations: object,
    verification: Mapping[str, object],
) -> OperationReceipt:
    """Build a truthful receipt without reading ambient time, actor, or credentials."""
    if type(plan) is not OperationPlan:
        raise ReceiptError("bound plan is invalid")
    try:
        canonical_plan = parse_plan(plan.to_bytes())
    except (PlanError, AttributeError, TypeError, RecursionError):
        raise ReceiptError("bound plan is invalid") from None
    if canonical_plan != plan:
        raise ReceiptError("bound plan is invalid")
    started, started_value = _timestamp(started_at, "started_at timestamp")
    finished, finished_value = _timestamp(finished_at, "finished_at timestamp")
    if finished_value <= started_value:
        raise ReceiptError("finished_at must be after started_at")
    canonical_actor = _public_text(actor, "actor", limit=64)
    if _ACTOR.fullmatch(canonical_actor) is None:
        raise ReceiptError("actor is not a bounded canonical identity")
    if isinstance(operations, (str, bytes)) or not isinstance(operations, Sequence):
        raise ReceiptError("operations must be an array")
    operation_values = cast(Sequence[object], operations)
    if len(operation_values) > _MAX_OPERATIONS:
        raise ReceiptError("operations exceeds the operation limit")
    normalized_operations = tuple(
        _outcome(value, index) for index, value in enumerate(operation_values)
    )
    expected_identities = tuple((item.kind, item.resource) for item in canonical_plan.operations)
    actual_identities = tuple((item.kind, item.resource) for item in normalized_operations)
    if actual_identities != expected_identities:
        raise ReceiptError("operation result drift does not match the bound plan")
    final_verification = _verification(verification)
    if final_verification.desired_state_sha256 != canonical_plan.desired_state_sha256:
        raise ReceiptError("verification desired-state drift does not match the bound plan")
    status = _derived_status(normalized_operations, final_verification)
    return OperationReceipt(
        1,
        canonical_plan.target,
        canonical_plan.source_commit,
        canonical_plan.plan_sha256,
        started,
        finished,
        canonical_actor,
        normalized_operations,
        final_verification,
        status,
    )


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError
        result[key] = value
    return result


def _decode(data: bytes) -> dict[str, object]:
    if len(data) > _MAX_RECEIPT_BYTES:
        raise ReceiptError("receipt exceeds the byte limit")
    if data.startswith(b"\xef\xbb\xbf"):
        raise ReceiptError("receipt is not strict UTF-8")
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ReceiptError("receipt is not strict UTF-8") from None
    if b"\r" in data or not data.endswith(b"\n") or data.endswith(b"\n\n"):
        raise ReceiptError("receipt has non-canonical newline bytes")
    try:
        value = json.loads(decoded, object_pairs_hook=_reject_duplicate_keys)
    except _DuplicateKeyError:
        raise ReceiptError("receipt contains a duplicate exact key") from None
    except (json.JSONDecodeError, ValueError, RecursionError):
        raise ReceiptError("receipt is invalid JSON") from None
    if not isinstance(value, dict):
        raise ReceiptError("receipt must be an object")
    return cast(dict[str, object], value)


def parse_receipt(data: object) -> OperationReceipt:
    """Parse and independently validate exact canonical receipt bytes."""
    if not isinstance(data, bytes):
        raise ReceiptError("receipt input must be bytes")
    payload = _decode(data)
    _exact_keys(payload, _RECEIPT_KEYS, "receipt")
    if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
        raise ReceiptError("unsupported receipt schema_version")
    target = _text(payload["target"], "target", limit=140)
    if _TARGET.fullmatch(target) is None or target.endswith(".git"):
        raise ReceiptError("target is not a canonical OWNER/REPOSITORY")
    source_commit = _hex(payload["source_commit"], 40, "source_commit")
    plan_sha256 = _hex(payload["plan_sha256"], 64, "plan_sha256")
    started, started_value = _timestamp(payload["started_at"], "started_at timestamp")
    finished, finished_value = _timestamp(payload["finished_at"], "finished_at timestamp")
    if finished_value <= started_value:
        raise ReceiptError("finished_at must be after started_at")
    actor = _public_text(payload["actor"], "actor", limit=64)
    if _ACTOR.fullmatch(actor) is None:
        raise ReceiptError("actor is not a bounded canonical identity")
    raw_operations = payload["operations"]
    if not isinstance(raw_operations, list):
        raise ReceiptError("operations must be an array")
    operation_values = cast(list[object], raw_operations)
    if len(operation_values) > _MAX_OPERATIONS:
        raise ReceiptError("operations exceeds the operation limit")
    operations = tuple(_outcome(value, index) for index, value in enumerate(operation_values))
    identities = [(item.kind.casefold(), item.resource.casefold()) for item in operations]
    if len(identities) != len(set(identities)):
        raise ReceiptError("receipt operations contain a case-insensitive duplicate")
    verification = _verification(payload["verification"])
    supplied_status = _text(payload["status"], "status", limit=16)
    if supplied_status not in _RECEIPT_STATUSES:
        raise ReceiptError("receipt status is unsupported")
    if supplied_status != _derived_status(operations, verification):
        raise ReceiptError("receipt status is not truthful")
    receipt = OperationReceipt(
        1,
        target,
        source_commit,
        plan_sha256,
        started,
        finished,
        actor,
        operations,
        verification,
        supplied_status,
    )
    if receipt.to_bytes() != data:
        raise ReceiptError("receipt bytes are not canonical JSON")
    return receipt
