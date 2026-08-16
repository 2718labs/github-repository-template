"""Contract tests for canonical generated-repository state."""

from __future__ import annotations

import hashlib
import json
import math
import os
import stat
import subprocess
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager
from dataclasses import replace
from enum import Enum
from pathlib import Path, PurePosixPath
from types import MappingProxyType, TracebackType
from typing import cast

import pytest
import template_tools.errors as errors_module
import template_tools.state as state_module
from template_tools.errors import StateError
from template_tools.licenses import select_license
from template_tools.models import GenerationRequest, LayerSpec, ProfileSpec, TemplateManifest
from template_tools.render import (
    PlannedFile,
    PlannedState,
    RenderPlan,
    attach_planned_files,
    materialize,
    plan_render,
)
from template_tools.state import (
    attach_state,
    build_state,
    parse_state,
    verify_generated_state,
)

SOURCE_COMMIT = "1" * 40
ROOT = Path(__file__).resolve().parents[2]
CANONICAL_LICENSES = ROOT / "blueprint" / "licenses"
TOP_LEVEL_KEYS = {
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
DEFAULT_INPUT_KEYS = {
    "repository_name",
    "package_import",
    "display_name",
    "description",
    "github_owner",
    "default_branch",
    "codeowners",
    "year",
}


def test_generated_verification_rules_have_one_structured_source_of_truth() -> None:
    raw_rule_type = getattr(errors_module, "VerificationRule", None)
    assert isinstance(raw_rule_type, type)
    assert issubclass(raw_rule_type, Enum)
    rule_type = raw_rule_type
    assert {str(member.value) for member in rule_type} == {
        "GENERATED_STATE",
        "GENERATED_PATH_SAFETY",
        "GENERATED_FILE_SET",
        "GENERATED_FILE_MODE",
        "GENERATED_FILE_DIGEST",
        "GENERATED_TREE_DIGEST",
        "GENERATED_TOKEN_RESIDUE",
    }
    implementations = (
        ROOT.joinpath("tools", "template_tools", "state.py").read_text(encoding="utf-8"),
        ROOT.joinpath("tools", "template_tools", "verification.py").read_text(encoding="utf-8"),
    )
    legacy_literals = {
        "PATH_SAFETY",
        "FILE_SET",
        "FILE_MODE",
        "FILE_DIGEST",
        "TREE_DIGEST",
        "TOKEN_RESIDUE",
    }
    for source in implementations:
        assert all(f'"{literal}"' not in source for literal in legacy_literals)


def test_generation_request_rejects_non_utf8_free_text() -> None:
    with pytest.raises(ValueError, match="UTF-8"):
        GenerationRequest(
            profile="python",
            repository_name="sample",
            description="\ud800",
            year=2026,
        )


def _request() -> GenerationRequest:
    return GenerationRequest(
        profile="python",
        repository_name="sample-repo",
        package_import="sample_pkg",
        display_name="示例 Repository",
        description="Deterministic state",
        license="AGPL-3.0-only",
        packs=("automation-max", "fun"),
        github_owner="2718labs",
        default_branch="main",
        codeowners=("@Zed", "@2718Labs/Maintainers"),
        year=2026,
    )


def _manifest(root: Path) -> TemplateManifest:
    manifest_path = root / "template.yaml"
    action_lock = root / "governance" / "actions.lock.json"
    profile_layer = root / "blueprint" / "profiles" / "python"
    core = root / "blueprint" / "core"
    license_root = root / "blueprint" / "licenses"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    action_lock.parent.mkdir(parents=True, exist_ok=True)
    profile_layer.mkdir(parents=True, exist_ok=True)
    core.mkdir(parents=True, exist_ok=True)
    license_root.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text('{"schema_version":1}\n', encoding="utf-8")
    action_lock.write_text('{"schema_version":1,"actions":{}}\n', encoding="utf-8")
    for name in ("AGPL-3.0-only.txt", "MIT.txt", "Apache-2.0.txt", "digests.json"):
        (license_root / name).write_bytes((CANONICAL_LICENSES / name).read_bytes())
    profiles = MappingProxyType(
        {
            "python": ProfileSpec(
                name="python",
                layers=(LayerSpec(profile_layer),),
                extends=(),
                contains_astrbot_derivative=False,
            )
        }
    )
    return TemplateManifest(
        path=manifest_path,
        repository_root=root,
        schema_version=1,
        token_prefix="__2718LAB_",
        token_suffix="__",
        profiles=profiles,
        packs=MappingProxyType({}),
        licenses=MappingProxyType(
            {name: license_root / f"{name}.txt" for name in ("AGPL-3.0-only", "MIT", "Apache-2.0")}
        ),
        default_packs=(),
        default_license="AGPL-3.0-only",
        allowed_overrides=MappingProxyType({}),
        removals=MappingProxyType({}),
        action_lock=action_lock,
        manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        action_lock_sha256=hashlib.sha256(action_lock.read_bytes()).hexdigest(),
    )


def _plan(root: Path) -> tuple[RenderPlan, TemplateManifest, GenerationRequest]:
    manifest = _manifest(root)
    (root / "blueprint" / "core" / "z.txt").write_text("z\n", encoding="utf-8")
    (root / "blueprint" / "core" / "a.txt").write_text("a\n", encoding="utf-8")
    request = replace(_request(), packs=())
    plan = plan_render(manifest, request, root)
    selection = select_license(manifest, request)
    return attach_planned_files(plan, (selection.as_planned_file(),)), manifest, request


def _build(
    root: Path, *, inputs: Mapping[str, object] | None = None
) -> tuple[RenderPlan, TemplateManifest, GenerationRequest, PlannedState]:
    plan, manifest, request = _plan(root)
    state = build_state(
        plan,
        manifest,
        request,
        template_source_commit=SOURCE_COMMIT,
        inputs=inputs,
    )
    return plan, manifest, request, state


def _attach(
    plan: RenderPlan,
    manifest: TemplateManifest,
    request: GenerationRequest,
    state: PlannedState,
    *,
    inputs: Mapping[str, object] | None = None,
) -> RenderPlan:
    return attach_state(
        plan,
        state,
        manifest=manifest,
        request=request,
        template_source_commit=SOURCE_COMMIT,
        inputs=inputs,
    )


def _payload(state: PlannedState) -> dict[str, object]:
    value = json.loads(state.rendered_bytes)
    assert isinstance(value, dict)
    return cast(dict[str, object], value)


def _planned_state(payload: dict[str, object]) -> PlannedState:
    encoded = (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    return PlannedState(encoded, hashlib.sha256(encoded).hexdigest())


def _replace_plan_files(plan: RenderPlan, files: tuple[PlannedFile, ...]) -> RenderPlan:
    description = [
        {"mode": item.mode, "path": item.output_path.as_posix(), "sha256": item.sha256}
        for item in files
    ]
    tree = hashlib.sha256(
        json.dumps(description, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return replace(plan, files=files, tree_sha256=tree)


def _junction_command(alias: Path, target: Path) -> tuple[str, ...]:
    return ("cmd", "/d", "/c", "mklink", "/J", str(alias), str(target))


def _create_directory_alias(alias: Path, target: Path) -> None:
    if os.name == "nt":
        try:
            result = subprocess.run(
                _junction_command(alias, target), check=False, capture_output=True, text=True
            )
        except OSError as error:
            pytest.skip(f"junction creation unavailable: {error.__class__.__name__}")
        if result.returncode != 0:
            pytest.skip("junction creation unavailable")
    else:
        try:
            os.symlink(target, alias, target_is_directory=True)
        except OSError as error:
            pytest.skip(f"symlink creation unavailable: {error.__class__.__name__}")


def test_build_state_has_exact_shape_and_canonical_json(tmp_path: Path) -> None:
    plan, manifest, request, state = _build(tmp_path / "repo", inputs={})
    payload = _payload(state)

    assert set(payload) == TOP_LEVEL_KEYS
    assert payload == {
        "schema_version": 1,
        "template_source_commit": SOURCE_COMMIT,
        "template_manifest_sha256": hashlib.sha256(manifest.path.read_bytes()).hexdigest(),
        "action_lock_sha256": hashlib.sha256(manifest.action_lock.read_bytes()).hexdigest(),
        "profile": request.profile,
        "packs": [],
        "license": request.license,
        "inputs": {
            "repository_name": request.repository_name,
            "package_import": request.package_import,
            "display_name": request.display_name,
            "description": request.description,
            "github_owner": request.github_owner,
            "default_branch": request.default_branch,
            "codeowners": list(request.codeowners),
            "year": request.year,
        },
        "files": [
            {"mode": item.mode, "path": item.output_path.as_posix(), "sha256": item.sha256}
            for item in plan.files
        ],
        "tree_sha256": plan.tree_sha256,
    }
    assert state.rendered_bytes == (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")
    assert b"\r" not in state.rendered_bytes
    assert state.rendered_bytes.endswith(b"\n")
    assert not state.rendered_bytes.endswith(b"\n\n")
    assert state.sha256 == hashlib.sha256(state.rendered_bytes).hexdigest()


def test_default_inputs_are_normalized_and_contain_no_host_or_clock_data(tmp_path: Path) -> None:
    _, _, request, state = _build(tmp_path / "repo")
    payload = _payload(state)
    inputs = payload["inputs"]

    assert isinstance(inputs, dict)
    input_items = cast(dict[str, object], inputs)
    assert set(input_items) == DEFAULT_INPUT_KEYS
    assert inputs == {
        "repository_name": request.repository_name,
        "package_import": request.package_import,
        "display_name": request.display_name,
        "description": request.description,
        "github_owner": request.github_owner,
        "default_branch": request.default_branch,
        "codeowners": list(request.codeowners),
        "year": request.year,
    }
    assert str(tmp_path).encode() not in state.rendered_bytes


def test_state_files_are_sorted_ordinary_outputs_without_local_metadata(tmp_path: Path) -> None:
    plan, _, _, state = _build(tmp_path / "repo")
    payload = _payload(state)
    files = payload["files"]

    assert isinstance(files, list)
    file_items = cast(list[dict[str, object]], files)
    assert [item["path"] for item in file_items] == sorted(
        planned.output_path.as_posix() for planned in plan.files
    )
    assert all(set(item) == {"path", "mode", "sha256"} for item in file_items)
    assert all(item["path"] != ".2718lab/template-state.json" for item in file_items)
    assert b"source_path" not in state.rendered_bytes
    assert b"timestamp" not in state.rendered_bytes
    assert str(tmp_path).encode() not in state.rendered_bytes


@pytest.mark.parametrize(
    "bad_inputs",
    (
        {"nan": math.nan},
        {"infinity": math.inf},
        {"path": Path("local")},
        {"bytes": b"unsafe"},
        {1: "non-string-key"},
    ),
)
def test_build_state_rejects_non_json_safe_inputs(
    tmp_path: Path, bad_inputs: Mapping[object, object]
) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")

    with pytest.raises(StateError, match="inputs"):
        build_state(
            plan,
            manifest,
            request,
            template_source_commit=SOURCE_COMMIT,
            inputs=bad_inputs,
        )


def test_build_state_rejects_bad_commit_and_invalid_plan_records(tmp_path: Path) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")
    first = plan.files[0]
    cases = (
        replace(plan, files=(replace(first, sha256="0" * 64), *plan.files[1:])),
        replace(plan, files=(replace(first, mode=0o600), *plan.files[1:])),
        replace(
            plan,
            files=(
                replace(first, output_path=PurePosixPath("../escape")),
                *plan.files[1:],
            ),
        ),
        replace(plan, tree_sha256="0" * 64),
    )

    with pytest.raises(StateError, match="template source commit"):
        build_state(plan, manifest, request, template_source_commit="ABC", inputs={})
    for invalid in cases:
        with pytest.raises(StateError):
            build_state(
                invalid,
                manifest,
                request,
                template_source_commit=SOURCE_COMMIT,
                inputs={},
            )


def test_build_state_rejects_unsupported_manifest_schema(tmp_path: Path) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")

    with pytest.raises(StateError, match="manifest schema"):
        build_state(
            plan,
            replace(manifest, schema_version=2),
            request,
            template_source_commit=SOURCE_COMMIT,
            inputs={},
        )


@pytest.mark.parametrize("drift", ("root", "profile", "pack", "license"))
def test_build_state_rejects_plan_manifest_request_provenance_drift(
    tmp_path: Path, drift: str
) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")
    if drift == "root":
        plan = replace(plan, repository_root=tmp_path / "other")
    elif drift == "profile":
        request = replace(request, profile="ghost")
    elif drift == "pack":
        request = replace(request, packs=("ghost",))
    else:
        request = replace(request, license="MIT")

    with pytest.raises(StateError, match="provenance"):
        build_state(
            plan,
            manifest,
            request,
            template_source_commit=SOURCE_COMMIT,
            inputs={},
        )


def test_build_state_requires_exact_render_plan_request(tmp_path: Path) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")
    drifted = replace(request, description="different normalized request")

    with pytest.raises(StateError, match="request"):
        build_state(
            plan,
            manifest,
            drifted,
            template_source_commit=SOURCE_COMMIT,
            inputs={},
        )


@pytest.mark.parametrize("mutation", ("missing", "duplicate", "mismatch"))
def test_build_state_rejects_missing_duplicate_or_mismatched_license(
    tmp_path: Path, mutation: str
) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")
    license_file = next(item for item in plan.files if item.output_path.as_posix() == "LICENSE")
    ordinary = tuple(item for item in plan.files if item is not license_file)
    if mutation == "missing":
        broken = _replace_plan_files(plan, ordinary)
    elif mutation == "duplicate":
        files = tuple(
            sorted((*plan.files, license_file), key=lambda item: item.output_path.as_posix())
        )
        broken = _replace_plan_files(plan, files)
    else:
        payload = b"wrong license\n"
        wrong = replace(
            license_file,
            rendered_bytes=payload,
            sha256=hashlib.sha256(payload).hexdigest(),
        )
        files = tuple(wrong if item is license_file else item for item in plan.files)
        broken = _replace_plan_files(plan, files)

    with pytest.raises(StateError, match="LICENSE"):
        build_state(
            broken,
            manifest,
            request,
            template_source_commit=SOURCE_COMMIT,
            inputs={},
        )


@pytest.mark.parametrize("drift", ("manifest", "action_lock"))
def test_build_state_rejects_loaded_provenance_file_drift(tmp_path: Path, drift: str) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")
    target = manifest.path if drift == "manifest" else manifest.action_lock
    target.write_bytes(target.read_bytes() + b"drift\n")

    with pytest.raises(StateError, match="drift"):
        build_state(
            plan,
            manifest,
            request,
            template_source_commit=SOURCE_COMMIT,
            inputs={},
        )


def test_attach_state_validates_payload_and_rejects_existing_state(tmp_path: Path) -> None:
    plan, manifest, request, state = _build(tmp_path / "repo")

    attached = _attach(plan, manifest, request, state)

    assert attached == replace(plan, state=state)
    with pytest.raises(StateError, match="already has state"):
        _attach(attached, manifest, request, state)

    mismatched = _payload(state)
    mismatched["tree_sha256"] = "0" * 64
    with pytest.raises(StateError, match="tree"):
        _attach(plan, manifest, request, _planned_state(mismatched))


def test_attach_state_rejects_matching_tree_with_wrong_provenance(tmp_path: Path) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")
    wrong = build_state(
        plan,
        manifest,
        request,
        template_source_commit=SOURCE_COMMIT,
        inputs={"variant": "wrong"},
    )

    with pytest.raises(StateError, match="provenance"):
        attach_state(
            plan,
            wrong,
            manifest=manifest,
            request=request,
            template_source_commit=SOURCE_COMMIT,
            inputs={},
        )


@pytest.mark.parametrize("mutation", ("unknown", "missing", "bad-type", "bad-whitespace"))
def test_parse_state_rejects_schema_and_canonical_byte_tampering(
    tmp_path: Path, mutation: str
) -> None:
    _, _, _, state = _build(tmp_path / "repo", inputs={})
    payload = _payload(state)
    if mutation == "unknown":
        payload["unexpected"] = True
        encoded = _planned_state(payload).rendered_bytes
    elif mutation == "missing":
        del payload["profile"]
        encoded = _planned_state(payload).rendered_bytes
    elif mutation == "bad-type":
        payload["packs"] = "automation-max"
        encoded = _planned_state(payload).rendered_bytes
    else:
        encoded = state.rendered_bytes.replace(b'  "files"', b'    "files"', 1)

    with pytest.raises(StateError):
        parse_state(encoded)


def test_parse_state_round_trips_all_validated_fields(tmp_path: Path) -> None:
    _, _, _, state = _build(tmp_path / "repo")

    parsed = parse_state(state.rendered_bytes)

    assert parsed.schema_version == 1
    assert parsed.template_source_commit == SOURCE_COMMIT
    assert parsed.profile == "python"
    assert parsed.license == "AGPL-3.0-only"
    assert parsed.tree_sha256 == _payload(state)["tree_sha256"]
    assert parsed.to_bytes() == state.rendered_bytes


@pytest.mark.parametrize("reserved_relation", (".2718lab", ".2718lab/template-state.json/child"))
def test_parse_state_rejects_reserved_state_path_relations(
    tmp_path: Path, reserved_relation: str
) -> None:
    _, _, _, state = _build(tmp_path / "repo", inputs={})
    payload = _payload(state)
    files = cast(list[dict[str, object]], payload["files"])
    files[0]["path"] = reserved_relation
    payload["tree_sha256"] = hashlib.sha256(
        json.dumps(files, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    with pytest.raises(StateError, match="reserved state path"):
        parse_state(_planned_state(payload).rendered_bytes)


def test_verify_generated_state_detects_extra_missing_and_tampered_files(tmp_path: Path) -> None:
    variants = ("valid", "extra", "missing", "tampered")
    for variant in variants:
        plan, manifest, request, state = _build(tmp_path / variant / "source")
        target = tmp_path / variant / "generated"
        materialize(_attach(plan, manifest, request, state), target)
        if variant == "extra":
            (target / "extra.txt").write_text("extra\n", encoding="utf-8")
        elif variant == "missing":
            (target / "a.txt").unlink()
        elif variant == "tampered":
            (target / "a.txt").write_text("changed\n", encoding="utf-8")

        if variant == "valid":
            assert verify_generated_state(target).tree_sha256 == plan.tree_sha256
        else:
            with pytest.raises(StateError):
                verify_generated_state(target)


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode verification is unavailable on Windows")
def test_verify_generated_state_detects_mode_tampering_on_posix(tmp_path: Path) -> None:
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    (target / "a.txt").chmod(0o755)

    with pytest.raises(StateError, match="mode"):
        verify_generated_state(target)


def test_verify_generated_state_rejects_state_byte_tampering(tmp_path: Path) -> None:
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    state_path = target / ".2718lab" / "template-state.json"
    state_path.write_bytes(state_path.read_bytes() + b" ")

    with pytest.raises(StateError):
        verify_generated_state(target)


@pytest.mark.parametrize("linked_entry", ("state", "root", "parent"))
def test_verify_generated_state_rejects_link_or_reparse_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linked_entry: str
) -> None:
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    if linked_entry == "state":
        linked_path = target / ".2718lab" / "template-state.json"
    elif linked_entry == "root":
        linked_path = target
    else:
        linked_path = target.parent
    real_lstat = Path.lstat

    def link_metadata(path: Path) -> os.stat_result:
        result = real_lstat(path)
        if path == linked_path:
            values = list(result)
            values[0] = stat.S_IFLNK | 0o777
            return os.stat_result(values)
        return result

    monkeypatch.setattr(Path, "lstat", link_metadata)

    expected = "regular non-link" if linked_entry == "state" else r"reparse|link"
    with pytest.raises(StateError, match=expected):
        state_module.verify_generated_state(target)


@pytest.mark.parametrize("alias_kind", ("root", "parent"))
def test_verify_generated_state_rejects_root_or_parent_directory_alias(
    tmp_path: Path, alias_kind: str
) -> None:
    plan, manifest, request, state = _build(tmp_path / "source")
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    target = real_parent / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    if alias_kind == "root":
        alias = tmp_path / "generated-alias"
        _create_directory_alias(alias, target)
        candidate = alias
    else:
        alias = tmp_path / "parent-alias"
        _create_directory_alias(alias, real_parent)
        candidate = alias / "generated"

    with pytest.raises(StateError, match=r"reparse|link"):
        verify_generated_state(candidate)


@pytest.mark.parametrize("directory_kind", ("root", "state-parent"))
def test_verify_generated_state_rejects_directory_identity_swap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, directory_kind: str
) -> None:
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    watched = target if directory_kind == "root" else target / ".2718lab"
    real_scandir = os.scandir
    real_lstat = Path.lstat
    watched_scanned = False

    def tracking_scandir(path: str | bytes | os.PathLike[str] | os.PathLike[bytes]):
        nonlocal watched_scanned
        result = real_scandir(path)
        if Path(os.fsdecode(path)) == watched:
            watched_scanned = True
        return result

    def changed_after_scan(path: Path) -> os.stat_result:
        result = real_lstat(path)
        if path == watched and watched_scanned:
            values = list(result)
            values[1] = result.st_ino + 1
            return os.stat_result(values)
        return result

    monkeypatch.setattr(os, "scandir", tracking_scandir)
    monkeypatch.setattr(Path, "lstat", changed_after_scan)

    with pytest.raises(StateError, match="directory identity changed"):
        verify_generated_state(target)


def test_verify_generated_state_fails_closed_on_directory_traversal_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)

    def denied_scandir(_path: object) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "scandir", denied_scandir)

    with pytest.raises(StateError, match="directory traversal"):
        verify_generated_state(target)


@pytest.mark.parametrize("changed_read", ("state", "ordinary"))
def test_verify_generated_state_rejects_identity_change_during_opened_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed_read: str
) -> None:
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    real_fstat = os.fstat
    calls = 0
    changed_call = 2 if changed_read == "state" else 4

    def changing_fstat(file_descriptor: int) -> os.stat_result:
        nonlocal calls
        result = real_fstat(file_descriptor)
        calls += 1
        if calls == changed_call:
            values = list(result)
            values[1] = result.st_ino + 1
            return os.stat_result(values)
        return result

    monkeypatch.setattr(os, "fstat", changing_fstat)

    with pytest.raises(StateError, match="identity changed"):
        state_module.verify_generated_state(target)


def test_verify_generated_state_errors_do_not_leak_absolute_target(tmp_path: Path) -> None:
    target = tmp_path / "private" / "generated"
    target.mkdir(parents=True)

    with pytest.raises(StateError) as error:
        verify_generated_state(target)

    assert str(tmp_path) not in str(error.value)


@pytest.mark.parametrize("mutation", ("added", "deleted"))
def test_verify_generated_state_rejects_entryset_mutation_after_scandir_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str
) -> None:
    """ENTRYSET_MUTATION: a post-snapshot add/delete must not be invisible."""
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    watched = target / ".2718lab"
    real_scandir = os.scandir
    mutated = False

    class _MutatingScandir:
        def __init__(self, iterator: AbstractContextManager[Iterator[os.DirEntry[str]]]) -> None:
            self._iterator = iterator

        def __enter__(self) -> Iterator[os.DirEntry[str]]:
            return self._iterator.__enter__()

        def __exit__(
            self,
            exception_type: type[BaseException] | None,
            exception: BaseException | None,
            traceback: TracebackType | None,
        ) -> bool | None:
            nonlocal mutated
            result = self._iterator.__exit__(exception_type, exception, traceback)
            if not mutated:
                if mutation == "added":
                    (target / "late-entry.txt").write_text("late\n", encoding="utf-8")
                else:
                    (target / "a.txt").unlink()
                mutated = True
            return result

    def mutating_scandir(path: str | bytes | os.PathLike[str] | os.PathLike[bytes]):
        decoded = Path(os.fsdecode(path))
        iterator = real_scandir(decoded)
        if decoded == watched and not mutated:
            return _MutatingScandir(iterator)
        return iterator

    monkeypatch.setattr(os, "scandir", mutating_scandir)

    with pytest.raises(StateError):
        verify_generated_state(target)


@pytest.mark.parametrize("changed_leaf", ("ordinary", "state"))
def test_verify_generated_state_rejects_leaf_rewrite_after_successful_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed_leaf: str
) -> None:
    """ORDINARY_LEAF/STATE_LEAF: verification must re-read every leaf."""
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    watched = (
        target / "a.txt"
        if changed_leaf == "ordinary"
        else target / ".2718lab" / "template-state.json"
    )
    real_read_regular = state_module._read_regular  # pyright: ignore[reportPrivateUsage]
    mutated = False

    def read_then_rewrite(path: Path, label: str) -> tuple[bytes, os.stat_result]:
        nonlocal mutated
        result = real_read_regular(path, label)
        if path == watched and not mutated:
            path.write_bytes(path.read_bytes() + b"post-read mutation\n")
            mutated = True
        return result

    monkeypatch.setattr(state_module, "_read_regular", read_then_rewrite)

    with pytest.raises(StateError):
        state_module.verify_generated_state(target)


