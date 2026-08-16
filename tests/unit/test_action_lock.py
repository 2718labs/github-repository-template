"""Security contract for immutable GitHub Action references."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest
from template_tools.actions import (
    APPROVED_ACTIONS,
    REVIEWED_RELEASE_TAGS,
    ActionLockError,
    ActionResolution,
    build_plan,
    canonical_json_bytes,
    load_action_lock,
    parse_ls_remote,
    plan_sha256,
    render_uses,
    validate_uses_line,
)

ALLOWLIST = (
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
COMMITS = {repository: f"{index:040x}" for index, repository in enumerate(ALLOWLIST, 1)}


def entry(repository: str, *, tag: str = "v1.2.3", commit: str | None = None) -> dict[str, object]:
    resolved = commit or COMMITS[repository]
    return {
        "commit": resolved,
        "repository": repository,
        "tag": tag,
        "tag_kind": "lightweight",
        "tag_object": resolved,
        "upstream_url": f"https://github.com/{repository}",
    }


def complete_payload() -> dict[str, object]:
    return {
        "actions": {repository: entry(repository) for repository in ALLOWLIST},
        "schema_version": 1,
    }


def write_payload(path: Path, payload: Mapping[str, object]) -> Path:
    path.write_bytes(canonical_json_bytes(payload))
    return path


def resolutions(*, moved_repository: str | None = None) -> dict[str, ActionResolution]:
    result: dict[str, ActionResolution] = {}
    for repository in reversed(ALLOWLIST):
        commit = "f" * 40 if repository == moved_repository else COMMITS[repository]
        result[repository] = ActionResolution(
            repository=repository,
            tag="v1.2.3",
            commit=commit,
            tag_kind="lightweight",
            tag_object=commit,
            upstream_url=f"https://github.com/{repository}",
        )
    return result


def test_exact_action_allowlist_is_frozen() -> None:
    assert APPROVED_ACTIONS == ALLOWLIST


def test_loads_complete_lock_and_preserves_canonical_repository_identity(tmp_path: Path) -> None:
    lock = load_action_lock(write_payload(tmp_path / "actions.lock.json", complete_payload()))

    assert tuple(lock) == tuple(sorted(ALLOWLIST))
    assert lock["actions/checkout"].commit == COMMITS["actions/checkout"]


def test_rejects_noncanonical_complete_lock_bytes(tmp_path: Path) -> None:
    path = tmp_path / "actions.lock.json"
    path.write_text(json.dumps(complete_payload(), indent=2) + "\n", encoding="utf-8")

    with pytest.raises(ActionLockError, match="canonical"):
        load_action_lock(path)


@pytest.mark.parametrize("mutation", ("missing", "extra"))
def test_rejects_any_allowlist_drift(tmp_path: Path, mutation: str) -> None:
    payload = complete_payload()
    actions = cast(dict[str, object], payload["actions"])
    assert isinstance(actions, dict)
    if mutation == "missing":
        actions.pop("actions/checkout")
    else:
        actions["evil/publisher"] = entry("actions/checkout")

    with pytest.raises(ActionLockError, match="allowlist"):
        load_action_lock(write_payload(tmp_path / "actions.lock.json", payload))


def test_rejects_duplicate_exact_and_casefold_repository_identities(tmp_path: Path) -> None:
    duplicate = b'{"schema_version":1,"schema_version":1,"actions":{}}\n'
    duplicate_path = tmp_path / "duplicate.json"
    duplicate_path.write_bytes(duplicate)
    with pytest.raises(ActionLockError, match="duplicate"):
        load_action_lock(duplicate_path, require_complete=False)

    payload = complete_payload()
    actions = cast(dict[str, object], payload["actions"])
    assert isinstance(actions, dict)
    actions["Actions/Checkout"] = entry("actions/checkout")
    with pytest.raises(ActionLockError, match="case-insensitive duplicate"):
        load_action_lock(write_payload(tmp_path / "casefold.json", payload), require_complete=False)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    (
        ("repository", "Actions/checkout", "canonical repository"),
        ("tag", "main", "release tag"),
        ("commit", "deadbeef", "40-hex"),
        ("tag_kind", "branch", "tag kind"),
        ("tag_object", "deadbeef", "40-hex"),
        ("upstream_url", "https://mirror.invalid/actions/checkout", "upstream URL"),
    ),
)
def test_rejects_noncanonical_or_mutable_lock_fields(
    tmp_path: Path, field: str, value: str, message: str
) -> None:
    payload = complete_payload()
    actions = cast(dict[str, object], payload["actions"])
    assert isinstance(actions, dict)
    action = cast(dict[str, object], actions["actions/checkout"])
    assert isinstance(action, dict)
    action[field] = value

    with pytest.raises(ActionLockError, match=message):
        load_action_lock(write_payload(tmp_path / "actions.lock.json", payload))


def test_rejects_annotated_entry_that_does_not_record_distinct_tag_object(tmp_path: Path) -> None:
    payload = complete_payload()
    actions = cast(dict[str, object], payload["actions"])
    assert isinstance(actions, dict)
    action = cast(dict[str, object], actions["actions/checkout"])
    assert isinstance(action, dict)
    action["tag_kind"] = "annotated"

    with pytest.raises(ActionLockError, match="annotated tag object"):
        load_action_lock(write_payload(tmp_path / "actions.lock.json", payload))


def test_dereferences_annotated_tag_instead_of_using_tag_object() -> None:
    tag_object = "a" * 40
    commit = "b" * 40
    output = f"{tag_object}\trefs/tags/v1.2.3\n{commit}\trefs/tags/v1.2.3^{{}}\n"

    resolved = parse_ls_remote("actions/checkout", "v1.2.3", output)

    assert resolved.tag_kind == "annotated"
    assert resolved.tag_object == tag_object
    assert resolved.commit == commit


def test_treats_single_exact_tag_ref_as_lightweight() -> None:
    commit = "c" * 40

    resolved = parse_ls_remote("actions/checkout", "v1.2.3", f"{commit}\trefs/tags/v1.2.3\n")

    assert resolved.tag_kind == "lightweight"
    assert resolved.tag_object == commit
    assert resolved.commit == commit


@pytest.mark.parametrize(
    "output",
    (
        "",
        "not-a-sha\trefs/tags/v1.2.3\n",
        f"{'a' * 40}\trefs/tags/v1.2.4\n",
        f"{'a' * 40}\trefs/tags/v1.2.3^{{}}\n",
        f"{'a' * 40}\trefs/tags/v1.2.3\n{'b' * 40}\trefs/tags/v1.2.3\n",
    ),
)
def test_rejects_missing_ambiguous_or_malformed_remote_tag_evidence(output: str) -> None:
    with pytest.raises(ActionLockError, match="tag evidence"):
        parse_ls_remote("actions/checkout", "v1.2.3", output)


def test_renders_only_commit_pins_with_adjacent_human_tag_comment(tmp_path: Path) -> None:
    lock = load_action_lock(write_payload(tmp_path / "actions.lock.json", complete_payload()))

    assert render_uses("github/codeql-action", lock, subpath="init") == (
        f"github/codeql-action/init@{COMMITS['github/codeql-action']} # v1.2.3"
    )


@pytest.mark.parametrize(
    ("line", "message"),
    (
        ("uses: actions/checkout@v7", "40-hex"),
        (f"uses: actions/checkout@{'1' * 40}", "adjacent tag comment"),
        (f"uses: actions/checkout@{'1' * 40} # main", "tag comment"),
        (f"uses: evil/publisher@{'1' * 40} # v1.2.3", "allowlist"),
    ),
)
def test_rejects_mutable_uncommented_or_unapproved_rendered_uses(
    tmp_path: Path, line: str, message: str
) -> None:
    lock = load_action_lock(write_payload(tmp_path / "actions.lock.json", complete_payload()))

    with pytest.raises(ActionLockError, match=message):
        validate_uses_line(line, lock)


def test_build_plan_is_sorted_hash_stable_and_detects_tag_drift(tmp_path: Path) -> None:
    lock_path = write_payload(tmp_path / "actions.lock.json", complete_payload())
    current = load_action_lock(lock_path)
    first = build_plan(
        current, lock_path.read_bytes(), resolutions(moved_repository="actions/checkout")
    )
    second = build_plan(
        current,
        lock_path.read_bytes(),
        dict(reversed(tuple(resolutions(moved_repository="actions/checkout").items()))),
    )

    assert first == second
    assert first["target"] == "governance/actions.lock.json"
    assert first["moved_tags"] == ["actions/checkout"]
    assert list(cast(dict[str, object], first["actions"])) == sorted(ALLOWLIST)
    assert len(plan_sha256(first)) == 64
    assert plan_sha256(first) == plan_sha256(second)
    assert canonical_json_bytes(first).endswith(b"\n")
    assert b"\\" not in canonical_json_bytes(first)


def test_build_plan_treats_annotated_tag_object_drift_as_a_tag_move(tmp_path: Path) -> None:
    payload = complete_payload()
    actions = cast(dict[str, object], payload["actions"])
    checkout = cast(dict[str, object], actions["actions/checkout"])
    checkout["tag_kind"] = "annotated"
    checkout["tag_object"] = "a" * 40
    lock_path = write_payload(tmp_path / "actions.lock.json", payload)
    current = load_action_lock(lock_path)
    proposed = resolutions()
    previous = current["actions/checkout"]
    proposed["actions/checkout"] = ActionResolution(
        repository=previous.repository,
        tag=previous.tag,
        commit=previous.commit,
        tag_kind="annotated",
        tag_object="b" * 40,
        upstream_url=previous.upstream_url,
    )

    plan = build_plan(current, lock_path.read_bytes(), proposed)
    checkout_plan = cast(
        dict[str, object], cast(dict[str, object], plan["actions"])["actions/checkout"]
    )

    assert plan["moved_tags"] == ["actions/checkout"]
    assert checkout_plan["previous_tag_kind"] == "annotated"
    assert checkout_plan["previous_tag_object"] == "a" * 40


def test_harden_runner_lock_tracks_current_official_stable_release() -> None:
    root = Path(__file__).parents[2]
    lock = load_action_lock(root / "governance" / "actions.lock.json")
    hardened = lock["step-security/harden-runner"]

    assert REVIEWED_RELEASE_TAGS["step-security/harden-runner"] == "v2.21.0"
    assert hardened.tag == "v2.21.0"
    assert hardened.tag_kind == "lightweight"
    assert hardened.tag_object == "05e31511f85b41b11d1cf0ef85d0992719546e2c"
    assert hardened.commit == "05e31511f85b41b11d1cf0ef85d0992719546e2c"
