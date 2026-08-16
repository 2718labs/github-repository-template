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
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import cast

from template_tools.errors import PathSafetyError, RenderError, StateError
from template_tools.models import GenerationRequest, ProfileSpec, TemplateManifest
from template_tools.paths import (
    ensure_safe_target,
    ensure_within,
    iter_regular_files,
    normalize_output_path,
)
from template_tools.safeio import SafeReadError, read_regular_file

TOKEN_PATTERN = re.compile(rb"__2718LAB_[A-Z0-9_]+__")
_LAYER_ID = re.compile(r"[a-z0-9][a-z0-9-]*\Z")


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
    request: GenerationRequest
    state: PlannedState | None = None


_PACK_PRIORITY = {"automation-max": 0, "fun": 1}
_STATE_PATH = PurePosixPath(".2718lab/template-state.json")
_SOURCE_ONLY_SENTINELS = frozenset({".2718lab-pack", ".2718lab-profile"})
_CHECK_COMMAND_TOKEN = b"__2718LAB_CHECK_COMMAND__"
_CODEOWNERS_TOKEN = b"__2718LAB_CODEOWNERS__"


def _invalid(message: str) -> RenderError:
    return RenderError(message)


def _runtime_value(value: object) -> object:
    """Erase static type knowledge for fail-closed runtime boundary checks."""
    return value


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


def _validate_token_syntax(manifest: TemplateManifest) -> None:
    if manifest.token_prefix != "__2718LAB_" or manifest.token_suffix != "__":
        raise _invalid("manifest token syntax does not match the supported renderer syntax")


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
    raw: Mapping[str, object],
    valid_layers: frozenset[str],
    tokens: Mapping[bytes, bytes],
    label: str,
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
                normalized = _render_path(raw_path, tokens).as_posix()
            except PathSafetyError as error:
                raise _invalid(f"{label}.{layer} contains an unsafe path") from error
            casefold = normalized.casefold()
            if casefold in casefold_paths:
                raise _invalid(f"{label}.{layer} contains duplicate paths")
            casefold_paths.add(casefold)
            paths.add(normalized)
        parsed[layer] = frozenset(paths)
    return parsed


def _tokens(manifest: TemplateManifest, request: GenerationRequest) -> Mapping[bytes, bytes]:
    try:
        check_command = manifest.profiles[request.profile].check_command
    except KeyError:
        raise _invalid(f"unknown profile: {request.profile}") from None
    values = {
        b"__2718LAB_REPOSITORY_NAME__": request.repository_name,
        b"__2718LAB_DISPLAY_NAME__": request.display_name,
        b"__2718LAB_DESCRIPTION__": request.description,
        b"__2718LAB_PACKAGE_IMPORT__": request.package_import,
        b"__2718LAB_LICENSE_SPDX__": request.license,
        b"__2718LAB_YEAR__": str(request.year),
        b"__2718LAB_GITHUB_OWNER__": request.github_owner,
        b"__2718LAB_DEFAULT_BRANCH__": request.default_branch,
        _CHECK_COMMAND_TOKEN: " ".join(check_command),
        _CODEOWNERS_TOKEN: " ".join(request.codeowners),
    }
    return {token: cast(str, value).encode("utf-8") for token, value in values.items()}


def _validate_manifest_token_set(
    manifest: TemplateManifest, tokens: Mapping[bytes, bytes]
) -> None:
    expected = tuple(sorted(token.decode("ascii") for token in tokens))
    if manifest.tokens != expected:
        raise _invalid("manifest token set does not match renderer token set")


def _replace_tokens(value: bytes, tokens: Mapping[bytes, bytes], label: str) -> bytes:
    def replacement(match: re.Match[bytes]) -> bytes:
        token = match.group(0)
        if token not in tokens:
            raise _invalid(f"unresolved token in {label}")
        if token == _CODEOWNERS_TOKEN and not tokens[token]:
            raise _invalid("CODEOWNERS token requires at least one explicit --codeowner")
        return tokens[token]

    rendered = TOKEN_PATTERN.sub(replacement, value)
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


def _read_source(
    manifest: TemplateManifest, root: Path, source: Path
) -> tuple[bytes, int]:
    if manifest.source_authority is not None:
        result = manifest.source_authority.read(source, label="source")
        return result.data, result.git_mode
    try:
        result = read_regular_file(root, source, label="source")
    except SafeReadError as error:
        raise _invalid(str(error)) from None
    return result.data, stat.S_IMODE(result.metadata.st_mode)