def test_verify_generated_state_rejects_unrecorded_empty_directory(tmp_path: Path) -> None:
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    (target / "unrecorded-empty").mkdir()

    with pytest.raises(StateError, match="directory"):
        verify_generated_state(target)


@pytest.mark.skipif(os.name == "nt", reason="POSIX state mode is unavailable on Windows")
def test_verify_generated_state_requires_state_file_mode_0644_on_posix(tmp_path: Path) -> None:
    plan, manifest, request, state = _build(tmp_path / "source")
    target = tmp_path / "generated"
    materialize(_attach(plan, manifest, request, state), target)
    (target / ".2718lab" / "template-state.json").chmod(0o755)

    with pytest.raises(StateError, match="state file mode"):
        verify_generated_state(target)


def test_build_state_rejects_action_lock_ancestor_swap_before_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ANCESTOR_SWAP_ACTION_LOCK: an out-of-root read must never bind provenance."""
    plan, manifest, request = _plan(tmp_path / "repo")
    action_lock = manifest.action_lock
    original_parent = action_lock.parent
    parked_parent = original_parent.with_name("governance-parked")
    outside_parent = tmp_path / "outside-governance"
    outside_parent.mkdir()
    outside_payload = b'{"schema_version":1,"actions":{"outside":true}}\n'
    (outside_parent / action_lock.name).write_bytes(outside_payload)
    forged_manifest = replace(
        manifest, action_lock_sha256=hashlib.sha256(outside_payload).hexdigest()
    )
    original_leaf_metadata = action_lock.lstat()
    real_open = os.open
    real_fstat = os.fstat
    real_lstat = Path.lstat
    swapped_descriptor: int | None = None
    swapped = False

    def swapping_open(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        nonlocal swapped_descriptor, swapped
        candidate = Path(os.fsdecode(path))
        if candidate == action_lock and not swapped:
            original_parent.rename(parked_parent)
            _create_directory_alias(original_parent, outside_parent)
            swapped = True
            swapped_descriptor = real_open(path, flags, mode, dir_fd=dir_fd)
            return swapped_descriptor
        return real_open(path, flags, mode, dir_fd=dir_fd)

    def stable_leaf_fstat(file_descriptor: int) -> os.stat_result:
        if file_descriptor == swapped_descriptor:
            return original_leaf_metadata
        return real_fstat(file_descriptor)

    def stable_leaf_lstat(path: Path) -> os.stat_result:
        if swapped and path == action_lock:
            return original_leaf_metadata
        return real_lstat(path)

    monkeypatch.setattr(os, "open", swapping_open)
    monkeypatch.setattr(os, "fstat", stable_leaf_fstat)
    monkeypatch.setattr(Path, "lstat", stable_leaf_lstat)

    try:
        with pytest.raises(StateError, match="ancestor"):
            build_state(
                plan,
                forged_manifest,
                request,
                template_source_commit=SOURCE_COMMIT,
            )
    finally:
        if swapped:
            try:
                original_parent.unlink()
            except OSError:
                original_parent.rmdir()
            parked_parent.rename(original_parent)


def test_build_state_merges_baseline_with_nonreserved_custom_inputs(tmp_path: Path) -> None:
    _, _, request, state = _build(tmp_path / "repo", inputs={"variant": "quality"})
    inputs = cast(dict[str, object], _payload(state)["inputs"])

    assert set(inputs) == {*DEFAULT_INPUT_KEYS, "variant"}
    assert inputs["repository_name"] == request.repository_name
    assert inputs["variant"] == "quality"


def test_build_state_rejects_non_utf8_custom_input_without_writing_target(
    tmp_path: Path,
) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")
    target = tmp_path / "generated"

    with pytest.raises(StateError, match="JSON-safe"):
        build_state(
            plan,
            manifest,
            request,
            template_source_commit=SOURCE_COMMIT,
            inputs={"variant": "\ud800"},
        )

    assert not target.exists()


@pytest.mark.parametrize("reserved", sorted(DEFAULT_INPUT_KEYS))
def test_build_state_rejects_custom_input_that_contradicts_request_baseline(
    tmp_path: Path, reserved: str
) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")

    with pytest.raises(StateError, match="reserved"):
        build_state(
            plan,
            manifest,
            request,
            template_source_commit=SOURCE_COMMIT,
            inputs={reserved: "contradictory"},
        )


@pytest.mark.parametrize(
    "codeowners",
    (
        ["@Zed", "@2718labs/maintainers"],
        ["@zed", "@2718labs/maintainers"],
        ["@2718labs/maintainers", "@Zed"],
        ["@zed", "@ZED"],
    ),
)
def test_state_parse_and_attach_reject_noncanonical_codeowner_provenance(
    tmp_path: Path, codeowners: list[str]
) -> None:
    plan, manifest, request, state = _build(tmp_path / "repo")
    payload = _payload(state)
    inputs = cast(dict[str, object], payload["inputs"])
    inputs["codeowners"] = codeowners
    forged = _planned_state(payload)

    with pytest.raises(StateError, match=r"generation request|canonical|codeowner"):
        parse_state(forged.rendered_bytes)
    with pytest.raises(StateError, match=r"generation request|canonical|codeowner"):
        _attach(plan, manifest, request, forged)


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("profile", " Python "),
        ("license", "mit"),
        ("packs", ["Fun", "fun"]),
        ("input.github_owner", " 2718Labs "),
        ("input.year.missing", None),
    ),
)
def test_parse_state_rejects_nonnormal_or_incomplete_generation_request(
    tmp_path: Path, field: str, value: object
) -> None:
    _, _, _, state = _build(tmp_path / "repo")
    payload = _payload(state)
    if field.startswith("input."):
        inputs = cast(dict[str, object], payload["inputs"])
        key = field.split(".")[1]
        if field.endswith(".missing"):
            del inputs[key]
        else:
            inputs[key] = value
    else:
        payload[field] = value

    with pytest.raises(StateError, match=r"request|inputs|packs|license|profile"):
        parse_state(_planned_state(payload).rendered_bytes)


@pytest.mark.parametrize(
    ("mutation", "replacement"),
    (
        ("source-path-type", "not-a-path"),
        ("source-path-outside", None),
        ("source-layer-empty", ""),
        ("source-layer-noncanonical", " Python "),
        ("binary-not-bool", 1),
    ),
)
def test_build_state_rejects_forged_planned_file_metadata(
    tmp_path: Path, mutation: str, replacement: object
) -> None:
    plan, manifest, request = _plan(tmp_path / "repo")
    index = next(
        index for index, item in enumerate(plan.files) if item.output_path.as_posix() == "a.txt"
    )
    original = plan.files[index]
    if mutation == "source-path-type":
        forged = replace(original, source_path=cast(Path, replacement))
    elif mutation == "source-path-outside":
        forged = replace(original, source_path=tmp_path / "outside.txt")
    elif mutation.startswith("source-layer"):
        forged = replace(original, source_layer=cast(str, replacement))
    else:
        forged = replace(original, binary=cast(bool, replacement))
    files = (*plan.files[:index], forged, *plan.files[index + 1 :])
    forged_plan = _replace_plan_files(plan, files)

    with pytest.raises(StateError, match="plan"):
        build_state(
            forged_plan,
            manifest,
            request,
            template_source_commit=SOURCE_COMMIT,
        )


def test_state_junction_helper_uses_separate_cmd_argv(tmp_path: Path) -> None:
    assert _junction_command(tmp_path / "link", tmp_path / "target") == (
        "cmd",
        "/d",
        "/c",
        "mklink",
        "/J",
        str(tmp_path / "link"),
        str(tmp_path / "target"),
    )
