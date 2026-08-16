"""Strict loading for JSON-compatible template manifests."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import cast

from template_tools.errors import ManifestError
from template_tools.models import LayerSpec, PackSpec, ProfileSpec, TemplateManifest

_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "token_prefix",
        "token_suffix",
        "profiles",
        "packs",
        "licenses",
        "defaults",
        "allowed_overrides",
        "removals",
        "action_lock",
    }
)
_PROFILE_KEYS = frozenset({"layers", "extends"})
_PACK_KEYS = frozenset({"layers"})
_DEFAULT_KEYS = frozenset({"packs", "license"})


def _invalid(message: str) -> ManifestError:
    return ManifestError(message)


def _mapping(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise _invalid(f"{label} must be an object")
    return cast(dict[str, object], value)


def _exact_keys(mapping: Mapping[str, object], allowed: frozenset[str], label: str) -> None:
    unknown = sorted(set(mapping).difference(allowed))
    missing = sorted(allowed.difference(mapping))
    if unknown:
        raise _invalid(f"{label} has unknown keys: {', '.join(unknown)}")
    if missing:
        raise _invalid(f"{label} is missing keys: {', '.join(missing)}")


def _string(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise _invalid(f"{label} must be a non-empty string")
    return value


def _integer(value: object, label: str) -> int:
    if type(value) is not int:
        raise _invalid(f"{label} must be an integer")
    return value


def _string_list(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise _invalid(f"{label} must be an array")
    values = cast(list[object], value)
    result: list[str] = []
    for index, item in enumerate(values):
        result.append(_string(item, f"{label}[{index}]"))
    return tuple(result)


def _unique_logical_names(names: Mapping[str, object], label: str) -> None:
    seen: set[str] = set()
    for name in names:
        if not name:
            raise _invalid(f"{label} contains an empty name")
        canonical = name.casefold()
        if canonical in seen:
            raise _invalid(f"{label} contains case-insensitive duplicate: {name}")
        seen.add(canonical)


def _unique_casefold_values(values: tuple[str, ...], label: str) -> None:
    seen: set[str] = set()
    for value in values:
        canonical = value.casefold()
        if canonical in seen:
            raise _invalid(f"{label} contains case-insensitive duplicate: {value}")
        seen.add(canonical)


def _reference_path(repository_root: Path, value: object, label: str, *, directory: bool) -> Path:
    relative = _string(value, label)
    candidate = Path(relative)
    if candidate.is_absolute():
        raise _invalid(f"{label} must be relative to the manifest root")
    resolved = (repository_root / candidate).resolve(strict=False)
    try:
        resolved.relative_to(repository_root)
    except ValueError as error:
        raise _invalid(f"{label} escapes the manifest root") from error
    if not resolved.exists():
        raise _invalid(f"{label} does not exist: {relative}")
    if directory and not resolved.is_dir():
        raise _invalid(f"{label} must reference a directory: {relative}")
    if not directory and not resolved.is_file():
        raise _invalid(f"{label} must reference a file: {relative}")
    return resolved


def _parse_profiles(repository_root: Path, raw_profiles: object) -> Mapping[str, ProfileSpec]:
    profiles = _mapping(raw_profiles, "profiles")
    _unique_logical_names(profiles, "profiles")
    parsed: dict[str, ProfileSpec] = {}
    for name, raw_profile in profiles.items():
        profile = _mapping(raw_profile, f"profiles.{name}")
        _exact_keys(profile, _PROFILE_KEYS, f"profiles.{name}")
        layers = tuple(
            LayerSpec(
                _reference_path(repository_root, layer, f"profiles.{name}.layers", directory=True)
            )
            for layer in _string_list(profile["layers"], f"profiles.{name}.layers")
        )
        parsed[name] = ProfileSpec(
            name=name,
            layers=layers,
            extends=_string_list(profile["extends"], f"profiles.{name}.extends"),
        )
    return MappingProxyType(parsed)


def _parse_packs(repository_root: Path, raw_packs: object) -> Mapping[str, PackSpec]:
    packs = _mapping(raw_packs, "packs")
    _unique_logical_names(packs, "packs")
    parsed: dict[str, PackSpec] = {}
    for name, raw_pack in packs.items():
        pack = _mapping(raw_pack, f"packs.{name}")
        _exact_keys(pack, _PACK_KEYS, f"packs.{name}")
        layers = tuple(
            LayerSpec(
                _reference_path(repository_root, layer, f"packs.{name}.layers", directory=True)
            )
            for layer in _string_list(pack["layers"], f"packs.{name}.layers")
        )
        parsed[name] = PackSpec(name=name, layers=layers)
    return MappingProxyType(parsed)


def _validate_profile_graph(profiles: Mapping[str, ProfileSpec]) -> None:
    state: dict[str, int] = {}

    def visit(name: str) -> None:
        current = state.get(name, 0)
        if current == 1:
            raise _invalid(f"profile inheritance cycle reaches: {name}")
        if current == 2:
            return
        state[name] = 1
        for parent in profiles[name].extends:
            if parent not in profiles:
                raise _invalid(f"profiles.{name}.extends references unknown profile: {parent}")
            visit(parent)
        state[name] = 2

    for name in profiles:
        visit(name)


def _parse_defaults(
    raw_defaults: object, packs: Mapping[str, PackSpec], licenses: Mapping[str, Path]
) -> tuple[tuple[str, ...], str]:
    defaults = _mapping(raw_defaults, "defaults")
    _exact_keys(defaults, _DEFAULT_KEYS, "defaults")
    default_packs = _string_list(defaults["packs"], "defaults.packs")
    _unique_casefold_values(default_packs, "defaults.packs")
    for pack in default_packs:
        if pack not in packs:
            raise _invalid(f"defaults.packs references unknown pack: {pack}")
    default_license = _string(defaults["license"], "defaults.license")
    if default_license not in licenses:
        raise _invalid(f"defaults.license references unknown license: {default_license}")
    return default_packs, default_license


def load_manifest(path: Path) -> TemplateManifest:
    """Load one strict JSON-compatible YAML manifest without a YAML runtime."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise _invalid(f"cannot parse manifest {path}: {error}") from error
    manifest = _mapping(raw, "manifest")
    _exact_keys(manifest, _TOP_LEVEL_KEYS, "manifest")

    schema_version = _integer(manifest["schema_version"], "schema_version")
    if schema_version != 1:
        raise _invalid(f"unsupported schema_version: {schema_version}")
    repository_root = path.parent.resolve(strict=False)
    token_prefix = _string(manifest["token_prefix"], "token_prefix")
    token_suffix = _string(manifest["token_suffix"], "token_suffix")
    profiles = _parse_profiles(repository_root, manifest["profiles"])
    _validate_profile_graph(profiles)
    packs = _parse_packs(repository_root, manifest["packs"])

    raw_licenses = _mapping(manifest["licenses"], "licenses")
    _unique_logical_names(raw_licenses, "licenses")
    licenses = MappingProxyType(
        {
            name: _reference_path(repository_root, value, f"licenses.{name}", directory=False)
            for name, value in raw_licenses.items()
        }
    )
    default_packs, default_license = _parse_defaults(manifest["defaults"], packs, licenses)
    allowed_overrides = MappingProxyType(
        dict(_mapping(manifest["allowed_overrides"], "allowed_overrides"))
    )
    removals = MappingProxyType(dict(_mapping(manifest["removals"], "removals")))
    action_lock = _reference_path(
        repository_root, manifest["action_lock"], "action_lock", directory=False
    )

    return TemplateManifest(
        path=path.resolve(strict=False),
        repository_root=repository_root,
        schema_version=schema_version,
        token_prefix=token_prefix,
        token_suffix=token_suffix,
        profiles=profiles,
        packs=packs,
        licenses=licenses,
        default_packs=default_packs,
        default_license=default_license,
        allowed_overrides=allowed_overrides,
        removals=removals,
        action_lock=action_lock,
    )