def _source_relative(root: Path, source: Path) -> str:
    try:
        return Path(os.path.abspath(source)).relative_to(Path(os.path.abspath(root))).as_posix()
    except (OSError, ValueError):
        raise StateError("selected layer source is outside the initial authority") from None


def _validate_selected_layer_source_set(
    manifest: TemplateManifest,
    root: Path,
    layer_path: Path,
    observed: list[Path],
) -> None:
    authority = manifest.source_authority
    if authority is None:
        return
    expected_files = getattr(authority, "expected_files", None)
    if not callable(expected_files):
        raise StateError("initial authority has no selected-layer entry set")
    expected = cast(tuple[Path, ...], expected_files(layer_path))
    expected_paths = tuple(sorted(_source_relative(root, source) for source in expected))
    observed_paths = tuple(sorted(_source_relative(root, source) for source in observed))
    if observed_paths != expected_paths:
        raise StateError("selected layer source set does not match initial authority")


def _reject_binary_tokens(raw: bytes) -> None:
    for match in TOKEN_PATTERN.finditer(raw):
        token = match.group(0)
        if token == _CODEOWNERS_TOKEN:
            raise _invalid("CODEOWNERS token requires at least one explicit --codeowner")
        raise _invalid("unresolved token in binary content")


def _render_content(
    raw: bytes,
    output_path: PurePosixPath,
    tokens: Mapping[bytes, bytes],
    manifest: TemplateManifest,
) -> tuple[bool, bytes]:
    suffix = output_path.suffix.casefold()
    if suffix in manifest.binary_extensions:
        _reject_binary_tokens(raw)
        return True, raw
    if suffix in manifest.text_extensions:
        if b"\x00" in raw:
            raise _invalid("declared text content contains NUL bytes")
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            raise _invalid("declared text content is not UTF-8") from None
        rendered = _replace_tokens(raw, tokens, "text content")
        return False, rendered.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    binary = b"\x00" in raw
    if not binary:
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            binary = True
    if binary:
        _reject_binary_tokens(raw)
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
    _validate_token_syntax(manifest)
    _validate_layer_namespaces(manifest)
    layer_specs = _layers(manifest, request, root)
    valid_policy_layers = frozenset({"core", *manifest.profiles, *manifest.packs})
    tokens = _tokens(manifest, request)
    _validate_manifest_token_set(manifest, tokens)
    overrides = _policy(
        manifest.allowed_overrides, valid_policy_layers, tokens, "allowed_overrides"
    )
    removals = _policy(manifest.removals, valid_policy_layers, tokens, "removals")

    planned: dict[str, PlannedFile] = {}
    casefold_paths: dict[str, str] = {}
    removals_applied: set[str] = set()
    for layer_name, layer_path in layer_specs:
        if layer_name not in removals_applied:
            for removal in removals.get(layer_name, frozenset()):
                if removal not in planned:
                    raise _invalid(f"stale removal in layer {layer_name}: {removal}")
                del planned[removal]
                del casefold_paths[removal.casefold()]
            removals_applied.add(layer_name)

        ensure_within(root, layer_path)
        sources = iter_regular_files(layer_path)
        _validate_selected_layer_source_set(manifest, root, layer_path, sources)
        for source in sources:
            raw, source_mode = _read_source(manifest, root, source)
            if source.name in _SOURCE_ONLY_SENTINELS:
                continue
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
            binary, rendered = _render_content(raw, output_path, tokens, manifest)
            mode = 0o755 if source_mode == 0o755 else 0o644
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
    plan = RenderPlan(
        files=files,
        tree_sha256=_tree_sha256(files),
        repository_root=root,
        request=request,
    )
    validate_render_plan(plan)
    return plan


def attach_planned_files(
    plan: RenderPlan, additions: tuple[PlannedFile, ...]
) -> RenderPlan:
    """Attach ordinary planned files after strict validation."""
    if plan.state is not None:
        raise _invalid("cannot attach ordinary files after state")
    raw_additions = _runtime_value(additions)
    if not isinstance(raw_additions, tuple) or any(
        not isinstance(item, PlannedFile) for item in cast(tuple[object, ...], raw_additions)
    ):
        raise _invalid("additions must be a tuple of planned files")
    if not raw_additions:
        raise _invalid("additions must not be empty")
    existing = validate_render_plan(plan)
    validated_additions = cast(tuple[PlannedFile, ...], raw_additions)
    files = tuple(
        sorted((*existing, *validated_additions), key=lambda item: item.output_path.as_posix())
    )
    tree_sha256 = _tree_sha256(files)
    combined = replace(plan, files=files, tree_sha256=tree_sha256)
    validate_render_plan(combined)
    return combined


