"""Canonical license verification and selection."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import cast

from template_tools.errors import PathSafetyError, StateError
from template_tools.models import GenerationRequest, TemplateManifest
from template_tools.paths import ensure_within
from template_tools.render import PlannedFile

_CATALOG_KEYS = frozenset({"schema_version", "repository", "commit", "licenses"})
_LICENSE_IDS = frozenset({"AGPL-3.0-only", "MIT", "Apache-2.0"})
_OFFICIAL_REPOSITORY = "https://github.com/spdx/license-list-data"
_OFFICIAL_COMMIT = "5bf6d9610255540bfbee6890765a616042bf1e11"
_OFFICIAL_DIGESTS = MappingProxyType(
    {
        "AGPL-3.0-only": "d8a6cc31abc16b6748c7a21f21611f5a1ec33f67d22ca23d7da1c19b95496bee",
        "MIT": "b05785f9f18e6716bab63424b11454513b9943a222595b70411009202fc592b5",
        "Apache-2.0": "074e6e32c86a4c0ef8b3ed25b721ca23aca83df277cd88106ef7177c354615ff",
    }
)
_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


def _invalid(message: str) -> StateError:
    return StateError(message)


def _exact_keys(value: Mapping[str, object], expected: frozenset[str], label: str) -> None:
    unknown = sorted(set(value).difference(expected))
    missing = sorted(expected.difference(value))
    if unknown:
        raise _invalid(f"{label} has unknown keys: {', '.join(unknown)}")
    if missing:
        raise _invalid(f"{label} is missing keys: {', '.join(missing)}")


def _is_link_or_reparse(metadata: os.stat_result) -> bool:
    attributes = getattr(metadata, "st_file_attributes", 0) or 0
    return stat.S_ISLNK(metadata.st_mode) or bool(attributes & 0x0400)


def _identity(metadata: os.stat_result) -> tuple[int, int, int, int, int]:
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_mode,
    )


def _read_bytes(path: Path, label: str) -> bytes:
    try:
        before = path.lstat()
        if _is_link_or_reparse(before) or not stat.S_ISREG(before.st_mode):
            raise _invalid(f"{label} is not a regular non-link file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if _is_link_or_reparse(opened) or not stat.S_ISREG(opened.st_mode):
                raise _invalid(f"opened {label} is not a regular non-link file")
            if _identity(before) != _identity(opened):
                raise _invalid(f"{label} identity changed before open")
            data = stream.read()
            after = os.fstat(stream.fileno())
            if _is_link_or_reparse(after) or not stat.S_ISREG(after.st_mode):
                raise _invalid(f"{label} changed type during read")
            if _identity(opened) != _identity(after):
                raise _invalid(f"{label} identity changed during read")
            return data
    except OSError:
        raise _invalid(f"cannot read {label}") from None


def _canonical_text(data: bytes, label: str) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _invalid(f"{label} is not UTF-8") from None
    if b"\r" in data or not data.endswith(b"\n") or data.endswith(b"\n\n"):
        raise _invalid(f"{label} has non-canonical newlines")
    return text


def _safe_candidate(repository_root: Path, path: Path, label: str) -> Path:
    try:
        safe_parent = ensure_within(repository_root, path.parent)
        candidate = safe_parent / path.name
        candidate.relative_to(repository_root)
        return candidate
    except (OSError, ValueError, PathSafetyError):
        raise _invalid(f"{label} path is unsafe") from None


@dataclass(frozen=True)
class LicenseCatalog:
    repository: str
    commit: str
    digests: Mapping[str, str]
    payloads: Mapping[str, bytes]


@dataclass(frozen=True)
class LicenseSelection:
    spdx_id: str
    canonical_source_path: Path
    canonical_sha256: str
    output_bytes: bytes
    output_sha256: str

    def as_planned_file(self) -> PlannedFile:
        return PlannedFile(
            output_path=PurePosixPath("LICENSE"),
            source_path=self.canonical_source_path,
            source_layer="license",
            mode=0o644,
            binary=False,
            rendered_bytes=self.output_bytes,
            sha256=self.output_sha256,
        )


def _effective_derivative_policy(manifest: TemplateManifest, profile_name: str) -> bool:
    pending = [profile_name]
    visited: set[str] = set()
    effective = False
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        profile = manifest.profiles.get(name)
        if profile is None:
            raise _invalid(f"unknown inherited profile: {name}")
        if type(profile.contains_astrbot_derivative) is not bool:
            raise _invalid("contains_astrbot_derivative must be a boolean")
        effective = effective or profile.contains_astrbot_derivative
        pending.extend(profile.extends)
    return effective


def verify_license_catalog(
    manifest: TemplateManifest, catalog_path: Path | None = None
) -> LicenseCatalog:
    path = (
        catalog_path
        if catalog_path is not None
        else manifest.repository_root / "blueprint" / "licenses" / "digests.json"
    )
    path = _safe_candidate(manifest.repository_root, path, "license catalog")
    raw_bytes = _read_bytes(path, "license catalog")
    _canonical_text(raw_bytes, "license catalog")
    try:
        raw = json.loads(raw_bytes)
    except json.JSONDecodeError as error:
        raise _invalid(
            f"license catalog is invalid JSON at line {error.lineno} column {error.colno}"
        ) from None
    if not isinstance(raw, dict):
        raise _invalid("license catalog must be an object")
    catalog = cast(dict[str, object], raw)
    _exact_keys(catalog, _CATALOG_KEYS, "license catalog")
    if catalog["schema_version"] != 1 or type(catalog["schema_version"]) is not int:
        raise _invalid("unsupported license catalog schema_version")
    if catalog["repository"] != _OFFICIAL_REPOSITORY:
        raise _invalid("license catalog repository is not the official source")
    commit = catalog["commit"]
    if not isinstance(commit, str) or _HEX40.fullmatch(commit) is None:
        raise _invalid("license catalog commit must be lowercase 40-hex")
    if commit != _OFFICIAL_COMMIT:
        raise _invalid("license catalog does not match the official source commit")
    raw_digests = catalog["licenses"]
    if not isinstance(raw_digests, dict):
        raise _invalid("license catalog licenses must be an object")
    digest_values = cast(dict[object, object], raw_digests)
    if any(not isinstance(name, str) for name in digest_values):
        raise _invalid("license catalog contains a non-string SPDX identifier")
    digests = cast(dict[str, object], raw_digests)
    if frozenset(digests) != _LICENSE_IDS:
        raise _invalid("license catalog SPDX set does not match the supported set")
    if set(manifest.licenses) != set(digests):
        raise _invalid("license catalog SPDX set does not match the manifest")

    verified: dict[str, str] = {}
    payloads: dict[str, bytes] = {}
    for spdx_id in sorted(digests):
        digest = digests[spdx_id]
        if not isinstance(digest, str) or _HEX64.fullmatch(digest) is None:
            raise _invalid(f"license digest is invalid for {spdx_id}")
        if digest != _OFFICIAL_DIGESTS[spdx_id]:
            raise _invalid(f"official license digest mismatch for {spdx_id}")
        expected_path = path.parent / f"{spdx_id}.txt"
        configured_path = _safe_candidate(
            manifest.repository_root, manifest.licenses[spdx_id], f"license {spdx_id}"
        )
        canonical_path = _safe_candidate(
            manifest.repository_root, expected_path, f"license {spdx_id}"
        )
        if configured_path != canonical_path:
            raise _invalid(f"canonical license path mismatch for {spdx_id}")
        payload = _read_bytes(expected_path, f"license {spdx_id}")
        _canonical_text(payload, f"license {spdx_id}")
        if hashlib.sha256(payload).hexdigest() != digest:
            raise _invalid(f"license digest mismatch for {spdx_id}")
        verified[spdx_id] = digest
        payloads[spdx_id] = payload

    canonical_catalog = (
        json.dumps(catalog, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode()
    if raw_bytes != canonical_catalog:
        raise _invalid("license catalog is not canonical JSON")

    return LicenseCatalog(
        repository=_OFFICIAL_REPOSITORY,
        commit=commit,
        digests=MappingProxyType(verified),
        payloads=MappingProxyType(payloads),
    )


def select_license(
    manifest: TemplateManifest,
    request: GenerationRequest,
) -> LicenseSelection:
    if request.profile not in manifest.profiles:
        raise _invalid(f"unknown profile: {request.profile}")
    contains_astrbot_derivative = _effective_derivative_policy(manifest, request.profile)
    if request.license not in manifest.licenses:
        raise _invalid(f"unknown license: {request.license}")
    if contains_astrbot_derivative and request.license != "AGPL-3.0-only":
        raise _invalid("an AstrBot derivative requires AGPL-3.0-only")

    catalog = verify_license_catalog(manifest)
    canonical_path = manifest.licenses[request.license]
    canonical = catalog.payloads[request.license]
    output = canonical
    if request.license == "MIT":
        if canonical.count(b"<year>") != 1 or canonical.count(b"<copyright holders>") != 1:
            raise _invalid("canonical MIT placeholders are invalid")
        output = canonical.replace(b"<year>", str(request.year).encode("ascii")).replace(
            b"<copyright holders>", request.github_owner.encode("utf-8")
        )
        if b"<year>" in output or b"<copyright holders>" in output:
            raise _invalid("MIT output contains unresolved placeholders")

    return LicenseSelection(
        spdx_id=request.license,
        canonical_source_path=canonical_path,
        canonical_sha256=catalog.digests[request.license],
        output_bytes=output,
        output_sha256=hashlib.sha256(output).hexdigest(),
    )
