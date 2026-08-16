"""Immutable models shared by template-manifest consumers."""

from __future__ import annotations

import keyword
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from template_tools.errors import ManifestError

_NAME_SEPARATOR = re.compile(r"[\s_]+")
_DASHES = re.compile(r"-+")
_IMPORT_SEPARATOR = re.compile(r"[^a-z0-9_]+")
_UNDERSCORES = re.compile(r"_+")
_LOGICAL_NAME = re.compile(r"[a-z0-9][a-z0-9-]*\Z")


def _required_string(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    return value


def _normalize_logical_name(value: object, label: str) -> str:
    value = _required_string(value, label)
    if not value.isascii():
        raise ValueError(f"{label} must use ASCII characters")
    normalized = _DASHES.sub("-", _NAME_SEPARATOR.sub("-", value.strip().casefold())).strip("-")
    if not normalized or _LOGICAL_NAME.fullmatch(normalized) is None:
        raise ValueError(f"{label} must contain lowercase letters, digits, or hyphens")
    return normalized


def _normalize_import_name(value: object) -> str:
    value = _required_string(value, "package_import")
    if not value.isascii():
        raise ValueError("package_import must use ASCII characters")
    normalized = _UNDERSCORES.sub(
        "_", _IMPORT_SEPARATOR.sub("_", value.strip().casefold().replace("-", "_"))
    ).strip("_")
    if not normalized or not normalized.isidentifier() or keyword.iskeyword(normalized):
        raise ValueError("package_import must be a valid Python identifier")
    return normalized


def _normalize_packs(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError("packs must be a list or tuple")
    packs: list[str] = []
    seen_packs: set[str] = set()
    for pack in cast(list[object] | tuple[object, ...], value):
        normalized_pack = _normalize_logical_name(pack, "pack")
        if normalized_pack in seen_packs:
            raise ValueError(f"duplicate pack: {pack}")
        seen_packs.add(normalized_pack)
        packs.append(normalized_pack)
    return tuple(packs)


@dataclass(frozen=True)
class LayerSpec:
    """A validated layer directory resolved relative to the manifest root."""

    path: Path


@dataclass(frozen=True)
class ProfileSpec:
    """A profile's direct layers and its declared parent profiles."""

    name: str
    layers: tuple[LayerSpec, ...]
    extends: tuple[str, ...]


@dataclass(frozen=True)
class PackSpec:
    """An optional pack's direct layers."""

    name: str
    layers: tuple[LayerSpec, ...]


@dataclass(frozen=True)
class TemplateManifest:
    """Validated manifest data with deterministic profile-layer resolution."""

    path: Path
    repository_root: Path
    schema_version: int
    token_prefix: str
    token_suffix: str
    profiles: Mapping[str, ProfileSpec]
    packs: Mapping[str, PackSpec]
    licenses: Mapping[str, Path]
    default_packs: tuple[str, ...]
    default_license: str
    allowed_overrides: Mapping[str, object]
    removals: Mapping[str, object]
    action_lock: Path

    def layers_for(self, profile_name: str) -> tuple[LayerSpec, ...]:
        """Return inherited profile layers in deterministic, stable first-seen order."""
        if profile_name not in self.profiles:
            raise ManifestError(f"unknown profile: {profile_name}")

        layers: list[LayerSpec] = []
        seen_layers: set[str] = set()
        processed_profiles: set[str] = set()
        stack: list[tuple[str, bool]] = [(profile_name, False)]
        while stack:
            name, process_layers = stack.pop()
            if name in processed_profiles:
                continue
            if process_layers:
                processed_profiles.add(name)
                for layer in self.profiles[name].layers:
                    key = str(layer.path).casefold()
                    if key not in seen_layers:
                        seen_layers.add(key)
                        layers.append(layer)
                continue
            stack.append((name, True))
            for parent in reversed(self.profiles[name].extends):
                if parent not in processed_profiles:
                    stack.append((parent, False))
        return tuple(layers)


@dataclass(frozen=True)
class GenerationRequest:
    """Normalized, renderer-independent generation input."""

    profile: str
    repository_name: str
    package_import: str | None = None
    display_name: str | None = None
    description: str = ""
    license: str = "AGPL-3.0-only"
    packs: tuple[str, ...] | list[str] = ()

    def __post_init__(self) -> None:
        profile = _normalize_logical_name(self.profile, "profile")
        repository_name = _normalize_logical_name(self.repository_name, "repository_name")
        package_value = self.package_import if self.package_import is not None else repository_name
        package_import = _normalize_import_name(package_value)
        display_value = _required_string(
            self.display_name if self.display_name is not None else repository_name, "display_name"
        )
        license_value = _required_string(self.license, "license")
        description = _required_string(self.description, "description").strip()
        display_name = " ".join(display_value.split())
        license_name = license_value.strip()
        if not display_name:
            raise ValueError("display_name must not be empty")
        if not license_name:
            raise ValueError("license must not be empty")

        packs = _normalize_packs(self.packs)

        object.__setattr__(self, "profile", profile)
        object.__setattr__(self, "repository_name", repository_name)
        object.__setattr__(self, "package_import", package_import)
        object.__setattr__(self, "display_name", display_name)
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "license", license_name)
        object.__setattr__(self, "packs", packs)
