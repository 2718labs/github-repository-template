"""Contract tests for deterministic layered rendering and atomic materialization."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import cast

import pytest
import template_tools.render as render_module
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
    PlannedFile,
    PlannedState,
    RenderPlan,
    attach_planned_files,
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
            contains_astrbot_derivative=False,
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
        manifest_sha256="0" * 64,
        action_lock_sha256=hashlib.sha256(marker.read_bytes()).hexdigest(),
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


def test_source_only_profile_and_pack_sentinels_are_never_rendered(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/README.md", "core\n")
    _write(tmp_path / "blueprint/profiles/python/.2718lab-profile", "profile metadata\n")
    _write(tmp_path / "blueprint/packs/automation-max/.2718lab-pack", "automation\n")
    _write(tmp_path / "blueprint/packs/fun/.2718lab-pack", "fun\n")

    plan = plan_render(
        _manifest(tmp_path),
        _request(packs=("fun", "automation-max")),
        tmp_path,
    )

    assert _contents(plan) == {"README.md": b"core\n"}


def test_source_only_sentinel_basename_is_skipped_in_nested_directories(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/nested/.2718lab-profile", "metadata\n")
    _write(tmp_path / "blueprint/core/nested/.2718lab-pack", "metadata\n")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)

    plan = plan_render(_manifest(tmp_path), _request(), tmp_path)

    assert plan.files == ()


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


def test_layer_order_uses_continuous_overrides_for_profiles_and_selected_packs(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "blueprint/core/shared.txt", "core")
    _write(tmp_path / "blueprint/profiles/base/shared.txt", "base")
    _write(tmp_path / "blueprint/profiles/python/shared.txt", "python")
    _write(tmp_path / "blueprint/packs/automation-max/shared.txt", "automation")
    _write(tmp_path / "blueprint/packs/fun/shared.txt", "fun")
    manifest = _manifest(
        tmp_path,
        profiles={
            "base": (("blueprint/profiles/base",), ()),
            "python": (("blueprint/profiles/python",), ("base",)),
        },
        allowed_overrides={
            "base": ("shared.txt",),
            "python": ("shared.txt",),
            "automation-max": ("shared.txt",),
            "fun": ("shared.txt",),
        },
    )

    no_packs = plan_render(manifest, _request(), tmp_path)
    automation = plan_render(manifest, _request(packs=("automation-max",)), tmp_path)
    fun = plan_render(manifest, _request(packs=("fun",)), tmp_path)
    both = plan_render(manifest, _request(packs=("fun", "automation-max")), tmp_path)

    assert (no_packs.files[0].source_layer, _contents(no_packs)["shared.txt"]) == (
        "python",
        b"python",
    )
    assert (automation.files[0].source_layer, _contents(automation)["shared.txt"]) == (
        "automation-max",
        b"automation",
    )
    assert (fun.files[0].source_layer, _contents(fun)["shared.txt"]) == ("fun", b"fun")
    assert (both.files[0].source_layer, _contents(both)["shared.txt"]) == ("fun", b"fun")


def test_diamond_inheritance_uses_declared_parent_order_without_repeating_root(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "blueprint/core/core.txt", "core")
    for name in ("root", "left", "right"):
        _write(tmp_path / "blueprint/profiles" / name / "shared.txt", name)
    (tmp_path / "blueprint/profiles/top").mkdir(parents=True)
    manifest = _manifest(
        tmp_path,
        profiles={
            "root": (("blueprint/profiles/root",), ()),
            "left": (("blueprint/profiles/left",), ("root",)),
            "right": (("blueprint/profiles/right",), ("root",)),
            "top": (("blueprint/profiles/top",), ("left", "right")),
        },
        allowed_overrides={"left": ("shared.txt",), "right": ("shared.txt",)},
    )

    plan = plan_render(manifest, _request(profile="top"), tmp_path)

    assert _contents(plan)["shared.txt"] == b"right"
    shared = next(item for item in plan.files if item.output_path.name == "shared.txt")
    assert shared.source_layer == "right"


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


def test_tokenized_override_and_removal_paths_match_rendered_blueprint_paths(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "blueprint/core/src/sample_pkg/shared.txt", "core")
    _write(tmp_path / "blueprint/core/src/sample_pkg/obsolete.txt", "old")
    _write(
        tmp_path / "blueprint/profiles/python/src/__2718LAB_PACKAGE_IMPORT__/shared.txt",
        "profile",
    )
    manifest = _manifest(
        tmp_path,
        allowed_overrides={
            "python": ("src/__2718LAB_PACKAGE_IMPORT__/shared.txt",),
        },
        removals={"python": ("src/__2718LAB_PACKAGE_IMPORT__/obsolete.txt",)},
    )

    plan = plan_render(manifest, _request(), tmp_path)

    assert _contents(plan) == {"src/sample_pkg/shared.txt": b"profile"}


def test_policy_paths_reject_unknown_tokens_and_duplicates_after_render(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/src/sample_pkg/shared.txt", "core")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    unknown = _manifest(
        tmp_path,
        allowed_overrides={"python": ("src/__2718LAB_UNKNOWN__/shared.txt",)},
    )
    duplicate = _manifest(
        tmp_path,
        allowed_overrides={
            "python": (
                "src/sample_pkg/shared.txt",
                "src/__2718LAB_PACKAGE_IMPORT__/shared.txt",
            ),
        },
    )
    casefold_duplicate = _manifest(
        tmp_path,
        allowed_overrides={
            "python": (
                "src/SAMPLE_PKG/shared.txt",
                "src/__2718LAB_PACKAGE_IMPORT__/shared.txt",
            ),
        },
    )

    with pytest.raises(RenderError, match="unresolved token"):
        plan_render(unknown, _request(), tmp_path)
    with pytest.raises(RenderError, match="duplicate paths"):
        plan_render(duplicate, _request(), tmp_path)
    with pytest.raises(RenderError, match="duplicate paths"):
        plan_render(casefold_duplicate, _request(), tmp_path)


def test_removal_applies_once_before_first_physical_directory_of_logical_layer(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "blueprint/core/obsolete.txt", "old")
    _write(tmp_path / "blueprint/profiles/python-one/one.txt", "one")
    _write(tmp_path / "blueprint/profiles/python-two/two.txt", "two")
    manifest = _manifest(
        tmp_path,
        profiles={
            "python": (
                ("blueprint/profiles/python-one", "blueprint/profiles/python-two"),
                (),
            )
        },
        removals={"python": ("obsolete.txt",)},
    )

    plan = plan_render(manifest, _request(), tmp_path)

    assert _contents(plan) == {"one.txt": b"one", "two.txt": b"two"}


def test_multiple_physical_directories_cannot_override_within_one_logical_layer(
    tmp_path: Path,
) -> None:
    (tmp_path / "blueprint/core").mkdir(parents=True)
    _write(tmp_path / "blueprint/profiles/python-one/shared.txt", "one")
    _write(tmp_path / "blueprint/profiles/python-two/shared.txt", "two")
    manifest = _manifest(
        tmp_path,
        profiles={
            "python": (
                ("blueprint/profiles/python-one", "blueprint/profiles/python-two"),
                (),
            )
        },
        allowed_overrides={"python": ("shared.txt",)},
    )

    with pytest.raises(RenderError, match="duplicate output"):
        plan_render(manifest, _request(), tmp_path)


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


def test_renders_check_command_and_canonical_codeowners_tokens(tmp_path: Path) -> None:
    _write(
        tmp_path / "blueprint/core/CODEOWNERS",
        "check=__2718LAB_CHECK_COMMAND__\nowners=__2718LAB_CODEOWNERS__\n",
    )
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    request = GenerationRequest(
        profile="python",
        repository_name="sample-repo",
        codeowners=("@Zed", "@2718Labs/Maintainers", "@zed"),
        year=2026,
    )

    plan = plan_render(_manifest(tmp_path), request, tmp_path)

    assert _contents(plan)["CODEOWNERS"] == (
        b"check=uv run pytest -q\nowners=@2718labs/maintainers @zed\n"
    )


def test_renderer_rejects_manifest_token_set_drift(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/README.md", "ok\n")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    manifest = _manifest(tmp_path)

    with pytest.raises(RenderError, match="token set"):
        plan_render(
            replace(manifest, tokens=("__2718LAB_REPOSITORY_NAME__",)), _request(), tmp_path
        )


def test_manifest_declared_text_and_binary_extensions_control_rendering(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/declared.text", "line\r\n")
    _write(tmp_path / "blueprint/core/unknown-utf8.data", "line\r\n")
    _write(tmp_path / "blueprint/core/unknown-binary.datax", b"\xff\x00")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    manifest = replace(
        _manifest(tmp_path),
        text_extensions=(".text",),
        binary_extensions=(".asset",),
    )

    plan = plan_render(manifest, _request(), tmp_path)

    rendered = {item.output_path.as_posix(): item for item in plan.files}
    assert rendered["declared.text"].binary is False
    assert rendered["declared.text"].rendered_bytes == b"line\n"
    assert rendered["unknown-utf8.data"].binary is False
    assert rendered["unknown-binary.datax"].binary is True


@pytest.mark.parametrize(
    ("path", "payload", "match"),
    (
        ("declared.asset", b"__2718LAB_REPOSITORY_NAME__", "binary"),
        ("declared.text", b"text\x00", "NUL"),
    ),
)
def test_manifest_declared_classification_rejects_unsafe_payloads(
    tmp_path: Path, path: str, payload: bytes, match: str
) -> None:
    _write(tmp_path / "blueprint/core" / path, payload)
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    manifest = replace(
        _manifest(tmp_path),
        text_extensions=(".text",),
        binary_extensions=(".asset",),
    )

    with pytest.raises(RenderError, match=match):
        plan_render(manifest, _request(), tmp_path)


def test_rejects_manifest_token_syntax_drift(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/a.txt", "a")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    manifest = _manifest(tmp_path)

    with pytest.raises(RenderError, match="token syntax"):
        plan_render(replace(manifest, token_prefix="${2718LAB_"), _request(), tmp_path)
    with pytest.raises(RenderError, match="token syntax"):
        plan_render(replace(manifest, token_suffix="}"), _request(), tmp_path)


def test_token_shaped_replacement_value_is_rejected_without_cascade(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/README.md", "name=__2718LAB_DISPLAY_NAME__\n")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    request = replace(_request(), display_name="__2718LAB_DESCRIPTION__")

    with pytest.raises(RenderError, match="unresolved token"):
        plan_render(_manifest(tmp_path), request, tmp_path)


def test_binary_content_is_copied_byte_for_byte(tmp_path: Path) -> None:
    binary = b"\x89PNG\r\n\x1a\n\x00__ordinary_bytes__\xff"
    _write(tmp_path / "blueprint/core/logo.bin", binary)
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)

    plan = plan_render(_manifest(tmp_path), _request(), tmp_path)
    item = next(item for item in plan.files if item.output_path.as_posix() == "logo.bin")

    assert item.binary is True
    assert item.rendered_bytes == binary
    assert item.sha256 == hashlib.sha256(binary).hexdigest()


def test_binary_suffix_contract_preserves_ascii_carriage_returns_without_nul(
    tmp_path: Path,
) -> None:
    payload = b"ASCII\rBINARY\r\nDATA"
    _write(tmp_path / "blueprint/core/payload.bin", payload)
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)

    plan = plan_render(_manifest(tmp_path), _request(), tmp_path)
    item = plan.files[0]

    assert item.binary is True
    assert item.rendered_bytes == payload


def test_source_identity_change_during_opened_read_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path / "blueprint/core/a.txt", "a")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    real_fstat = os.fstat
    calls = 0

    def changing_fstat(file_descriptor: int) -> os.stat_result:
        nonlocal calls
        result = real_fstat(file_descriptor)
        calls += 1
        if calls == 2:
            values = list(result)
            values[1] = result.st_ino + 1
            return os.stat_result(values)
        return result

    monkeypatch.setattr(os, "fstat", changing_fstat)

    with pytest.raises(RenderError, match="source identity changed") as error:
        plan_render(_manifest(tmp_path), _request(), tmp_path)

    assert str(tmp_path) not in str(error.value)


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink race requires POSIX semantics")
def test_source_replaced_by_symlink_after_scan_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "blueprint/core/a.txt"
    external = tmp_path / "external.txt"
    _write(source, "inside")
    _write(external, "outside")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    real_iter = render_module.iter_regular_files

    def scan_then_replace(layer: Path) -> list[Path]:
        files = real_iter(layer)
        if source in files:
            source.unlink()
            source.symlink_to(external)
        return files

    monkeypatch.setattr(render_module, "iter_regular_files", scan_then_replace)

    with pytest.raises(RenderError, match="source") as error:
        plan_render(_manifest(tmp_path), _request(), tmp_path)

    assert str(tmp_path) not in str(error.value)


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


def test_render_plan_binds_the_exact_normalized_generation_request(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/a.txt", "a")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    request = _request()

    plan = plan_render(_manifest(tmp_path), request, tmp_path)

    assert plan.request == request


def test_attach_planned_files_adds_sorted_license_and_recomputes_tree(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/z.txt", "z")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(tmp_path), _request(), tmp_path)
    payload = b"license\n"
    license_file = PlannedFile(
        output_path=PurePosixPath("LICENSE"),
        source_path=tmp_path / "canonical-license.txt",
        source_layer="license",
        mode=0o644,
        binary=False,
        rendered_bytes=payload,
        sha256=hashlib.sha256(payload).hexdigest(),
    )

    combined = attach_planned_files(plan, (license_file,))

    assert [item.output_path.as_posix() for item in combined.files] == ["LICENSE", "z.txt"]
    assert combined.request == plan.request
    assert combined.tree_sha256 != plan.tree_sha256
    assert combined.state is None


@pytest.mark.parametrize(
    "mutation",
    ("duplicate", "casefold", "prefix", "state", "mode", "hash", "token"),
)
def test_attach_planned_files_rejects_unsafe_or_unverified_additions(
    tmp_path: Path, mutation: str
) -> None:
    _write(tmp_path / "blueprint/core/a.txt", "a")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(tmp_path), _request(), tmp_path)
    payload = b"license\n"
    candidate = PlannedFile(
        output_path=PurePosixPath("LICENSE"),
        source_path=tmp_path / "canonical-license.txt",
        source_layer="license",
        mode=0o644,
        binary=False,
        rendered_bytes=payload,
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    if mutation == "duplicate":
        candidate = replace(candidate, output_path=PurePosixPath("a.txt"))
    elif mutation == "casefold":
        candidate = replace(candidate, output_path=PurePosixPath("A.TXT"))
    elif mutation == "prefix":
        candidate = replace(candidate, output_path=PurePosixPath("a.txt/child"))
    elif mutation == "state":
        candidate = replace(candidate, output_path=PurePosixPath(".2718lab"))
    elif mutation == "mode":
        candidate = replace(candidate, mode=0o600)
    elif mutation == "hash":
        candidate = replace(candidate, sha256="0" * 64)
    else:
        token_payload = b"__2718LAB_UNKNOWN__\n"
        candidate = replace(
            candidate,
            rendered_bytes=token_payload,
            sha256=hashlib.sha256(token_payload).hexdigest(),
        )

    with pytest.raises(RenderError):
        attach_planned_files(plan, (candidate,))


@pytest.mark.parametrize(
    ("mutation", "replacement"),
    (
        ("source-path-type", "not-a-path"),
        ("source-path-outside", None),
        ("source-layer-empty", ""),
        ("source-layer-nonascii", "许可证"),
        ("source-layer-noncanonical", " Python "),
        ("binary-not-bool", 1),
    ),
)
def test_attach_planned_files_rejects_forged_plannedfile_metadata(
    tmp_path: Path, mutation: str, replacement: object
) -> None:
    """FORGED_PLANNEDFILE: additions must bind canonical in-repository metadata."""
    _write(tmp_path / "blueprint/core/a.txt", "a")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(tmp_path), _request(), tmp_path)
    payload = b"license\n"
    candidate = PlannedFile(
        output_path=PurePosixPath("LICENSE"),
        source_path=tmp_path / "canonical-license.txt",
        source_layer="license",
        mode=0o644,
        binary=False,
        rendered_bytes=payload,
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    if mutation == "source-path-type":
        candidate = replace(candidate, source_path=cast(Path, replacement))
    elif mutation == "source-path-outside":
        candidate = replace(candidate, source_path=tmp_path.parent / "outside.txt")
    elif mutation.startswith("source-layer"):
        candidate = replace(candidate, source_layer=cast(str, replacement))
    else:
        candidate = replace(candidate, binary=cast(bool, replacement))

    with pytest.raises(RenderError, match=r"source|layer|binary"):
        attach_planned_files(plan, (candidate,))


def test_attach_planned_files_rejects_empty_additions(tmp_path: Path) -> None:
    _write(tmp_path / "blueprint/core/a.txt", "a")
    (tmp_path / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(tmp_path), _request(), tmp_path)

    with pytest.raises(RenderError, match="empty"):
        attach_planned_files(plan, ())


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


def test_materialize_requires_state_payload_and_leaves_no_staging(tmp_path: Path) -> None:
    root = tmp_path / "template"
    _write(root / "blueprint/core/a.txt", "a")
    (root / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(root), _request(), root)
    target = tmp_path / "generated"

    with pytest.raises(RenderError, match="state payload required"):
        materialize(plan, target)

    assert not target.exists()
    assert list(tmp_path.glob(".generated.2718lab-*")) == []


@pytest.mark.parametrize(
    "ordinary_path",
    (
        ".2718lab/template-state.json",
        ".2718lab",
        ".2718lab/template-state.json/child",
    ),
)
@pytest.mark.parametrize("with_state", (False, True))
def test_materialize_always_rejects_forged_ordinary_state_path_relations(
    tmp_path: Path, ordinary_path: str, *, with_state: bool
) -> None:
    root = tmp_path / "template"
    _write(root / "blueprint/core/a.txt", "a")
    (root / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(root), _request(), root)
    forged = replace(plan.files[0], output_path=PurePosixPath(ordinary_path))
    forged_plan = replace(plan, files=(forged,), state=_state() if with_state else None)
    target = tmp_path / "generated"

    with pytest.raises(RenderError, match="reserved state path"):
        materialize(forged_plan, target)

    assert not target.exists()


@pytest.mark.parametrize(
    ("mutation", "replacement"),
    (
        ("source-path-type", "not-a-path"),
        ("source-path-outside", None),
        ("source-layer", " Python "),
        ("binary", 1),
    ),
)
def test_materialize_rejects_forged_plannedfile_metadata_before_write(
    tmp_path: Path, mutation: str, replacement: object
) -> None:
    root = tmp_path / "template"
    _write(root / "blueprint/core/a.txt", "a")
    (root / "blueprint/profiles/python").mkdir(parents=True)
    plan = plan_render(_manifest(root), _request(), root)
    original = plan.files[0]
    if mutation == "source-path-type":
        forged = replace(original, source_path=cast(Path, replacement))
    elif mutation == "source-path-outside":
        forged = replace(original, source_path=tmp_path / "outside.txt")
    elif mutation == "source-layer":
        forged = replace(original, source_layer=cast(str, replacement))
    else:
        forged = replace(original, binary=cast(bool, replacement))
    target = tmp_path / "generated"

    with pytest.raises(RenderError, match=r"source|layer|binary"):
        materialize(replace(plan, files=(forged,), state=_state()), target)

    assert not target.exists()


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
        request=plan.request,
        state=_state(),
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
    plan = replace(plan_render(_manifest(root), _request(), root), state=_state())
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
    plan = replace(plan_render(_manifest(root), _request(), root), state=_state())
    target = tmp_path / "generated"

    materialize(plan, target)

    assert (target / "run.sh").stat().st_mode & 0o777 == 0o755
