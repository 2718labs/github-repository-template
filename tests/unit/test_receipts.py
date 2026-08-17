"""Contract tests for truthful, redacted GitHub operation receipts."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace

import pytest
from template_tools.plans import OperationPlan, build_plan
from template_tools.receipts import ReceiptError, build_receipt, parse_receipt

SOURCE = "1" * 40
TARGET = "2718labs/example"
STARTED = "2026-08-17T01:02:03Z"
FINISHED = "2026-08-17T01:02:04Z"


def plan(*resources: str) -> OperationPlan:
    names = resources or ("type:bug",)
    operations = [
        {
            "kind": "label.update",
            "resource": name,
            "method": "PATCH",
            "path": f"/repos/{TARGET}/labels/{name.replace(':', '%3A')}",
            "before_sha256": None,
            "body": {"color": "d73a4a", "new_name": name},
        }
        for name in names
    ]
    desired = {"labels": {name: {"color": "d73a4a"} for name in names}}
    return build_plan(TARGET, SOURCE, desired, operations)


def outcomes(current: OperationPlan, *statuses: str) -> list[dict[str, object]]:
    chosen = statuses or tuple("applied" for _ in current.operations)
    return [
        {
            "kind": item.kind,
            "resource": item.resource,
            "status": status,
            "error_code": ("REMOTE_REJECTED" if status in {"failed", "not_attempted"} else None),
        }
        for item, status in zip(current.operations, chosen, strict=True)
    ]


def verification(current: OperationPlan, status: str = "verified") -> dict[str, object]:
    observed: str | None = current.desired_state_sha256
    error: str | None = None
    if status == "mismatch":
        observed = "f" * 64
        if observed == current.desired_state_sha256:
            observed = "e" * 64
        error = "FINAL_STATE_MISMATCH"
    elif status == "not_run":
        observed = None
        error = "VERIFY_NOT_RUN"
    return {
        "status": status,
        "desired_state_sha256": current.desired_state_sha256,
        "observed_state_sha256": observed,
        "error_code": error,
    }


def receipt(
    current: OperationPlan,
    *,
    results: object | None = None,
    final: Mapping[str, object] | None = None,
    actor: str = "github-actions[bot]",
):
    return build_receipt(
        current,
        started_at=STARTED,
        finished_at=FINISHED,
        actor=actor,
        operations=outcomes(current) if results is None else results,
        verification=verification(current) if final is None else final,
    )


def encode(payload: Mapping[str, object]) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")


def test_successful_receipt_is_canonical_plan_bound_and_redacted() -> None:
    current = plan("type:docs", "type:bug")
    result = receipt(current)
    payload = result.to_payload()

    assert result.status == "succeeded"
    assert (result.target, result.source_commit, result.plan_sha256) == (
        current.target,
        current.source_commit,
        current.plan_sha256,
    )
    assert tuple(payload) == (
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
    )
    assert result.to_bytes() == encode(payload)
    serialized = result.to_bytes().decode("utf-8")
    for forbidden in ('"path"', '"body"', "authorization", "raw_response"):
        assert forbidden not in serialized.casefold()
    assert parse_receipt(result.to_bytes()) == result


def test_partial_failure_no_progress_and_safe_rerun_statuses_are_truthful() -> None:
    current = plan("type:bug", "type:docs")
    partial = receipt(
        current,
        results=outcomes(current, "applied", "failed"),
        final=verification(current, "not_run"),
    )
    failed = receipt(
        current,
        results=outcomes(current, "failed", "not_attempted"),
        final=verification(current, "not_run"),
    )
    rerun = receipt(current, results=outcomes(current, "already_satisfied", "applied"))

    assert partial.status == "partial"
    assert failed.status == "failed"
    assert rerun.status == "succeeded"
    assert rerun.verification.observed_state_sha256 == current.desired_state_sha256


@pytest.mark.parametrize(
    ("started", "finished", "actor"),
    (
        (FINISHED, FINISHED, "github-actions[bot]"),
        (FINISHED, STARTED, "github-actions[bot]"),
        (STARTED, FINISHED, "bad actor"),
        (STARTED, FINISHED, "github_pat_example-secret"),
    ),
)
def test_rejects_invalid_injected_time_and_actor(started: str, finished: str, actor: str) -> None:
    current = plan()
    with pytest.raises(ReceiptError):
        build_receipt(
            current,
            started_at=started,
            finished_at=finished,
            actor=actor,
            operations=outcomes(current),
            verification=verification(current),
        )


def test_rejects_operation_identity_order_and_desired_state_drift() -> None:
    current = plan("type:bug", "type:docs")
    wrong_desired = verification(current)
    wrong_desired["desired_state_sha256"] = "0" * 64
    wrong_desired["observed_state_sha256"] = "0" * 64

    with pytest.raises(ReceiptError, match="operation result drift"):
        receipt(current, results=list(reversed(outcomes(current))))
    with pytest.raises(ReceiptError, match="desired-state drift"):
        receipt(current, final=wrong_desired)


def test_rejects_false_final_verification() -> None:
    current = plan()
    wrong_verified = verification(current)
    wrong_verified["observed_state_sha256"] = "0" * 64
    wrong_not_run = verification(current, "not_run")
    wrong_not_run["observed_state_sha256"] = current.desired_state_sha256

    with pytest.raises(ReceiptError, match="does not match"):
        receipt(current, final=wrong_verified)
    with pytest.raises(ReceiptError, match="cannot contain"):
        receipt(current, final=wrong_not_run)


def test_parse_rejects_forged_status_schema_and_noncanonical_bytes() -> None:
    result = receipt(plan())
    forged = result.to_payload()
    forged["status"] = "partial"
    unknown = result.to_payload()
    unknown["raw_response"] = "secret response"

    for data, message in (
        (encode(forged), "truthful"),
        (encode(unknown), "unknown keys"),
        (result.to_bytes().replace(b",", b", ", 1), "canonical"),
        (result.to_bytes() + b"\n", "newline"),
        (b"\xef\xbb\xbf{}\n", "UTF-8"),
        (b"\xff", "UTF-8"),
        (b'{"schema_version":1,"schema_version":1}\n', "duplicate"),
    ):
        with pytest.raises(ReceiptError, match=message):
            parse_receipt(data)


def test_rejects_sensitive_and_unbounded_receipt_fields() -> None:
    current = plan()
    sensitive = outcomes(current)
    sensitive[0]["resource"] = r"C:\Users\private\receipt.txt"
    too_many = [outcomes(current)[0] for _ in range(513)]

    with pytest.raises(ReceiptError, match="private path"):
        receipt(current, results=sensitive)
    with pytest.raises(ReceiptError, match="operation limit"):
        receipt(current, results=too_many)
    with pytest.raises(ReceiptError, match="byte limit"):
        parse_receipt(b" " * 1_048_576 + b"{}\n")

    payload = receipt(current).to_payload()
    payload["operations"] = [
        {
            "kind": "label.update",
            "resource": f"label-{index}",
            "status": "applied",
            "error_code": None,
        }
        for index in range(513)
    ]
    with pytest.raises(ReceiptError, match="operation limit"):
        parse_receipt(encode(payload))


@pytest.mark.parametrize(
    ("location", "unsafe"),
    (
        ("outcome_resource", "labels?token=plain-secret"),
        ("outcome_resource", "/tmp/private-receipt.json"),
        ("outcome_resource", "/var/log/private-receipt.json"),
        ("outcome_resource", "%2Ftmp%2Fprivate-receipt.json"),
        ("outcome_error", "GITHUB_PAT_PLAIN_SECRET"),
        ("verification_error", "GITHUB_PAT_PLAIN_SECRET"),
    ),
)
def test_rejects_sensitive_text_across_receipt_positions(location: str, unsafe: str) -> None:
    current = plan()
    with pytest.raises(ReceiptError, match=r"sensitive|private path") as raised:
        if location == "outcome_resource":
            payload = receipt(current).to_payload()
            payload_operations = payload["operations"]
            assert isinstance(payload_operations, list)
            payload_operations[0]["resource"] = unsafe
            parse_receipt(encode(payload))
        else:
            results = outcomes(current, "failed")
            final = verification(current, "not_run")
            if location == "outcome_error":
                results[0]["error_code"] = unsafe
            else:
                final["error_code"] = unsafe
            receipt(current, results=results, final=final)

    assert unsafe not in str(raised.value)


@pytest.mark.parametrize(
    "unsafe",
    (
        "//home/private/review.txt",
        "//private-host/private-share/review.txt",
        "%2F%2Fhome%2Fprivate%2Freview.txt",
        "%252F%252Fprivate-host%252Fprivate-share%252Freview.txt",
    ),
)
def test_parse_receipt_rejects_double_slash_private_outcome_resource(
    unsafe: str,
) -> None:
    current = plan()
    payload = receipt(current).to_payload()
    payload_operations = payload["operations"]
    assert isinstance(payload_operations, list)
    payload_operations[0]["resource"] = unsafe
    accepted: list[object] = []

    with pytest.raises(ReceiptError, match="private path") as raised:
        accepted.append(parse_receipt(encode(payload)))

    assert accepted == []
    assert unsafe not in str(raised.value)


@pytest.mark.parametrize(
    ("location", "unsafe"),
    (
        ("outcome", "//HOME/PRIVATE/REVIEW"),
        ("outcome", "%2F%2FHOME%2FPRIVATE%2FREVIEW"),
        ("verification", "//HOME/PRIVATE/REVIEW"),
        ("verification", "%2F%2FHOME%2FPRIVATE%2FREVIEW"),
    ),
)
def test_double_slash_error_codes_remain_typed_and_non_leaking(location: str, unsafe: str) -> None:
    current = plan()
    results = outcomes(current, "failed")
    final = verification(current, "not_run")
    if location == "outcome":
        results[0]["error_code"] = unsafe
    else:
        final["error_code"] = unsafe
    published: list[bytes] = []

    with pytest.raises(ReceiptError, match="bounded stable error_code") as raised:
        built = receipt(current, results=results, final=final)
        published.append(built.to_bytes())

    assert published == []
    assert unsafe not in str(raised.value)


def test_build_receipt_revalidates_every_public_operation_plan_field() -> None:
    current = plan()
    forged_operation = replace(current.operations[0], resource="labels?token=plain-secret")
    forged_plans = (
        replace(current, schema_version=99),
        replace(current, target="/tmp/private-repository"),
        replace(current, source_commit="not-a-commit"),
        replace(current, plan_sha256="0" * 64),
        replace(current, operations=(forged_operation,)),
    )

    for forged in forged_plans:
        with pytest.raises(ReceiptError, match="bound plan is invalid") as raised:
            build_receipt(
                forged,
                started_at=STARTED,
                finished_at=FINISHED,
                actor="github-actions[bot]",
                operations=outcomes(forged),
                verification=verification(forged),
            )
        assert "plain-secret" not in str(raised.value)
