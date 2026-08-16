"""CLI contract for hash-bound action-lock plan/apply/verify operations."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from template_tools.actions import (
    APPROVED_ACTIONS,
    ActionResolution,
    canonical_json_bytes,
    plan_sha256,
)

ROOT = Path(__file__).parents[2]
SPEC = importlib.util.spec_from_file_location(
    "resolve_actions", ROOT / "tools" / "resolve_actions.py"
)
assert SPEC is not None and SPEC.loader is not None
resolve_actions = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(resolve_actions)


def bootstrap_repository(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "candidate"
    lock_path = root / "governance" / "actions.lock.json"
    lock_path.parent.mkdir(parents=True)
    lock_path.write_bytes(b'{"actions":{},"schema_version":1}\n')
    return root, lock_path


def fake_resolver(repository: str, tag: str) -> ActionResolution:
    index = APPROVED_ACTIONS.index(repository) + 1
    commit = f"{index:040x}"
    return ActionResolution(
        repository=repository,
        tag=tag,
        commit=commit,
        tag_kind="lightweight",
        tag_object=commit,
        upstream_url=f"https://github.com/{repository}",
    )


def read_json_line(output: str) -> dict[str, object]:
    lines = output.splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert isinstance(payload, dict)
    return cast(dict[str, object], payload)


def test_plan_writes_only_requested_plan_and_reports_canonical_hash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    out = tmp_path / "receipts" / "actions-plan.json"
    before = lock_path.read_bytes()

    code = resolve_actions.main(
        ["plan", "--out", str(out)], repository_root=root, resolver=fake_resolver
    )
    captured = capsys.readouterr()
    receipt = read_json_line(captured.out)
    plan = json.loads(out.read_text(encoding="utf-8"))

    assert code == 0
    assert receipt == {
        "actions": len(APPROVED_ACTIONS),
        "moved_tags": [],
        "plan_sha256": plan_sha256(plan),
        "status": "planned",
    }
    assert out.read_bytes() == canonical_json_bytes(plan)
    assert lock_path.read_bytes() == before


def test_plan_refuses_to_use_the_canonical_lock_as_its_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    before = lock_path.read_bytes()

    code = resolve_actions.main(
        ["plan", "--out", str(lock_path)], repository_root=root, resolver=fake_resolver
    )
    captured = capsys.readouterr()

    assert code != 0
    assert "explicit apply" in str(read_json_line(captured.out)["error"])
    assert lock_path.read_bytes() == before


def test_plan_refuses_a_hardlink_alias_of_the_canonical_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    alias = tmp_path / "lock-alias.json"
    try:
        os.link(lock_path, alias)
    except OSError:
        pytest.skip("hard links are unavailable")
    before = lock_path.read_bytes()

    code = resolve_actions.main(
        ["plan", "--out", str(alias)], repository_root=root, resolver=fake_resolver
    )
    captured = capsys.readouterr()

    assert code != 0
    assert "explicit apply" in str(read_json_line(captured.out)["error"])
    assert lock_path.read_bytes() == before


def create_plan(root: Path, out: Path) -> tuple[dict[str, object], str]:
    assert (
        resolve_actions.main(
            ["plan", "--out", str(out)], repository_root=root, resolver=fake_resolver
        )
        == 0
    )
    plan = json.loads(out.read_text(encoding="utf-8"))
    return plan, plan_sha256(plan)


def test_apply_requires_exact_plan_hash_and_never_writes_on_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    plan_path = tmp_path / "plan.json"
    _, digest = create_plan(root, plan_path)
    capsys.readouterr()
    before = lock_path.read_bytes()

    code = resolve_actions.main(
        ["apply", "--plan", str(plan_path), "--expect-plan-sha256", "0" * 64],
        repository_root=root,
    )
    captured = capsys.readouterr()

    assert digest != "0" * 64
    assert code != 0
    assert read_json_line(captured.out)["status"] == "error"
    assert lock_path.read_bytes() == before


def test_apply_rejects_plan_bound_to_any_other_target(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    plan_path = tmp_path / "plan.json"
    plan, _ = create_plan(root, plan_path)
    capsys.readouterr()
    plan["target"] = "other/actions.lock.json"
    plan_path.write_bytes(canonical_json_bytes(plan))
    digest = plan_sha256(plan)
    before = lock_path.read_bytes()

    code = resolve_actions.main(
        ["apply", "--plan", str(plan_path), "--expect-plan-sha256", digest],
        repository_root=root,
    )
    captured = capsys.readouterr()

    assert code != 0
    assert "target" in str(read_json_line(captured.out)["error"])
    assert lock_path.read_bytes() == before


def test_moved_tag_requires_both_independent_confirmations(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    initial_path = tmp_path / "initial.json"
    _, initial_digest = create_plan(root, initial_path)
    capsys.readouterr()
    assert (
        resolve_actions.main(
            ["apply", "--plan", str(initial_path), "--expect-plan-sha256", initial_digest],
            repository_root=root,
        )
        == 0
    )
    capsys.readouterr()
    original = lock_path.read_bytes()

    def moved_resolver(repository: str, tag: str) -> ActionResolution:
        resolution = fake_resolver(repository, tag)
        if repository != "actions/checkout":
            return resolution
        return ActionResolution(
            repository=repository,
            tag=tag,
            commit="f" * 40,
            tag_kind="lightweight",
            tag_object="f" * 40,
            upstream_url=resolution.upstream_url,
        )

    moved_path = tmp_path / "moved.json"
    assert (
        resolve_actions.main(
            ["plan", "--out", str(moved_path)], repository_root=root, resolver=moved_resolver
        )
        == 0
    )
    capsys.readouterr()
    moved_plan = json.loads(moved_path.read_text(encoding="utf-8"))
    moved_digest = plan_sha256(moved_plan)

    variants: tuple[list[str], ...] = (
        [],
        ["--accept-tag-move"],
        ["--confirm-tag-move-sha256", moved_digest],
        ["--accept-tag-move", "--confirm-tag-move-sha256", "0" * 64],
    )
    for extra in variants:
        code = resolve_actions.main(
            [
                "apply",
                "--plan",
                str(moved_path),
                "--expect-plan-sha256",
                moved_digest,
                *extra,
            ],
            repository_root=root,
        )
        assert code != 0
        capsys.readouterr()
        assert lock_path.read_bytes() == original

    assert (
        resolve_actions.main(
            [
                "apply",
                "--plan",
                str(moved_path),
                "--expect-plan-sha256",
                moved_digest,
                "--accept-tag-move",
                "--confirm-tag-move-sha256",
                moved_digest,
            ],
            repository_root=root,
        )
        == 0
    )
    receipt = read_json_line(capsys.readouterr().out)
    assert receipt["changed"] is True
    assert lock_path.read_bytes() != original


def test_apply_recomputes_moved_tags_from_the_current_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    initial_path = tmp_path / "initial.json"
    _, initial_digest = create_plan(root, initial_path)
    capsys.readouterr()
    assert (
        resolve_actions.main(
            ["apply", "--plan", str(initial_path), "--expect-plan-sha256", initial_digest],
            repository_root=root,
        )
        == 0
    )
    capsys.readouterr()
    original = lock_path.read_bytes()

    def moved_resolver(repository: str, tag: str) -> ActionResolution:
        resolution = fake_resolver(repository, tag)
        if repository != "actions/checkout":
            return resolution
        return ActionResolution(
            repository=repository,
            tag=tag,
            commit="f" * 40,
            tag_kind="lightweight",
            tag_object="f" * 40,
            upstream_url=resolution.upstream_url,
        )

    moved_path = tmp_path / "moved.json"
    assert (
        resolve_actions.main(
            ["plan", "--out", str(moved_path)], repository_root=root, resolver=moved_resolver
        )
        == 0
    )
    capsys.readouterr()
    plan = json.loads(moved_path.read_text(encoding="utf-8"))
    assert isinstance(plan, dict)
    plan_payload = cast(dict[str, object], plan)
    actions = cast(dict[str, object], plan_payload["actions"])
    checkout = cast(dict[str, object], actions["actions/checkout"])
    checkout["previous_tag"] = "v9.9.9"
    plan_payload["moved_tags"] = []
    moved_path.write_bytes(canonical_json_bytes(plan_payload))
    digest = plan_sha256(plan_payload)

    code = resolve_actions.main(
        ["apply", "--plan", str(moved_path), "--expect-plan-sha256", digest],
        repository_root=root,
    )
    captured = capsys.readouterr()

    assert code != 0
    assert "current action lock" in str(read_json_line(captured.out)["error"])
    assert lock_path.read_bytes() == original


def test_apply_rejects_forged_previous_state_before_idempotent_return(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    initial_path = tmp_path / "initial.json"
    _, initial_digest = create_plan(root, initial_path)
    capsys.readouterr()
    assert (
        resolve_actions.main(
            ["apply", "--plan", str(initial_path), "--expect-plan-sha256", initial_digest],
            repository_root=root,
        )
        == 0
    )
    capsys.readouterr()
    before = lock_path.read_bytes()

    forged_path = tmp_path / "forged.json"
    forged, _ = create_plan(root, forged_path)
    capsys.readouterr()
    forged["previous_lock_sha256"] = "0" * 64
    actions = cast(dict[str, object], forged["actions"])
    checkout = cast(dict[str, object], actions["actions/checkout"])
    checkout["previous_tag"] = "v9.9.9"
    checkout["previous_commit"] = "e" * 40
    if "previous_tag_kind" in checkout:
        checkout["previous_tag_kind"] = "lightweight"
        checkout["previous_tag_object"] = "e" * 40
    forged_path.write_bytes(canonical_json_bytes(forged))
    forged_digest = plan_sha256(forged)

    code = resolve_actions.main(
        ["apply", "--plan", str(forged_path), "--expect-plan-sha256", forged_digest],
        repository_root=root,
    )
    captured = capsys.readouterr()

    assert code != 0
    assert read_json_line(captured.out)["status"] == "error"
    assert lock_path.read_bytes() == before


def test_annotated_tag_object_drift_requires_both_confirmations(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)

    def annotated(tag_object: str):
        def resolver(repository: str, tag: str) -> ActionResolution:
            resolution = fake_resolver(repository, tag)
            if repository != "actions/checkout":
                return resolution
            return ActionResolution(
                repository=repository,
                tag=tag,
                commit=resolution.commit,
                tag_kind="annotated",
                tag_object=tag_object,
                upstream_url=resolution.upstream_url,
            )

        return resolver

    initial_path = tmp_path / "initial-annotated.json"
    assert (
        resolve_actions.main(
            ["plan", "--out", str(initial_path)],
            repository_root=root,
            resolver=annotated("a" * 40),
        )
        == 0
    )
    initial = json.loads(initial_path.read_text(encoding="utf-8"))
    initial_digest = plan_sha256(initial)
    capsys.readouterr()
    assert (
        resolve_actions.main(
            ["apply", "--plan", str(initial_path), "--expect-plan-sha256", initial_digest],
            repository_root=root,
        )
        == 0
    )
    capsys.readouterr()
    before = lock_path.read_bytes()

    moved_path = tmp_path / "moved-annotated.json"
    assert (
        resolve_actions.main(
            ["plan", "--out", str(moved_path)],
            repository_root=root,
            resolver=annotated("b" * 40),
        )
        == 0
    )
    moved = json.loads(moved_path.read_text(encoding="utf-8"))
    moved_digest = plan_sha256(moved)
    capsys.readouterr()

    assert moved["moved_tags"] == ["actions/checkout"]
    code = resolve_actions.main(
        ["apply", "--plan", str(moved_path), "--expect-plan-sha256", moved_digest],
        repository_root=root,
    )
    captured = capsys.readouterr()

    assert code != 0
    assert "confirmations" in str(read_json_line(captured.out)["error"])
    assert lock_path.read_bytes() == before


def test_apply_rejects_canonical_lock_hardlink_without_changing_external_victim(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    plan_path = tmp_path / "hardlink-plan.json"
    _, digest = create_plan(root, plan_path)
    capsys.readouterr()
    victim = tmp_path / "external-victim.json"
    victim.write_bytes(lock_path.read_bytes())
    lock_path.unlink()
    try:
        os.link(victim, lock_path)
    except OSError as error:
        pytest.skip(f"hard links are unavailable: {error}")
    before = victim.read_bytes()

    code = resolve_actions.main(
        ["apply", "--plan", str(plan_path), "--expect-plan-sha256", digest],
        repository_root=root,
    )
    captured = capsys.readouterr()

    assert code != 0
    assert "hardlink" in str(read_json_line(captured.out)["error"])
    assert victim.read_bytes() == before
    assert lock_path.read_bytes() == before
    assert sorted(path.name for path in lock_path.parent.iterdir()) == ["actions.lock.json"]


def test_apply_rejects_injected_hardlink_metadata_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    plan_path = tmp_path / "metadata-plan.json"
    _, digest = create_plan(root, plan_path)
    capsys.readouterr()
    before = lock_path.read_bytes()
    real_lstat = Path.lstat

    def injected_lstat(path: Path):
        metadata = real_lstat(path)
        if path != lock_path:
            return metadata
        return SimpleNamespace(
            st_mode=metadata.st_mode,
            st_nlink=2,
            st_dev=metadata.st_dev,
            st_ino=metadata.st_ino,
            st_file_attributes=getattr(metadata, "st_file_attributes", 0),
        )

    monkeypatch.setattr(resolve_actions, "_path_metadata", injected_lstat, raising=False)
    code = resolve_actions.main(
        ["apply", "--plan", str(plan_path), "--expect-plan-sha256", digest],
        repository_root=root,
    )
    captured = capsys.readouterr()

    assert code != 0
    assert "hardlink" in str(read_json_line(captured.out)["error"])
    assert lock_path.read_bytes() == before
    assert sorted(path.name for path in lock_path.parent.iterdir()) == ["actions.lock.json"]


def test_apply_rejects_lock_identity_change_across_write_fence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    plan_path = tmp_path / "identity-plan.json"
    _, digest = create_plan(root, plan_path)
    capsys.readouterr()
    before = lock_path.read_bytes()
    real_lstat = Path.lstat
    leaf_calls = 0

    def changing_lstat(path: Path):
        nonlocal leaf_calls
        metadata = real_lstat(path)
        if path != lock_path:
            return metadata
        leaf_calls += 1
        return SimpleNamespace(
            st_mode=metadata.st_mode,
            st_nlink=metadata.st_nlink,
            st_dev=metadata.st_dev,
            st_ino=metadata.st_ino + (1 if leaf_calls > 1 else 0),
            st_file_attributes=getattr(metadata, "st_file_attributes", 0),
        )

    monkeypatch.setattr(resolve_actions, "_path_metadata", changing_lstat, raising=False)
    code = resolve_actions.main(
        ["apply", "--plan", str(plan_path), "--expect-plan-sha256", digest],
        repository_root=root,
    )
    captured = capsys.readouterr()

    assert code != 0
    assert "identity" in str(read_json_line(captured.out)["error"])
    assert lock_path.read_bytes() == before
    assert sorted(path.name for path in lock_path.parent.iterdir()) == ["actions.lock.json"]


def test_apply_rejects_canonical_lock_symlink_without_changing_external_victim(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    plan_path = tmp_path / "symlink-plan.json"
    _, digest = create_plan(root, plan_path)
    capsys.readouterr()
    victim = tmp_path / "symlink-victim.json"
    victim.write_bytes(lock_path.read_bytes())
    lock_path.unlink()
    try:
        lock_path.symlink_to(victim)
    except OSError as error:
        pytest.skip(f"symbolic links are unavailable: {error}")
    before = victim.read_bytes()

    code = resolve_actions.main(
        ["apply", "--plan", str(plan_path), "--expect-plan-sha256", digest],
        repository_root=root,
    )
    captured = capsys.readouterr()

    assert code != 0
    assert "symlink" in str(read_json_line(captured.out)["error"])
    assert victim.read_bytes() == before
    assert lock_path.read_bytes() == before


def test_apply_changes_only_lock_and_is_idempotent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, lock_path = bootstrap_repository(tmp_path)
    sentinel = root / "sentinel.txt"
    sentinel.write_text("unchanged\n", encoding="utf-8")
    plan_path = tmp_path / "plan.json"
    _, digest = create_plan(root, plan_path)
    capsys.readouterr()

    argv = ["apply", "--plan", str(plan_path), "--expect-plan-sha256", digest]
    assert resolve_actions.main(argv, repository_root=root) == 0
    first = read_json_line(capsys.readouterr().out)
    first_bytes = lock_path.read_bytes()
    idempotent_path = tmp_path / "idempotent-plan.json"
    _, idempotent_digest = create_plan(root, idempotent_path)
    capsys.readouterr()
    idempotent_argv = [
        "apply",
        "--plan",
        str(idempotent_path),
        "--expect-plan-sha256",
        idempotent_digest,
    ]
    assert resolve_actions.main(idempotent_argv, repository_root=root) == 0
    second = read_json_line(capsys.readouterr().out)

    assert first["changed"] is True
    assert second["changed"] is False
    assert lock_path.read_bytes() == first_bytes
    assert sentinel.read_text(encoding="utf-8") == "unchanged\n"
    assert sorted(path.relative_to(root).as_posix() for path in root.rglob("*")) == [
        "governance",
        "governance/actions.lock.json",
        "sentinel.txt",
    ]


def test_verify_fails_closed_on_tag_drift_without_leaking_private_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, _ = bootstrap_repository(tmp_path)
    plan_path = tmp_path / "plan.json"
    _, digest = create_plan(root, plan_path)
    capsys.readouterr()
    assert (
        resolve_actions.main(
            ["apply", "--plan", str(plan_path), "--expect-plan-sha256", digest],
            repository_root=root,
        )
        == 0
    )
    capsys.readouterr()

    def drifted(repository: str, tag: str) -> ActionResolution:
        resolution = fake_resolver(repository, tag)
        if repository != "actions/checkout":
            return resolution
        return ActionResolution(
            repository=repository,
            tag=tag,
            commit="e" * 40,
            tag_kind="lightweight",
            tag_object="e" * 40,
            upstream_url=resolution.upstream_url,
        )

    code = resolve_actions.main([], repository_root=root, resolver=drifted)
    no_auto_write = capsys.readouterr()
    assert code != 0
    assert "subcommand" in str(read_json_line(no_auto_write.out)["error"])

    code = resolve_actions.main(["verify"], repository_root=root, resolver=drifted)
    captured = capsys.readouterr()
    receipt = read_json_line(captured.out)

    assert code != 0
    assert receipt["status"] == "error"
    assert "actions/checkout" in str(receipt["error"])
    assert str(tmp_path) not in captured.out
