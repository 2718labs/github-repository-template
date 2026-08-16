"""Fail-closed path validation for repository-template generation."""

import os
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath

from template_tools.errors import PathSafetyError

_WINDOWS_FORBIDDEN_COMPONENT_CHARACTERS = frozenset('<>:"\\|?*')
_WINDOWS_DEVICE_BASENAMES = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        "conin$",
        "conout$",
        *(f"com{number}" for number in range(1, 10)),
        *(f"lpt{number}" for number in range(1, 10)),
    }
)


def _unsafe(category: str) -> PathSafetyError:
    """Return an error which identifies a category without disclosing a path."""
    return PathSafetyError(f"unsafe path: {category}")


def _lstat(path: Path, category: str) -> os.stat_result:
    """Read metadata without following the final link and normalize OS failures."""
    try:
        return path.lstat()
    except OSError as error:
        raise _unsafe(category) from error


def _is_link_or_reparse(metadata: os.stat_result) -> bool:
    """Detect symlinks and the reparse points exposed by the current stdlib."""
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    file_attributes = getattr(metadata, "st_file_attributes", 0)
    return stat.S_ISLNK(metadata.st_mode) or bool(file_attributes & reparse_flag)


def _is_within(root: Path, candidate: Path) -> bool:
    """Compare paths with commonpath, including Windows drive boundaries."""
    try:
        common = os.path.commonpath((str(root), str(candidate)))
    except ValueError:
        return False
    normalized_common = os.path.normcase(os.path.normpath(common))
    normalized_root = os.path.normcase(os.path.normpath(str(root)))
    return normalized_common == normalized_root


def _real_directory(path: Path, category: str) -> None:
    """Require a non-link directory without relying on Path.is_dir following it."""
    metadata = _lstat(path, category)
    if _is_link_or_reparse(metadata) or not stat.S_ISDIR(metadata.st_mode):
        raise _unsafe(category)


def _validate_lexical_path(path: Path, category: str, *, allow_missing_leaf: bool) -> Path:
    """Reject linked ancestors before resolution can erase their lexical identity."""
    if any(component in {".", ".."} for component in path.parts):
        raise _unsafe(category)
    try:
        absolute = Path(os.path.abspath(path))
    except OSError as error:
        raise _unsafe(category) from error

    anchor = Path(absolute.anchor)
    if not absolute.anchor:
        raise _unsafe(category)
    _real_directory(anchor, category)
    components = absolute.parts[1:]
    current = anchor
    for index, component in enumerate(components):
        current = current / component
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            if allow_missing_leaf and index == len(components) - 1:
                return absolute
            raise _unsafe(category) from None
        except OSError as error:
            raise _unsafe(category) from error
        if _is_link_or_reparse(metadata):
            raise _unsafe(category)
        if index < len(components) - 1 and not stat.S_ISDIR(metadata.st_mode):
            raise _unsafe(category)
    return absolute


def _require_string(value: object) -> str:
    """Keep the runtime public boundary strict despite static annotations."""
    if not isinstance(value, str):
        raise _unsafe("output syntax")
    return value


def ensure_safe_target(repo_root: Path, target: Path) -> Path:
    """Return an absolute target only when it is outside source roots and empty or absent."""
    lexical_root = _validate_lexical_path(repo_root, "repository root", allow_missing_leaf=False)
    lexical_target = _validate_lexical_path(target, "target", allow_missing_leaf=True)
    _real_directory(lexical_root, "repository root")
    try:
        resolved_root = lexical_root.resolve(strict=False)
        resolved_target = lexical_target.resolve(strict=False)
    except OSError as error:
        raise _unsafe("target resolution") from error

    if _is_within(resolved_root, resolved_target) or _is_within(resolved_target, resolved_root):
        raise _unsafe("target overlaps repository")

    try:
        target_metadata = lexical_target.lstat()
    except FileNotFoundError:
        _real_directory(lexical_target.parent, "target parent")
    except OSError as error:
        raise _unsafe("target") from error
    else:
        if _is_link_or_reparse(target_metadata) or not stat.S_ISDIR(target_metadata.st_mode):
            raise _unsafe("target")
        try:
            next(lexical_target.iterdir())
        except StopIteration:
            pass
        except OSError as error:
            raise _unsafe("target") from error
        else:
            raise _unsafe("target is not empty")

    return resolved_target


