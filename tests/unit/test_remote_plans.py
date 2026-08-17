"""Contract tests for deterministic, hash-bound GitHub operation plans."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

import pytest
from template_tools.plans import (
    PlanError,
    build_plan,
    desired_state_sha256,
    parse_plan,
    validate_plan_for_apply,
)

SOURCE_COMMIT = "1" * 40
TARGET = "2718labs/example"


def operation(
    resource: str,
    *,
    kind: str = "label.update",
    method: str = "PATCH",
    before_sha256: str | None = None,
    body: Mapping[str, object] | None = None,
) -> dict[str, object]:
    encoded_resource = resource.replace(":", "%3A")
    return {
        "before_sha256": before_sha256,
        "body": dict(
            body
            or {
                "color": "d73a4a",
                "description": "Bug report; managed by its declared writer.",
                "new_name": resource,
            }
        ),
        "kind": kind,
        "method": method,
        "path": f"/repos/{TARGET}/labels/{encoded_resource}",
        "resource": resource,
    }


def desired_state() -> dict[str, object]:
    return {
        "labels": {
            "type:bug": {"color": "d73a4a"},
            "type:docs": {"color": "0075ca"},
        }
    }


def test_plan_is_byte_stable_across_input_order_and_has_exact_hash_contract() -> None:
    first = build_plan(
        target=TARGET,
        source_commit=SOURCE_COMMIT,
        desired_state={"z": [3, 2, 1], "a": "中文"},
        operations=[operation("type:docs"), operation("type:bug")],
    )
    second = build_plan(
        target=TARGET,
        source_commit=SOURCE_COMMIT,
        desired_state={"a": "中文", "z": [3, 2, 1]},
        operations=[operation("type:bug"), operation("type:docs")],
    )

    assert first == second
    assert first.to_bytes() == second.to_bytes()
    payload = first.to_payload()
    assert tuple(payload) == (
        "schema_version",
        "target",
        "source_commit",
        "desired_state_sha256",
        "operations",
        "plan_sha256",
    )
    assert "timestamp" not in json.dumps(payload)
    unhashed = {key: value for key, value in payload.items() if key != "plan_sha256"}
    exact_hash_input = (
        json.dumps(unhashed, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    assert payload["plan_sha256"] == hashlib.sha256(exact_hash_input).hexdigest()
    assert first.to_bytes() == (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    assert first.operations[0].resource == "type:bug"
    assert first.desired_state_sha256 == (
        "5b78bbc9c217da8bfc0d4bc9ef26be85ee8c47ef5e48432f556d4ffa3a925e4f"
    )
    assert first.plan_sha256 == ("f74e8f4d9d0e6f4996053e2f064895c522c0c8cc86f8b7b492c373ee80d41852")


def test_desired_state_digest_is_canonical_and_rejects_hostile_values() -> None:
    assert desired_state_sha256({"b": 2, "a": "雪"}) == desired_state_sha256({"a": "雪", "b": 2})
    cyclic: list[object] = []
    cyclic.append(cyclic)
    deep: object = "leaf"
    for _ in range(40):
        deep = [deep]

    for value, message in (
        (cyclic, "cyclic"),
        ({"bad": object()}, "JSON"),
        ({"bad": "\ud800"}, "UTF-8"),
        (deep, "depth"),
    ):
        with pytest.raises(PlanError, match=message):
            desired_state_sha256(value)


def test_operation_order_is_update_then_create_then_delete() -> None:
    built = build_plan(
        TARGET,
        SOURCE_COMMIT,
        desired_state(),
        [
            operation("delete-me", kind="label.delete", method="DELETE", body={}),
            operation("create-me", kind="label.create", method="POST"),
            operation("update-me", kind="label.update"),
        ],
    )

    assert [item.kind for item in built.operations] == [
        "label.update",
        "label.create",
        "label.delete",
    ]


@pytest.mark.parametrize(
    ("operations", "message"),
    (
        ([operation("type:bug"), operation("type:bug")], "duplicate"),
        ([operation("type:bug"), operation("TYPE:BUG")], "case-insensitive"),
        (
            [
                operation("type:bug"),
                {**operation("type:docs"), "path": operation("type:bug")["path"]},
            ],
            "path collision",
        ),
    ),
)
def test_rejects_duplicate_casefold_and_resource_path_collisions(
    operations: list[dict[str, object]], message: str
) -> None:
    with pytest.raises(PlanError, match=message):
        build_plan(TARGET, SOURCE_COMMIT, desired_state(), operations)


@pytest.mark.parametrize(
    ("mutation", "message"),
    (
        ({"method": "GET"}, "method"),
        ({"kind": "label.delete", "method": "PATCH"}, "kind/method"),
        ({"path": "/repos/other/repository/labels/type%3Abug"}, "target"),
        ({"path": f"/repos/{TARGET}/labels/type%3Abug?token=secret"}, "query"),
        ({"path": f"/repos/{TARGET}/labels/x\r\nInjected: yes"}, "control"),
        ({"body": {"authorization": "Bearer abc"}}, "sensitive"),
        ({"body": {"access-token": "ordinary-looking-value"}}, "sensitive"),
        ({"body": {"value": "github_pat_example-secret"}}, "sensitive"),
        ({"body": {"value": r"C:\Users\private\secret.txt"}}, "private path"),
        (
            {"path": f"/repos/{TARGET}/labels/type%3Abug/%2E%2E/settings"},
            "canonical",
        ),
        ({"path": f"/repos/{TARGET}/labels/not encoded"}, "canonical"),
        ({"body": {"Name": "one", "name": "two"}}, "case-insensitive"),
        (
            {
                "resource": "github_pat_example-secret",
                "body": {"name": "ordinary"},
                "path": f"/repos/{TARGET}/labels/ordinary",
            },
            "sensitive",
        ),
    ),
)
def test_rejects_unsafe_operation_fields(mutation: dict[str, object], message: str) -> None:
    candidate = operation("type:bug")
    candidate.update(mutation)

    with pytest.raises(PlanError, match=message):
        build_plan(TARGET, SOURCE_COMMIT, desired_state(), [candidate])


@pytest.mark.parametrize(
    ("mutation", "forbidden"),
    (
        (
            {
                "resource": "labels?token=plain-secret",
                "path": f"/repos/{TARGET}/labels/query-secret",
            },
            "plain-secret",
        ),
        (
            {
                "resource": "%252e%252e%252fprivate",
                "path": f"/repos/{TARGET}/labels/encoded-traversal",
            },
            "%252e%252e%252fprivate",
        ),
        (
            {
                "resource": "%252525252E%252525252E%252525252Fprivate",
                "path": f"/repos/{TARGET}/labels/excessive-encoding",
            },
            "%252525252E%252525252E%252525252Fprivate",
        ),
        (
            {"path": f"/repos/{TARGET}/labels/access_token%3Dplain-secret"},
            "plain-secret",
        ),
        (
            {"body": {"nested": [{"note": "authorization%3DBearer%20plain-secret"}]}},
            "plain-secret",
        ),
        (
            {"body": {"nested": {"path": "%2Ftmp%2Fprivate.txt"}}},
            "%2Ftmp%2Fprivate.txt",
        ),
        (
            {"body": {"nested": {"path": "/var/log/private.txt"}}},
            "/var/log/private.txt",
        ),
    ),
)
def test_rejects_encoded_sensitive_private_and_traversal_operation_text(
    mutation: dict[str, object], forbidden: str
) -> None:
    candidate = operation("type:bug")
    candidate.update(mutation)

    with pytest.raises(PlanError, match=r"sensitive|private path|traversal|encoding") as raised:
        build_plan(TARGET, SOURCE_COMMIT, desired_state(), [candidate])

    assert forbidden not in str(raised.value)


@pytest.mark.parametrize(
    ("location", "unsafe"),
    (
        ("resource", "//home/private/review.txt"),
        ("resource", "//private-host/private-share/review.txt"),
        ("resource", "%2F%2Fhome%2Fprivate%2Freview.txt"),
        ("resource", "%252F%252Fprivate-host%252Fprivate-share%252Freview.txt"),
        ("body", "//home/private/review.txt"),
        ("body", "//private-host/private-share/review.txt"),
        ("body", "%2F%2Fhome%2Fprivate%2Freview.txt"),
        ("body", "%252F%252Fprivate-host%252Fprivate-share%252Freview.txt"),
    ),
)
def test_rejects_double_slash_private_paths_before_plan_serialization(
    location: str, unsafe: str
) -> None:
    candidate = operation("type:bug")
    if location == "resource":
        candidate.update(
            {
                "resource": unsafe,
                "path": f"/repos/{TARGET}/labels/safe-review-label",
            }
        )
    else:
        candidate["body"] = {"nested": [{"path": unsafe}]}
    published: list[bytes] = []

    with pytest.raises(PlanError, match="private path") as raised:
        built = build_plan(TARGET, SOURCE_COMMIT, desired_state(), [candidate])
        published.append(built.to_bytes())

    assert published == []
    assert unsafe not in str(raised.value)


def test_public_repository_api_path_still_round_trips() -> None:
    candidate = operation("issue:17", kind="issue.update")
    candidate["path"] = f"/repos/{TARGET}/issues/17"

    built = build_plan(TARGET, SOURCE_COMMIT, desired_state(), [candidate])

    assert built.operations[0].path == f"/repos/{TARGET}/issues/17"
    assert parse_plan(built.to_bytes()) == built


def test_parse_requires_strict_canonical_utf8_and_exact_schema() -> None:
    plan = build_plan(TARGET, SOURCE_COMMIT, desired_state(), [operation("type:bug")])
    payload = plan.to_payload()
    unknown = dict(payload)
    unknown["started_at"] = "2026-08-17T00:00:00Z"
    malformed = (
        json.dumps(unknown, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")

    assert parse_plan(plan.to_bytes()) == plan
    for data, message in (
        (b"\xff", "UTF-8"),
        (b"\xef\xbb\xbf{}\n", "UTF-8"),
        (plan.to_bytes().replace(b",", b", ", 1), "canonical"),
        (plan.to_bytes() + b"\n", "newline"),
        (malformed, "unknown keys"),
        (b'{"schema_version":1,"schema_version":1}\n', "duplicate"),
    ):
        with pytest.raises(PlanError, match=message):
            parse_plan(data)


def test_apply_validation_rejects_all_binding_and_precondition_drift() -> None:
    current = "a" * 64
    plan = build_plan(
        TARGET,
        SOURCE_COMMIT,
        desired_state(),
        [operation("type:bug", before_sha256=current)],
    )
    expected = {"type:bug": current}

    assert (
        validate_plan_for_apply(
            plan,
            expected_plan_sha256=plan.plan_sha256,
            target=TARGET,
            source_commit=SOURCE_COMMIT,
            desired_state=desired_state(),
            observed_before=expected,
        )
        == plan.operations
    )

    variants: tuple[dict[str, object], ...] = (
        {"expected_plan_sha256": "0" * 64},
        {"target": "2718labs/other"},
        {"source_commit": "2" * 40},
        {"desired_state": {"labels": {}}},
        {"observed_before": {"type:bug": "b" * 64}},
    )
    baseline: dict[str, object] = {
        "expected_plan_sha256": plan.plan_sha256,
        "target": TARGET,
        "source_commit": SOURCE_COMMIT,
        "desired_state": desired_state(),
        "observed_before": expected,
    }
    for variant in variants:
        arguments = {**baseline, **variant}
        with pytest.raises(PlanError, match=r"drift|mismatch"):
            validate_plan_for_apply(plan, **arguments)  # type: ignore[arg-type]


def test_body_tampering_fails_even_when_attacker_rewrites_the_embedded_hash() -> None:
    plan = build_plan(TARGET, SOURCE_COMMIT, desired_state(), [operation("type:bug")])
    payload = plan.to_payload()
    operations = json.loads(json.dumps(payload["operations"]))
    operations[0]["body"]["color"] = "000000"
    payload["operations"] = operations
    unhashed = {key: value for key, value in payload.items() if key != "plan_sha256"}
    payload["plan_sha256"] = hashlib.sha256(
        (
            json.dumps(unhashed, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode("utf-8")
    ).hexdigest()
    tampered = parse_plan(
        (
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode("utf-8")
    )

    with pytest.raises(PlanError, match="plan hash mismatch"):
        validate_plan_for_apply(
            tampered,
            expected_plan_sha256=plan.plan_sha256,
            target=TARGET,
            source_commit=SOURCE_COMMIT,
            desired_state=desired_state(),
            observed_before={"type:bug": None},
        )


def test_rejects_unbounded_operation_count_and_plan_bytes() -> None:
    too_many = [
        {
            **operation(f"label-{index}"),
            "path": f"/repos/{TARGET}/labels/label-{index}",
        }
        for index in range(513)
    ]

    with pytest.raises(PlanError, match="operation limit"):
        build_plan(TARGET, SOURCE_COMMIT, desired_state(), too_many)
    with pytest.raises(PlanError, match="byte limit"):
        parse_plan(b" " * 1_048_576 + b"{}\n")