def _lexically_within(root: Path, candidate: Path) -> bool:
    if not root.is_absolute() or not candidate.is_absolute():
        return False
    if any(part in {".", ".."} for part in (*root.parts, *candidate.parts)):
        return False
    try:
        common = os.path.commonpath((str(root), str(candidate)))
    except ValueError:
        return False
    return os.path.normcase(os.path.normpath(common)) == os.path.normcase(
        os.path.normpath(str(root))
    )


def _validate_ordinary_files(
    files: object, tree_sha256: object, repository_root: Path
) -> tuple[PlannedFile, ...]:
    if not isinstance(files, tuple):
        raise _invalid("plan files must be a tuple")
    planned_files: list[PlannedFile] = []
    previous = ""
    casefold_paths: set[str] = set()
    state_path = _STATE_PATH.as_posix().casefold()
    for raw_item in cast(tuple[object, ...], files):
        if not isinstance(raw_item, PlannedFile):
            raise _invalid("plan contains a non-planned file")
        item = raw_item
        raw_source_path = _runtime_value(item.source_path)
        if type(raw_source_path) is not type(Path()):
            raise _invalid("plan contains a non-Path source")
        source_path = raw_source_path
        if not _lexically_within(repository_root, source_path):
            raise _invalid("plan source is outside the repository root")
        raw_source_layer = _runtime_value(item.source_layer)
        if (
            not isinstance(raw_source_layer, str)
            or not raw_source_layer.isascii()
            or _LAYER_ID.fullmatch(raw_source_layer) is None
        ):
            raise _invalid("plan source layer is not a canonical ASCII id")
        if type(_runtime_value(item.binary)) is not bool:
            raise _invalid("plan binary flag must be a boolean")
        raw_output_path = _runtime_value(item.output_path)
        if not isinstance(raw_output_path, PurePosixPath):
            raise _invalid("plan contains a non-path output")
        try:
            normalized = normalize_output_path(raw_output_path.as_posix())
        except PathSafetyError:
            raise _invalid("plan contains an unsafe output path") from None
        if normalized != raw_output_path:
            raise _invalid("plan contains a non-normalized output path")
        output = normalized.as_posix()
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
        output_casefold = output.casefold()
        if (
            state_path == output_casefold
            or state_path.startswith(f"{output_casefold}/")
            or output_casefold.startswith(f"{state_path}/")
        ):
            raise _invalid("ordinary files collide with reserved state path")
        casefold_paths.add(output_casefold)
        if item.mode not in {0o644, 0o755}:
            raise _invalid("plan contains a non-canonical file mode")
        raw_payload = _runtime_value(item.rendered_bytes)
        if not isinstance(raw_payload, bytes):
            raise _invalid("plan contains a non-bytes payload")
        if hashlib.sha256(raw_payload).hexdigest() != item.sha256:
            raise _invalid(f"planned file hash mismatch: {output}")
        if TOKEN_PATTERN.search(raw_payload) is not None:
            raise _invalid(f"planned file contains an unresolved token: {output}")
        planned_files.append(item)
    result = tuple(planned_files)
    if _tree_sha256(result) != tree_sha256:
        raise _invalid("plan tree hash mismatch")
    return result


def validate_render_plan(
    plan: RenderPlan, *, require_state: bool = False
) -> tuple[PlannedFile, ...]:
    """Validate every runtime field consumed by planning, state, and materialization."""
    raw_root = _runtime_value(plan.repository_root)
    if type(raw_root) is not type(Path()) or not raw_root.is_absolute():
        raise _invalid("plan repository root must be an absolute Path")
    files = _validate_ordinary_files(plan.files, plan.tree_sha256, raw_root)
    if require_state and plan.state is None:
        raise _invalid("state payload required for materialization")
    if plan.state is not None and (
        type(_runtime_value(plan.state.rendered_bytes)) is not bytes
        or hashlib.sha256(plan.state.rendered_bytes).hexdigest() != plan.state.sha256
    ):
        raise _invalid("state payload hash mismatch")
    return files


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
    validate_render_plan(plan, require_state=True)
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
