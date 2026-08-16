"""Deterministic layer planning and atomic materialization."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import cast

from template_tools.errors import PathSafetyError, RenderError
from template_tools.models import GenerationRequest, ProfileSpec, TemplateManifest
from template_tools.paths import (
    ensure_safe_target,
    ensure_within,
    iter_regular_files,
    normalize_output_path,
)

TOKEN_PATTERN = re.compile(rb"__2718LAB_[A-Z0-9_]+__")


@dataclass(frozen=True)
class PlannedFile:
    """One immutable rendered file in a generation plan."""

    output_path: PurePosixPath
    source_path: Path
    source_layer: str
    mode: int
    binary: bool
    rendered_bytes: bytes
    sha256: str


@dataclass(frozen=True)
class PlannedState:
    """One immutable generated state payload kept outside the ordinary tree."""

    rendered_bytes: bytes
    sha256: str


@dataclass(frozen=True)
class RenderPlan:
    """A fully validated immutable output tree plan."""

    files: tuple[PlannedFile, ...]
    tree_sha256: str
    repository_root: Path
    state: PlannedState | None = None


_PACK_PRIORITY = {"automation-max": 0, "fun": 1}
_STATE_PATH = PurePosixPath(".2718lab/template-state.json")


def _invalid(message: str) -> RenderError:
    return RenderError(message)


def _validate_layer_namespaces(manifest: TemplateManifest) -> None:
    seen: dict[str, str] = {"core": "reserved core"}
    for category, names in (("profile", manifest.profiles), ("pack", manifest.packs)):
        for name in names:
            if not name.isascii():
                raise _invalid(f"{category} layer id must use ASCII: {name}")
            canonical = name.casefold()
            if canonical == "core":
                raise _invalid(f"reserved layer id used by {category}: {name}")
            previous = seen.get(canonical)
            if previous is not None:
                raise _invalid(
                    f"ambiguous layer id across {previous} and {category}: {name}"
                )
            seen[canonical] = category


def _profile_order(profiles: Mapping[str, ProfileSpec], selected: str) -> tuple[str, ...]:
    if selected not in profiles:
        raise _invalid(f"unknown profile: {selected}")
    state: dict[str, int] = {}
    order: list[str] = []
    stack: list[tuple[str, bool]] = [(selected, False)]
    while stack:
        name, finish = stack.pop()
        if name not in profiles:
            raise _invalid(f"unknown inherited profile: {name}")
        current = state.get(name, 0)
        if finish:
            if current != 2:
                state[name] = 2
                order.append(name)
            continue
        if current == 1:
            raise _invalid(f"profile inheritance cycle: {name}")
        if current == 2:
            continue
        state[name] = 1
        stack.append((name, True))
        for parent in reversed(profiles[name].extends):
            parent_state = state.get(parent, 0)
            if parent_state == 1:
                raise _invalid(f"profile inheritance cycle: {parent}")
            if parent_state != 2:
                stack.append((parent, False))
    return tuple(order)


def _policy(
    raw: Mapping[str, object], valid_layers: frozenset[str], label: str
) -> dict[str, frozenset[str]]:
    parsed: dict[str, frozenset[str]] = {}
    for layer, raw_paths in raw.items():
        if layer not in valid_layers:
            raise _invalid(f"unknown policy layer in {label}: {layer}")
        if not isinstance(raw_paths, (list, tuple)):
            raise _invalid(f"{label}.{layer} must be an array of paths")
        paths: set[str] = set()
        casefold_paths: set[str] = set()
        for raw_path in cast(list[object] | tuple[object, ...], raw_paths):
            if not isinstance(raw_path, str):
                raise _invalid(f"{label}.{layer} contains a non-string path")
            try:
                normalized = normalize_output_path(raw_path).as_posix()
            except PathSafetyError as error:
                raise _invalid(f"{label}.{layer} contains an unsafe path") from error
            casefold = normalized.casefold()
            if casefold in casefold_paths:
                raise _invalid(f"{label}.{layer} contains duplicate paths")
            casefold_paths.add(casefold)
            paths.add(normalized)
        parsed[layer] = frozenset(paths)
    return parsed


def _tokens(request: GenerationRequest) -> Mapping[bytes, bytes]:
    values = {
        b"__2718LAB_REPOSITORY_NAME__": request.repository_name,
        b"__2718LAB_DISPLAY_NAME__": request.display_name,
        b"__2718LAB_DESCRIPTION__": request.description,
        b"__2718LAB_PACKAGE_IMPORT__": request.package_import,
        b"__2718LAB_LICENSE_SPDX__": request.license,
        b"__2718LAB_YEAR__": str(request.year),
        b"__2718LAB_GITHUB_OWNER__": request.github_owner,
        b"__2718LAB_DEFAULT_BRANCH__": request.default_branch,
    }
    return {token: cast(str, value).encode("utf-8") for token, value in values.items()}


def _replace_tokens(value: bytes, tokens: Mapping[bytes, bytes], label: str) -> bytes:
    rendered = value
    for token, replacement in tokens.items():
        rendered = rendered.replace(token, replacement)
    if TOKEN_PATTERN.search(rendered) is not None:
        raise _invalid(f"unresolved token in {label}")
    return rendered


def _render_path(relative: str, tokens: Mapping[bytes, bytes]) -> PurePosixPath:
    rendered = _replace_tokens(relative.encode("utf-8"), tokens, "output path")
    try:
        value = rendered.decode("utf-8")
        return normalize_output_path(value)
    except (UnicodeDecodeError, PathSafetyError) as error:
        raise _invalid("rendered output path is invalid") from error


def _render_content(source: Path, tokens: Mapping[bytes, bytes]) -> tuple[bool, bytes]:
    try:
        raw = source.read_bytes()
    except OSError as error:
        raise _invalid("source file cannot be read") from error
    binary = b"\x00" in raw
    if not binary:
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            binary = True
    if binary:
        if TOKEN_PATTERN.search(raw) is not None:
            raise _invalid("unresolved token in binary content")
        return True, raw
    rendered = _replace_tokens(raw, tokens, "text content")
    return False, rendered.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _tree_sha256(files: tuple[PlannedFile, ...]) -> str:
    description = [
        {"mode": item.mode, "path": item.output_path.as_posix(), "sha256": item.sha256}
        for item in files
    ]
    encoded = json.dumps(
        description, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _layers(
    manifest: TemplateManifest, request: GenerationRequest, root: Path
) -> tuple[tuple[str, Path], ...]:
    profile_names = _profile_order(manifest.profiles, request.profile)
    for pack in request.packs:
        if pack not in manifest.packs:
            raise _invalid(f"unknown pack: {pack}")
    pack_names = tuple(
        sorted(request.packs, key=lambda name: (_PACK_PRIORITY.get(name, 2), name))
    )
    layers: list[tuple[str, Path]] = [("core", root / "blueprint" / "core")]
    seen_layer_paths: set[str] = set()
    for profile_name in profile_names:
        for layer in manifest.profiles[profile_name].layers:
            key = os.path.normcase(os.path.normpath(str(layer.path)))
            if key not in seen_layer_paths:
                seen_layer_paths.add(key)
                layers.append((profile_name, layer.path))
    for pack_name in pack_names:
        for layer in manifest.packs[pack_name].layers:
            key = os.path.normcase(os.path.normpath(str(layer.path)))
            if key not in seen_layer_paths:
                seen_layer_paths.add(key)
                layers.append((pack_name, layer.path))
    return tuple(layers)


def plan_render(
    manifest: TemplateManifest, request: GenerationRequest, repo_root: Path
) -> RenderPlan:
    """Plan a deterministic render without writing to the filesystem."""
    try:
        root = repo_root.resolve(strict=False)
    except OSError as error:
        raise _invalid("repository root cannot be resolved") from error
    if root != manifest.repository_root.resolve(strict=False):
        raise _invalid("repository root does not match manifest")
    _validate_layer_namespaces(manifest)
    layer_specs = _layers(manifest, request, root)
    valid_policy_layers = frozenset({"core", *manifest.profiles, *manifest.packs})
    overrides = _policy(manifest.allowed_overrides, valid_policy_layers, "allowed_overrides")
    removals = _policy(manifest.removals, valid_policy_layers, "removals")
    tokens = _tokens(request)

    planned: dict[str, PlannedFile] = {}
    casefold_paths: dict[str, str] = {}
    for layer_name, layer_path in layer_specs:
        for removal in removals.get(layer_name, frozenset()):
            if removal not in planned:
                raise _invalid(f"stale removal in layer {layer_name}: {removal}")
            del planned[removal]
            del casefold_paths[removal.casefold()]

        ensure_within(root, layer_path)
        for source in iter_regular_files(layer_path):
            relative = source.relative_to(layer_path.resolve(strict=False)).as_posix()
            output_path = _render_path(relative, tokens)
            output = output_path.as_posix()
            casefold = output.casefold()
            if casefold == _STATE_PATH.as_posix().casefold():
                raise _invalid(f"reserved state path generated by layer {layer_name}")
            if any(
                casefold.startswith(f"{existing}/")
                or existing.startswith(f"{casefold}/")
                for existing in casefold_paths
            ):
                raise _invalid(f"file-directory collision: {output}")
            prior_case = casefold_paths.get(casefold)
            if prior_case is not None and prior_case != output:
                raise _invalid(f"case-insensitive collision: {prior_case} and {output}")
            if output in planned:
                if planned[output].source_layer == layer_name:
                    raise _invalid(f"duplicate output in layer {layer_name}: {output}")
                if output not in overrides.get(layer_name, frozenset()):
                    raise _invalid(f"undeclared collision in layer {layer_name}: {output}")
            binary, rendered = _render_content(source, tokens)
            try:
                source_mode = stat.S_IMODE(source.lstat().st_mode)
            except OSError as error:
                raise _invalid("source mode cannot be read") from error
            mode = 0o755 if source_mode & 0o111 else 0o644
            digest = hashlib.sha256(rendered).hexdigest()
            planned[output] = PlannedFile(
                output_path=output_path,
                source_path=source,
                source_layer=layer_name,
                mode=mode,
                binary=binary,
                rendered_bytes=rendered,
                sha256=digest,
            )
            casefold_paths[casefold] = output

    files = tuple(planned[path] for path in sorted(planned))
    return RenderPlan(files=files, tree_sha256=_tree_sha256(files), repository_root=root)


def _validate_plan(plan: RenderPlan) -> None:
    previous = ""
    casefold_paths: set[str] = set()
    for item in plan.files:
        output = normalize_output_path(item.output_path.as_posix()).as_posix()
        if previous and output <= previous:
            raise _invalid("plan paths are not strictly sorted")
        previous = output
        if output.casefold() in casefold_paths:
            raise _invalid("plan contains a case-insensitive collision")
        if any(
            output.casefold().startswith(f"{existing}/")
            or existing.startswith(f"{output.casefold()}/")
            for existing in casefold_paths
        ):
            raise _invalid("plan contains a file-directory collision")
        casefold_paths.add(output.casefold())
        if item.mode not in {0o644, 0o755}:
            raise _invalid("plan contains a non-canonical file mode")
        if hashlib.sha256(item.rendered_bytes).hexdigest() != item.sha256:
            raise _invalid(f"planned file hash mismatch: {output}")
    if _tree_sha256(plan.files) != plan.tree_sha256:
        raise _invalid("plan tree hash mismatch")
    if plan.state is not None:
        state_path = _STATE_PATH.as_posix().casefold()
        if any(
            state_path == output
            or state_path.startswith(f"{output}/")
            or output.startswith(f"{state_path}/")
            for output in casefold_paths
        ):
            raise _invalid("ordinary files collide with reserved state path")
        if hashlib.sha256(plan.state.rendered_bytes).hexdigest() != plan.state.sha256:
            raise _invalid("state payload hash mismatch")


def _remove_staging(staging: Path, parent: Path, prefix: str) -> None:
    try:
        safe = staging.parent.resolve(strict=False) == parent.resolve(strict=False)
    except OSError:
        safe = False
    if not safe or not staging.name.startswith(prefix):
        raise _invalid("refusing to clean an unowned staging directory")
    shutil.rmtree(staging)


def materialize(plan: RenderPlan, target: Path) -> None:
    """Atomically publish a previously validated render plan."""
    safe_target = ensure_safe_target(plan.repository_root, target)
    if safe_target.exists():
        try:
            safe_target.rmdir()
        except OSError as error:
            raise _invalid("empty target could not be removed") from error
    _validate_plan(plan)

    prefix = f".{safe_target.name}.2718lab-"
    staging = Path(tempfile.mkdtemp(prefix=prefix, dir=safe_target.parent))
    published = False
    try:
        for item in plan.files:
            normalized = normalize_output_path(item.output_path.as_posix())
            destination = staging.joinpath(*normalized.parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(item.rendered_bytes)
            if os.name != "nt":
                destination.chmod(item.mode)
            if hashlib.sha256(destination.read_bytes()).hexdigest() != item.sha256:
                raise _invalid(f"written file hash mismatch: {normalized.as_posix()}")
        if plan.state is not None:
            state_destination = staging.joinpath(*_STATE_PATH.parts)
            state_destination.parent.mkdir(parents=True, exist_ok=True)
            state_destination.write_bytes(plan.state.rendered_bytes)
            if os.name != "nt":
                state_destination.chmod(0o644)
            if (
                hashlib.sha256(state_destination.read_bytes()).hexdigest()
                != plan.state.sha256
            ):
                raise _invalid("written state hash mismatch")
        staging.rename(safe_target)
        published = True
    except Exception:
        if staging.exists():
            _remove_staging(staging, safe_target.parent, prefix)
        raise
    finally:
        if not published and staging.exists():
            _remove_staging(staging, safe_target.parent, prefix)
