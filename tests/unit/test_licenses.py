"""Contract tests for canonical license selection and verification."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

import pytest
import template_tools.licenses as licenses_module
import template_tools.state as state_module
from template_tools.errors import StateError
from template_tools.licenses import select_license, verify_license_catalog
from template_tools.models import (
    GenerationRequest,
    LayerSpec,
    ProfileSpec,
    TemplateManifest,
)

ROOT = Path(__file__).resolve().parents[2]
LICENSE_ROOT = ROOT / "blueprint" / "licenses"
SOURCE_COMMIT = "5bf6d9610255540bfbee6890765a616042bf1e11"
EXPECTED_DIGESTS = {
    "AGPL-3.0-only": "d8a6cc31abc16b6748c7a21f21611f5a1ec33f67d22ca23d7da1c19b95496bee",
    "MIT": "b05785f9f18e6716bab63424b11454513b9943a222595b70411009202fc592b5",
    "Apache-2.0": "074e6e32c86a4c0ef8b3ed25b721ca23aca83df277cd88106ef7177c354615ff",
}


def _manifest(license_root: Path = LICENSE_ROOT) -> TemplateManifest:
    if license_root == LICENSE_ROOT:
        marker = ROOT / "governance" / "actions.lock.json"
        profile_layer = ROOT / "tests" / "fixtures" / "render" / "profile"
    else:
        marker = license_root / "actions.lock.json"
        profile_layer = license_root / "profile"
        marker.write_text('{"schema_version":1,"actions":{}}\n', encoding="utf-8")
        profile_layer.mkdir(exist_ok=True)
    profiles = {
        name: ProfileSpec(
            name=name,
            layers=(LayerSpec(profile_layer),),
            extends=(),
            contains_astrbot_derivative=name == "astrbot",
        )
        for name in ("python", "astrbot")
    }
    return TemplateManifest(
        path=license_root / "template.yaml",
        repository_root=license_root.parent.parent,
        schema_version=1,
        token_prefix="__2718LAB_",
        token_suffix="__",
        profiles=MappingProxyType(profiles),
        packs=MappingProxyType({}),
        licenses=MappingProxyType(
            {name: license_root / f"{name}.txt" for name in EXPECTED_DIGESTS}
        ),
        default_packs=(),
        default_license="AGPL-3.0-only",
        allowed_overrides=MappingProxyType({}),
        removals=MappingProxyType({}),
        action_lock=marker,
        manifest_sha256="0" * 64,
        action_lock_sha256=hashlib.sha256(marker.read_bytes()).hexdigest(),
    )


def _request(*, profile: str = "python", license_name: str = "AGPL-3.0-only") -> GenerationRequest:
    return GenerationRequest(
        profile=profile,
        repository_name="sample-repo",
        package_import="sample_pkg",
        display_name="Sample Repository",
        description="Deterministic sample",
        license=license_name,
        packs=(),
        github_owner="2718labs",
        default_branch="main",
        year=2026,
    )


def _copy_catalog(tmp_path: Path) -> tuple[TemplateManifest, Path]:
    destination = tmp_path / "blueprint" / "licenses"
    destination.mkdir(parents=True)
    for name in EXPECTED_DIGESTS:
        (destination / f"{name}.txt").write_bytes((LICENSE_ROOT / f"{name}.txt").read_bytes())
    catalog_path = destination / "digests.json"
    catalog_path.write_bytes((LICENSE_ROOT / "digests.json").read_bytes())
    return _manifest(destination), catalog_path


def test_checked_in_license_catalog_is_official_exact_and_canonical() -> None:
    catalog = verify_license_catalog(_manifest())

    assert catalog.repository == "https://github.com/spdx/license-list-data"
    assert catalog.commit == SOURCE_COMMIT
    assert dict(catalog.digests) == EXPECTED_DIGESTS
    for name, expected in EXPECTED_DIGESTS.items():
        payload = (LICENSE_ROOT / f"{name}.txt").read_bytes()
        assert hashlib.sha256(payload).hexdigest() == expected
        assert b"\r" not in payload
        assert payload.endswith(b"\n")
        assert not payload.endswith(b"\n\n")
        payload.decode("utf-8")


def test_catalog_rejects_altered_license_bytes_without_leaking_path(tmp_path: Path) -> None:
    manifest, catalog_path = _copy_catalog(tmp_path)
    manifest.licenses["MIT"].write_bytes(b"tampered\n")

    with pytest.raises(StateError, match="license digest mismatch") as error:
        verify_license_catalog(manifest, catalog_path)

    assert str(tmp_path) not in str(error.value)


@pytest.mark.parametrize("mutation", ("unknown", "missing", "license-drift"))
def test_catalog_rejects_unknown_missing_and_manifest_set_drift(
    tmp_path: Path, mutation: str
) -> None:
    manifest, catalog_path = _copy_catalog(tmp_path)
    raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    if mutation == "unknown":
        raw["unexpected"] = True
    elif mutation == "missing":
        del raw["commit"]
    else:
        del raw["licenses"]["MIT"]
    catalog_path.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(StateError):
        verify_license_catalog(manifest, catalog_path)


def test_catalog_rejects_manifest_path_drift_even_with_identical_bytes(tmp_path: Path) -> None:
    manifest, catalog_path = _copy_catalog(tmp_path)
    alternate = tmp_path / "copied-mit.txt"
    alternate.write_bytes(manifest.licenses["MIT"].read_bytes())
    drifted = replace(
        manifest,
        licenses=MappingProxyType({**manifest.licenses, "MIT": alternate}),
    )

    with pytest.raises(StateError, match="canonical license path"):
        verify_license_catalog(drifted, catalog_path)


def test_catalog_rejects_coordinated_license_and_digest_tampering(tmp_path: Path) -> None:
    manifest, catalog_path = _copy_catalog(tmp_path)
    license_path = manifest.licenses["MIT"]
    tampered = license_path.read_bytes()[:-1] + b"extra\n"
    license_path.write_bytes(tampered)
    raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    raw["licenses"]["MIT"] = hashlib.sha256(tampered).hexdigest()
    catalog_path.write_text(
        json.dumps(raw, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
        newline="",
    )

    with pytest.raises(StateError, match="official license digest"):
        verify_license_catalog(manifest, catalog_path)


def test_catalog_rejects_commit_drift_and_noncanonical_json(tmp_path: Path) -> None:
    manifest, catalog_path = _copy_catalog(tmp_path)
    raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    raw["commit"] = "0" * 40
    catalog_path.write_text(
        json.dumps(raw, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
        newline="",
    )
    with pytest.raises(StateError, match="official source commit"):
        verify_license_catalog(manifest, catalog_path)

    raw["commit"] = SOURCE_COMMIT
    catalog_path.write_text(json.dumps(raw) + "\n", encoding="utf-8", newline="")
    with pytest.raises(StateError, match="canonical JSON"):
        verify_license_catalog(manifest, catalog_path)


@pytest.mark.parametrize("linked_entry", ("catalog", "license", "parent"))
def test_catalog_rejects_link_or_reparse_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linked_entry: str
) -> None:
    manifest, catalog_path = _copy_catalog(tmp_path)
    if linked_entry == "catalog":
        target = catalog_path
    elif linked_entry == "license":
        target = manifest.licenses["MIT"]
    else:
        target = catalog_path.parent
    real_lstat = Path.lstat

    def link_metadata(path: Path) -> os.stat_result:
        result = real_lstat(path)
        if path == target:
            values = list(result)
            values[0] = stat.S_IFLNK | 0o777
            return os.stat_result(values)
        return result

    monkeypatch.setattr(Path, "lstat", link_metadata)

    expected = "regular non-link" if linked_entry != "parent" else "unsafe"
    with pytest.raises(StateError, match=expected):
        licenses_module.verify_license_catalog(manifest, catalog_path)


@pytest.mark.parametrize("license_name", ("MIT", "Apache-2.0"))
def test_astrbot_derivative_rejects_permissive_licenses(license_name: str) -> None:
    with pytest.raises(StateError, match=r"requires AGPL-3\.0-only"):
        select_license(
            _manifest(),
            _request(profile="astrbot", license_name=license_name),
        )


@pytest.mark.parametrize("license_name", ("MIT", "Apache-2.0"))
def test_original_non_astrbot_project_allows_permissive_licenses(license_name: str) -> None:
    selection = select_license(
        _manifest(),
        _request(license_name=license_name),
    )

    assert selection.spdx_id == license_name


def test_explicit_derivative_flag_not_profile_name_controls_policy() -> None:
    manifest = _manifest()
    profiles = dict(manifest.profiles)
    profiles["astrbot"] = replace(
        profiles["astrbot"], contains_astrbot_derivative=False
    )
    selection = select_license(
        replace(manifest, profiles=MappingProxyType(profiles)),
        _request(profile="astrbot", license_name="MIT"),
    )

    assert selection.spdx_id == "MIT"


@pytest.mark.parametrize("license_name", ("MIT", "Apache-2.0"))
def test_forged_manifest_cannot_understate_inherited_derivative_policy(
    license_name: str,
) -> None:
    manifest = _manifest()
    profiles = dict(manifest.profiles)
    profiles["child"] = ProfileSpec(
        name="child",
        layers=profiles["python"].layers,
        extends=("astrbot",),
        contains_astrbot_derivative=False,
    )

    with pytest.raises(StateError, match=r"requires AGPL-3\.0-only"):
        select_license(
            replace(manifest, profiles=MappingProxyType(profiles)),
            _request(profile="child", license_name=license_name),
        )


def test_effective_derivative_policy_handles_deep_forged_inheritance_iteratively() -> None:
    manifest = _manifest()
    profiles: dict[str, ProfileSpec] = {
        "root": replace(
            manifest.profiles["astrbot"],
            name="root",
            contains_astrbot_derivative=True,
        )
    }
    for index in range(1100):
        name = f"child-{index}"
        parent = "root" if index == 0 else f"child-{index - 1}"
        profiles[name] = ProfileSpec(
            name=name,
            layers=manifest.profiles["python"].layers,
            extends=(parent,),
            contains_astrbot_derivative=False,
        )

    with pytest.raises(StateError, match=r"requires AGPL-3\.0-only"):
        select_license(
            replace(manifest, profiles=MappingProxyType(profiles)),
            _request(profile="child-1099", license_name="MIT"),
        )


def test_effective_derivative_policy_rejects_forged_cycle_iteratively() -> None:
    """CYCLIC_FORGED: defensive selection must reject a graph bypassing the loader."""
    manifest = _manifest()
    layer = manifest.profiles["python"].layers
    profiles = {
        "cycle-a": ProfileSpec(
            name="cycle-a",
            layers=layer,
            extends=("cycle-b",),
            contains_astrbot_derivative=False,
        ),
        "cycle-b": ProfileSpec(
            name="cycle-b",
            layers=layer,
            extends=("cycle-a",),
            contains_astrbot_derivative=False,
        ),
    }

    with pytest.raises(StateError, match="cycle"):
        select_license(
            replace(manifest, profiles=MappingProxyType(profiles)),
            _request(profile="cycle-a", license_name="MIT"),
        )


def test_effective_derivative_policy_accepts_1100_level_valid_chain_without_recursion() -> None:
    manifest = _manifest()
    layer = manifest.profiles["python"].layers
    profiles: dict[str, ProfileSpec] = {
        "root": ProfileSpec(
            name="root",
            layers=layer,
            extends=(),
            contains_astrbot_derivative=False,
        )
    }
    for index in range(1100):
        name = f"child-{index}"
        parent = "root" if index == 0 else f"child-{index - 1}"
        profiles[name] = ProfileSpec(
            name=name,
            layers=layer,
            extends=(parent,),
            contains_astrbot_derivative=False,
        )

    selection = select_license(
        replace(manifest, profiles=MappingProxyType(profiles)),
        _request(profile="child-1099", license_name="MIT"),
    )

    assert selection.spdx_id == "MIT"


def test_supported_spdx_ids_have_one_shared_export() -> None:
    assert licenses_module.SUPPORTED_LICENSE_IDS is state_module.SUPPORTED_LICENSE_IDS


def test_generation_request_omitted_license_defaults_to_agpl() -> None:
    request = GenerationRequest(profile="python", repository_name="sample-repo", year=2026)

    selection = select_license(_manifest(), request)

    assert request.license == "AGPL-3.0-only"
    assert selection.spdx_id == "AGPL-3.0-only"


def test_unknown_license_fails_closed() -> None:
    with pytest.raises(StateError, match="unknown license"):
        select_license(
            _manifest(),
            _request(license_name="BSD-3-Clause"),
        )


def test_mit_output_replaces_only_canonical_placeholders_deterministically() -> None:
    request = _request(license_name="MIT")
    selection = select_license(_manifest(), request)

    assert b"<year>" not in selection.output_bytes
    assert b"<copyright holders>" not in selection.output_bytes
    assert b"2026 2718labs" in selection.output_bytes
    assert selection.output_sha256 == hashlib.sha256(selection.output_bytes).hexdigest()
    assert selection.output_bytes.endswith(b"\n")


@pytest.mark.parametrize("license_name", ("AGPL-3.0-only", "Apache-2.0"))
def test_non_mit_output_remains_canonical_bytes(license_name: str) -> None:
    selection = select_license(
        _manifest(),
        _request(license_name=license_name),
    )

    assert selection.output_bytes == selection.canonical_source_path.read_bytes()
    assert selection.output_sha256 == selection.canonical_sha256


def test_selection_converts_to_one_ordinary_license_planned_file() -> None:
    selection = select_license(_manifest(), _request())

    planned = selection.as_planned_file()

    assert planned.output_path.as_posix() == "LICENSE"
    assert planned.source_path == selection.canonical_source_path
    assert planned.source_layer == "license"
    assert planned.mode == 0o644
    assert planned.binary is False
    assert planned.rendered_bytes == selection.output_bytes
    assert planned.sha256 == selection.output_sha256


def test_select_license_reuses_catalog_verified_bytes_across_source_swap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest, _ = _copy_catalog(tmp_path)
    source = manifest.licenses["MIT"]
    original = source.read_bytes()
    real_verify = licenses_module.verify_license_catalog

    def verify_then_swap(candidate: TemplateManifest):
        catalog = real_verify(candidate)
        source.write_bytes(b"tampered\n")
        return catalog

    monkeypatch.setattr(licenses_module, "verify_license_catalog", verify_then_swap)

    selection = licenses_module.select_license(
        manifest, _request(license_name="MIT")
    )

    assert selection.canonical_sha256 == hashlib.sha256(original).hexdigest()
    assert selection.output_bytes != source.read_bytes()
    assert selection.output_sha256 == hashlib.sha256(selection.output_bytes).hexdigest()
