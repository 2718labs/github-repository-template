"""Contract tests for deterministic layered rendering and atomic materialization."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

import pytest
from template_tools.errors import RenderError
from template_tools.models import (
    GenerationRequest,
    LayerSpec,
    PackSpec,
    ProfileSpec,
    TemplateManifest,
)
from template_tools.render import (
    TOKEN_PATTERN,
    PlannedState,
    RenderPlan,
    materialize,
    plan_render,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "render"


def _write(path: Path, content: str | bytes, *, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content, encoding="utf-8", newline="")
    else:
        path.write_bytes(content)
    if mode is not None:
        path.chmod(mode)


def _manifest(
    root: Path,
    *,
    profiles: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] | None = None,
    packs: dict[str, tuple[str, ...]] | None = None,
    allowed_overrides: Mapping[str, object] | None = None,
    removals: Mapping[str, object] | None = None,
) -> TemplateManifest:
    profile_data = profiles or {"python": (("blueprint/profiles/python",), ())}
    pack_data = packs or {
        "automation-max": ("blueprint/packs/automation-max",),
        "fun": ("blueprint/packs/fun",),
    }
    profile_specs = {
        name: ProfileSpec(
            name=name,
            layers=tuple(LayerSpec((root / layer).resolve()) for layer in layers),
            extends=extends,
        )
        for name, (layers, extends) in profile_data.items()
    }
    pack_specs = {
        name: PackSpec(
            name=name,
            layers=tuple(LayerSpec((root / layer).resolve()) for layer in layers),
        )
        for name, layers in pack_data.items()
    }
    marker = root / "governance" / "actions.lock.json"
    license_path = root / "licenses" / "AGPL.txt"
    _write(marker, "{}\n")
    _write(license_path, "license\n")
    return TemplateManifest(
        path=(root / "template.yaml").resolve(),
        repository_root=root.resolve(),
        schema_version=1,
        token_prefix="__2718LAB_",
        token_suffix="__",
        profiles=MappingProxyType(profile_specs),
        packs=MappingProxyType(pack_specs),
        licenses=MappingProxyType({"AGPL-3.0-only": license_path.resolve()}),
        default_packs=("automation-max", "fun"),
        default_license="AGPL-3.0-only",
        allowed_overrides=MappingProxyType(dict(allowed_overrides or {})),
        removals=MappingProxyType(dict(removals or {})),
        action_lock=marker.resolve(),
    )


def _request(*, profile: str = "python", packs: tuple[str, ...] = ()) -> GenerationRequest:
    return GenerationRequest(
        profile=profile,
        repository_name="sample-repo",
        package_import="sample_pkg",
        display_name="示例 Project",
        description="面向研究者",
        license="AGPL-3.0-only",
        packs=packs,
        github_owner="2718labs",
        default_branch="main",
        year=2026,
    )


def _contents(plan: RenderPlan) -> dict[str, bytes]:
    return {item.output_path.as_posix(): item.rendered_bytes for item in plan.files}


def _state(payload: bytes = b'{"schema_version":1}\n') -> PlannedState:
    return PlannedState(rendered_bytes=payload, sha256=hashlib.sha256(payload).hexdigest())


def test_token_pattern_contract_is_exact() -> None:
    assert TOKEN_PATTERN.pattern == rb"__2718LAB_[A-Z0-9_]+__"


def test_checked_in_render_fixtures_cover_core_profile_and_pack_tokens(tmp_path: Path) -> None:
    _write(
        tmp_path / "blueprint/core/README.md",
        (FIXTURES / "core/README.md").read_bytes(),
    )
    _write(
        tmp_path / "blueprint/profiles/python/src/__2718LAB_PACKAGE_IMPORT__/__init__.py",
        (FIXTURES / "profile/src/__2718LAB_PACKAGE_IMPORT__/__init__.py").read_bytes(),
    )
    _write(
        tmp_path / "blueprint/packs/fun/.github/workflows/fun.yml",
        (FIXTURES / "pack/.github/workflows/fun.yml").read_bytes(),
    )
    plan = plan_render(_manifest(tmp_path), _request(packs=("fun",)), tmp_path)

    assert set(_contents(plan)) == {
        ".github/workflows/fun.yml",
        "README.md",
        "src/sample_pkg/__init__.py",
    }
    assert b"__2718LAB_" not in b"".join(_contents(plan).values())


def test_composes_core_inherited_profile_selected_profile_and_packs_in_policy_order(
    tmp_path: Path,
) -> None:
    layers = {
        "blueprint/core": "core",
        "blueprint/profiles/base": "base",
        "blueprint/profiles/python": "python",
        "blueprint/packs/automation-max": "automation",
        "blueprint/packs/fun": "fun",
    }
    for relative, value in layers.items():
        _write(tmp_path / relative / f"{value}.txt", value)
    manifest = _manifest(
        tmp_path,
        profiles={
            "base": (("blueprint/profiles/base",), ()),
            "python": (("blueprint/profiles/python",), ("base",)),
        },
    )

    plan = plan_render(manifest, _request(packs=("fun", "automation-max")), tmp_path)

    assert [item.source_layer for item in plan.files] == [
        "automation-max",
        "base",
        "core",
        "fun",
        "python",
    ]
    assert set(_contents(plan)) == {
        "automation.txt",
        "base.txt",
        "core.txt",
        "fun.txt",
        "python.txt",
    }


def test_rejects_undeclared_collision_without_writing(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/shared.txt", "core")
    _write(tmp_path / "blueprint/profiles/python/shared.txt", "profile")
    manifest = _manifest(tmp_path)

    with pytest.raises(RenderError, match=r"^RENDER_INVALID:.*collision"):
        plan_render(manifest, _request(), tmp_path)


def test_exact_overriding_layer_declaration_allows_collision(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/shared.txt", "core")
    _write(tmp_path / "blueprint/profiles/python/shared.txt", "profile")
    manifest = _manifest(tmp_path, allowed_overrides={"python": ("shared.txt",)})

    plan = plan_render(manifest, _request(), tmp_path)

    assert _contents(plan)["shared.txt"] == b"profile"
    assert plan.files[0].source_layer == "python"


def test_fun_overrides_automation_even_when_request_order_is_reversed(tmp_path: Path) -> None:
    (tmp_path / "blueprint/core").mkdir(parents=True)
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    _write(tmp_path / "blueprint/packs/automation-max/shared.txt", "automation")
    _write(tmp_path / "blueprint/packs/fun/shared.txt", "fun")
    manifest = _manifest(tmp_path, allowed_overrides={"fun": ("shared.txt",)})

    plan = plan_render(manifest, _request(packs=("fun", "automation-max")), tmp_path)

    assert _contents(plan)["shared.txt"] == b"fun"
    assert plan.files[0].source_layer == "fun"


def test_rejects_two_source_paths_rendering_to_the_same_output_in_one_layer(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "blueprint/core/src/sample_pkg/file.py", "literal")
    _write(tmp_path / "blueprint/core/src/__2718LAB_PACKAGE_IMPORT__/file.py", "token")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    manifest = _manifest(
        tmp_path, allowed_overrides={"core": ("src/sample_pkg/file.py",)}
    )

    with pytest.raises(RenderError, match="duplicate output"):
        plan_render(manifest, _request(), tmp_path)


def test_declared_removal_is_applied_before_removing_layer(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/obsolete.txt", "old")
    _write(tmp_path / "blueprint/profiles/python/kept.txt", "new")
    manifest = _manifest(tmp_path, removals={"python": ("obsolete.txt",)})

    plan = plan_render(manifest, _request(), tmp_path)

    assert _contents(plan) == {"kept.txt": b"new"}


def test_rejects_stale_removal_and_unknown_policy_layer(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/README.md", "ok")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    stale = _manifest(tmp_path, removals={"python": ("missing.txt",)})
    unknown = _manifest(tmp_path, allowed_overrides={"ghost": ("README.md",)})

    with pytest.raises(RenderError, match="stale removal"):
        plan_render(stale, _request(), tmp_path)
    with pytest.raises(RenderError, match="unknown policy layer"):
        plan_render(unknown, _request(), tmp_path)


def test_rejects_profile_pack_layer_id_collision_before_policy_resolution(tmp_path: Path) -> None:
    (tmp_path / "blueprint/core").mkdir(parents=True)
    (tmp_path / "blueprint/profiles/shared").mkdir(parents=True)
    (tmp_path / "blueprint/packs/shared").mkdir(parents=True)
    manifest = _manifest(
        tmp_path,
        profiles={"shared": (("blueprint/profiles/shared",), ())},
        packs={"SHARED": ("blueprint/packs/shared",)},
        allowed_overrides={"shared": ("README.md",)},
    )

    with pytest.raises(RenderError, match="ambiguous layer id"):
        plan_render(manifest, _request(profile="shared"), tmp_path)


@pytest.mark.parametrize("category", ("profile", "pack"))
def test_rejects_reserved_core_layer_id_in_every_manifest_namespace(
    tmp_path: Path, category: str
) -> None:
    (tmp_path / "blueprint/core").mkdir(parents=True)
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    profiles = {"python": (("blueprint/profiles/python",), ())}
    packs: dict[str, tuple[str, ...]] = {}
    if category == "profile":
        (tmp_path / "blueprint/profiles/core-profile").mkdir(parents=True)
        profiles = {"Core": (("blueprint/profiles/core-profile",), ())}
    else:
        (tmp_path / "blueprint/packs/core-pack").mkdir(parents=True)
        packs = {"CORE": ("blueprint/packs/core-pack",)}
    manifest = _manifest(tmp_path, profiles=profiles, packs=packs)

    with pytest.raises(RenderError, match="reserved layer id"):
        selected = "core" if category == "profile" else "python"
        plan_render(manifest, _request(profile=selected), tmp_path)


def test_rejects_non_ascii_layer_id_before_selection_or_policy_resolution(tmp_path: Path) -> None:
    (tmp_path / "blueprint/core").mkdir(parents=True)
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    (tmp_path / "blueprint/packs/unicode").mkdir(parents=True)
    manifest = _manifest(tmp_path, packs={"fün": ("blueprint/packs/unicode",)})

    with pytest.raises(RenderError, match="layer id must use ASCII"):
        plan_render(manifest, _request(), tmp_path)


@pytest.mark.parametrize(
    ("profile", "packs", "match"),
    (("ghost", (), "unknown profile"), ("python", ("ghost",), "unknown pack")),
)
def test_rejects_unknown_selected_layers(
    tmp_path: Path, profile: str, packs: tuple[str, ...], match: str
) -> None:
    _write(tmp_path / "blueprint/core/README.md", "ok")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    manifest = _manifest(tmp_path)

    with pytest.raises(RenderError, match=match):
        plan_render(manifest, _request(profile=profile, packs=packs), tmp_path)


def test_renders_all_tokens_in_paths_and_utf8_text_and_normalizes_lf(tmp_path: Path) -> None:
    _write(
        tmp_path / "blueprint/core/src/__2718LAB_PACKAGE_IMPORT__/README.md",
        "# __2718LAB_DISPLAY_NAME__\r\n"
        "repo=__2718LAB_REPOSITORY_NAME__\rowner=__2718LAB_GITHUB_OWNER__\n"
        "description=__2718LAB_DESCRIPTION__\nlicense=__2718LAB_LICENSE_SPDX__\n"
        "year=__2718LAB_YEAR__\nbranch=__2718LAB_DEFAULT_BRANCH__\n",
    )
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    manifest = _manifest(tmp_path)

    plan = plan_render(manifest, _request(), tmp_path)

    content = _contents(plan)["src/sample_pkg/README.md"].decode("utf-8")
    assert content == (
        "# 示例 Project\nrepo=sample-repo\nowner=2718labs\n"
        "description=面向研究者\nlicense=AGPL-3.0-only\n"
        "year=2026\nbranch=main\n"
    )
    assert b"\r" not in content.encode()


def test_binary_content_is_copied_byte_for_byte(tmp_path: Path) -> None:
    binary = b"\x89PNG\r\n\x1a\n\x00__ordinary_bytes__\xff"
    _write(tmp_path / "blueprint/core/logo.bin", binary)
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)

    plan = plan_render(_manifest(tmp_path), _request(), tmp_path)
    item = next(item for item in plan.files if item.output_path.as_posix() == "logo.bin")

    assert item.binary is True
    assert item.rendered_bytes == binary
    assert item.sha256 == hashlib.sha256(binary).hexdigest()


def test_rejects_unresolved_token_in_content_or_path(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/__2718LAB_UNKNOWN__.txt", "ok")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    manifest = _manifest(tmp_path)

    with pytest.raises(RenderError, match="unresolved token"):
        plan_render(manifest, _request(), tmp_path)


def test_rejects_casefold_collision_even_when_exact_override_is_declared(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/Readme.md", "core")
    _write(tmp_path / "blueprint/profiles/python/README.md", "profile")
    manifest = _manifest(tmp_path, allowed_overrides={"python": ("README.md",)})

    with pytest.raises(RenderError, match="case-insensitive collision"):
        plan_render(manifest, _request(), tmp_path)


@pytest.mark.parametrize(
    ("file_path", "descendant_path"),
    (("a", "a/b.txt"), ("Docs", "docs/guide.md")),
)
def test_rejects_cross_layer_file_directory_prefix_collisions_during_planning(
    tmp_path: Path, file_path: str, descendant_path: str
) -> None:
    _write(tmp_path / "blueprint/core" / file_path, "file")
    _write(tmp_path / "blueprint/profiles/python" / descendant_path, "descendant")
    manifest = _manifest(tmp_path)

    with pytest.raises(RenderError, match="file-directory collision"):
        plan_render(manifest, _request(), tmp_path)


def test_repeated_planning_has_identical_sorted_files_and_tree_digest(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/z.txt", "z")
    _write(tmp_path / "blueprint/core/a.txt", "a")
    _write(tmp_path / "blueprint/profiles/python/m.txt", "m")
    manifest = _manifest(tmp_path)

    first = plan_render(manifest, _request(), tmp_path)
    second = plan_render(manifest, _request(), tmp_path)

    assert first == second
    assert [item.output_path.as_posix() for item in first.files] == ["a.txt", "m.txt", "z.txt"]
    assert first.tree_sha256 == second.tree_sha256
    assert len(first.tree_sha256) == 64


def test_tree_digest_excludes_absolute_source_root(tmp_path: Path) -> None:
    plans: list[RenderPlan] = []
    for name in ("one", "two"):
        root = tmp_path / name
        _write(root / "blueprint/core/a.txt", "same")
        (root / "blueprint/profiles/python").mkdir(parents=True)
        plans.append(plan_render(_manifest(root), _request(), root))

    assert plans[0].files[0].source_path != plans[1].files[0].source_path
    assert plans[0].tree_sha256 == plans[1].tree_sha256


def test_non_executable_permission_bits_are_canonical_in_mode_and_digest(tmp_path: Path) -> None:
    plans: list[RenderPlan] = []
    for name, mode in (("one", 0o600), ("two", 0o664)):
        root = tmp_path / name
        _write(root / "blueprint/core/a.txt", "same", mode=mode)
        (root / "blueprint/profiles/python").mkdir(parents=True)
        plans.append(plan_render(_manifest(root), _request(), root))

    assert plans[0].files[0].mode == 0o644
    assert plans[1].files[0].mode == 0o644
    assert plans[0].tree_sha256 == plans[1].tree_sha256


def test_rejects_static_blueprint_state_placeholder(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/a.txt", "a")
    _write(
        tmp_path / "blueprint/core/.2718lab/template-state.json",
        '{"schema_version": 1}\n',
    )
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)

    with pytest.raises(RenderError, match="reserved state path"):
        plan_render(_manifest(tmp_path), _request(), tmp_path)


def test_attached_state_payload_does_not_change_ordinary_files_or_tree_digest(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "blueprint/core/a.txt", "a")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(tmp_path), _request(), tmp_path)

    first = replace(plan, state=_state(b'{"revision":1}\n'))
    second = replace(plan, state=_state(b'{"revision":2}\n'))

    assert first.files == second.files == plan.files
    assert first.tree_sha256 == second.tree_sha256 == plan.tree_sha256
    assert first.state != second.state


def test_materialize_writes_attached_state_last_and_publishes_existing_empty_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path / "template/blueprint/core/a.txt", "a")
    (tmp_path / "template/blueprint/profiles/python").mkdir(parents=True)
    root = tmp_path / "template"
    plan = replace(plan_render(_manifest(root), _request(), root), state=_state())
    target = tmp_path / "generated"
    target.mkdir()
    writes: list[str] = []
    original_write_bytes = Path.write_bytes

    def tracking_write_bytes(path: Path, data: bytes) -> int:
        writes.append(path.relative_to(path.parents[1]).as_posix())
        return original_write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", tracking_write_bytes)

    materialize(plan, target)

    assert (target / "a.txt").read_bytes() == b"a"
    state_path = target / ".2718lab/template-state.json"
    assert state_path.is_file()
    if os.name != "nt":
        assert state_path.stat().st_mode & 0o777 == 0o644
    assert writes[-1].endswith(".2718lab/template-state.json")


def test_bad_state_payload_hash_leaves_target_absent_without_staging(tmp_path: Path) -> None:
    root = tmp_path / "template"
    _write(root / "blueprint/core/a.txt", "a")
    (root / "blueprint/profiles/python").mkdir(parents=True)
    plan = replace(
        plan_render(_manifest(root), _request(), root),
        state=PlannedState(rendered_bytes=b"state\n", sha256="0" * 64),
    )
    target = tmp_path / "generated"
    target.mkdir()

    with pytest.raises(RenderError, match="state payload hash mismatch"):
        materialize(plan, target)

    assert not target.exists()
    assert list(tmp_path.glob(".generated.2718lab-*")) == []


def test_corrupt_state_write_cleans_staging_and_leaves_target_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "template"
    _write(root / "blueprint/core/a.txt", "a")
    (root / "blueprint/profiles/python").mkdir(parents=True)
    plan = replace(plan_render(_manifest(root), _request(), root), state=_state())
    target = tmp_path / "generated"
    original_write_bytes = Path.write_bytes

    def corrupt_state_write(path: Path, data: bytes) -> int:
        if path.as_posix().endswith("/.2718lab/template-state.json"):
            data += b"corrupt"
        return original_write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", corrupt_state_write)

    with pytest.raises(RenderError, match="written state hash mismatch"):
        materialize(plan, target)

    assert not target.exists()
    assert list(tmp_path.glob(".generated.2718lab-*")) == []


def test_materialize_cleans_staging_and_leaves_target_absent_on_hash_failure(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "template/blueprint/core/a.txt", "a")
    (tmp_path / "template/blueprint/profiles/python").mkdir(parents=True)
    root = tmp_path / "template"
    plan = plan_render(_manifest(root), _request(), root)
    bad_item = plan.files[0]
    broken = RenderPlan(
        files=(
            type(bad_item)(
                output_path=bad_item.output_path,
                source_path=bad_item.source_path,
                source_layer=bad_item.source_layer,
                mode=bad_item.mode,
                binary=bad_item.binary,
                rendered_bytes=bad_item.rendered_bytes,
                sha256="0" * 64,
            ),
        ),
        tree_sha256=plan.tree_sha256,
        repository_root=plan.repository_root,
    )
    target = tmp_path / "generated"

    with pytest.raises(RenderError, match="hash"):
        materialize(broken, target)

    assert not target.exists()
    assert list(tmp_path.glob(".generated.2718lab-*")) == []


def test_materialize_rehashes_written_bytes_and_cleans_corrupt_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "template"
    _write(root / "blueprint/core/a.txt", "a")
    (root / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(root), _request(), root)
    target = tmp_path / "generated"
    original_write_bytes = Path.write_bytes

    def corrupt_write(path: Path, data: bytes) -> int:
        return original_write_bytes(path, data + b"corrupt")

    monkeypatch.setattr(Path, "write_bytes", corrupt_write)

    with pytest.raises(RenderError, match="written file hash mismatch"):
        materialize(plan, target)

    assert not target.exists()
    assert list(tmp_path.glob(".generated.2718lab-*")) == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable bits are unavailable on Windows")
def test_materialize_preserves_executable_bits_on_posix(tmp_path: Path) -> None:
    root = tmp_path / "template"
    _write(root / "blueprint/core/run.sh", "#!/bin/sh\n", mode=0o755)
    (root / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(root), _request(), root)
    target = tmp_path / "generated"

    materialize(plan, target)

    assert (target / "run.sh").stat().st_mode & 0o777 == 0o755