def normalize_output_path(value: str) -> PurePosixPath:
    """Reject absolute, drive-qualified, empty, dot, parent, and NUL-containing paths."""
    value = _require_string(value)
    if not value.strip() or "\x00" in value:
        raise _unsafe("output syntax")
    if "\\" in value:
        raise _unsafe("output syntax")
    segments = value.split("/")
    if any(segment in {"", ".", ".."} for segment in segments):
        raise _unsafe("output syntax")
    for segment in segments:
        if (
            any(character in _WINDOWS_FORBIDDEN_COMPONENT_CHARACTERS for character in segment)
            or any(ord(character) < 32 for character in segment)
            or segment.endswith((".", " "))
        ):
            raise _unsafe("output syntax")
        device_basename = segment.split(".", maxsplit=1)[0].rstrip(" ").casefold()
        if device_basename in _WINDOWS_DEVICE_BASENAMES:
            raise _unsafe("output syntax")

    windows_path = PureWindowsPath(value)
    posix_path = PurePosixPath(value)
    if windows_path.drive or windows_path.root or posix_path.is_absolute():
        raise _unsafe("output syntax")
    return posix_path


def ensure_within(root: Path, candidate: Path) -> Path:
    """Resolve both paths and reject candidates not contained by root."""
    lexical_root = _validate_lexical_path(root, "allowed root", allow_missing_leaf=False)
    lexical_candidate = _validate_lexical_path(candidate, "candidate", allow_missing_leaf=True)
    try:
        resolved_root = lexical_root.resolve(strict=False)
        resolved_candidate = lexical_candidate.resolve(strict=False)
    except OSError as error:
        raise _unsafe("containment resolution") from error
    if not _is_within(resolved_root, resolved_candidate):
        raise _unsafe("outside allowed root")
    return resolved_candidate


def iter_regular_files(layer: Path) -> list[Path]:
    """Return sorted regular files and reject symlinks or special files."""
    lexical_layer = _validate_lexical_path(layer, "layer root", allow_missing_leaf=False)
    _real_directory(lexical_layer, "layer root")
    try:
        root = lexical_layer.resolve(strict=False)
    except OSError as error:
        raise _unsafe("layer resolution") from error

    discovered: list[Path] = []
    pending = [root]
    while pending:
        directory = pending.pop()
        _real_directory(directory, "layer entry")
        try:
            with os.scandir(directory) as entries:
                children = sorted(entries, key=lambda entry: entry.name)
        except OSError as error:
            raise _unsafe("layer entry") from error
        for entry in children:
            try:
                metadata = entry.stat(follow_symlinks=False)
            except OSError as error:
                raise _unsafe("layer entry") from error
            if _is_link_or_reparse(metadata):
                raise _unsafe("layer link")
            child = directory / entry.name
            if stat.S_ISDIR(metadata.st_mode):
                pending.append(child)
            elif stat.S_ISREG(metadata.st_mode):
                discovered.append(child)
            else:
                raise _unsafe("layer special file")

    keyed_files: list[tuple[str, Path]] = []
    seen_casefold_keys: set[str] = set()
    for path in discovered:
        relative = path.relative_to(root).as_posix()
        collision_key = relative.casefold()
        if collision_key in seen_casefold_keys:
            raise _unsafe("layer casefold collision")
        seen_casefold_keys.add(collision_key)
        keyed_files.append((relative, path))
    keyed_files.sort(key=lambda item: item[0])
    return [path for _, path in keyed_files]
