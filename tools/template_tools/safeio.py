"""Ancestor-fenced, fail-closed reads for immutable template inputs."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class SafeReadError(RuntimeError):
    """A path or file identity changed across a guarded read."""


@dataclass(frozen=True)
class SafeRead:
    """Bytes and opened-file metadata returned only after all fences pass."""

    data: bytes
    metadata: os.stat_result


@dataclass(frozen=True)
class AuthorityRead:
    """Bytes plus the canonical Git mode proven by a source authority."""

    data: bytes
    git_mode: int


class AuthorityReader(Protocol):
    """Structural interface used by manifest, renderer, license, and state consumers."""

    def read(self, path: Path, *, label: str) -> AuthorityRead:
        """Read one live source and prove its bytes against the initial authority."""
        ...


def _failure(label: str, reason: str) -> SafeReadError:
    return SafeReadError(f"{label} {reason}")


def _is_link_or_reparse(metadata: os.stat_result) -> bool:
    attributes = getattr(metadata, "st_file_attributes", 0) or 0
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    return stat.S_ISLNK(metadata.st_mode) or bool(attributes & reparse_flag)


def _file_identity(metadata: os.stat_result) -> tuple[int, int, int, int, int]:
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_mode,
    )


def _directory_identity(metadata: os.stat_result) -> tuple[int, int, int, int]:
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        getattr(metadata, "st_file_attributes", 0) or 0,
    )


def _absolute_lexical(path: Path, label: str) -> Path:
    if any(part in {".", ".."} for part in path.parts):
        raise _failure(label, "path is unsafe")
    try:
        absolute = Path(os.path.abspath(path))
    except OSError as error:
        raise _failure(label, "path is unsafe") from error
    if not absolute.anchor:
        raise _failure(label, "path is unsafe")
    return absolute


def _within(root: Path, candidate: Path) -> bool:
    try:
        common = os.path.commonpath((str(root), str(candidate)))
    except ValueError:
        return False
    return os.path.normcase(os.path.normpath(common)) == os.path.normcase(
        os.path.normpath(str(root))
    )


def _ancestor_snapshot(path: Path, label: str) -> tuple[tuple[str, tuple[int, int, int, int]], ...]:
    """Snapshot every lexical directory from the filesystem anchor to the leaf parent."""
    anchor = Path(path.anchor)
    directories = (
        anchor,
        *(anchor.joinpath(*path.parts[1:index]) for index in range(2, len(path.parts))),
    )
    snapshots: list[tuple[str, tuple[int, int, int, int]]] = []
    for current in directories:
        try:
            metadata = current.lstat()
        except OSError as error:
            raise _failure(label, "ancestor cannot be inspected") from error
        if _is_link_or_reparse(metadata) or not stat.S_ISDIR(metadata.st_mode):
            raise _failure(label, "ancestor is a link or reparse point")
        snapshots.append(
            (
                os.path.normcase(os.path.normpath(str(current))),
                _directory_identity(metadata),
            )
        )
    return tuple(snapshots)


def read_regular_file(root: Path, path: Path, *, label: str) -> SafeRead:
    """Read a regular file only while its complete lexical ancestor chain stays stable.

    The Python stdlib cannot portably hold and traverse directory handles on every
    supported platform. A hostile swap-and-restore completed wholly between the two
    chain snapshots is therefore outside this portable boundary. Any observable
    ancestor or leaf drift fails closed, and bytes are never returned before the
    post-read chain snapshot succeeds.
    """
    lexical_root = _absolute_lexical(root, label)
    lexical_path = _absolute_lexical(path, label)
    if lexical_path == lexical_root or not _within(lexical_root, lexical_path):
        raise _failure(label, "path is outside the allowed root")

    chain_before = _ancestor_snapshot(lexical_path, label)
    try:
        before = lexical_path.lstat()
        if _is_link_or_reparse(before) or not stat.S_ISREG(before.st_mode):
            raise _failure(label, "is not a regular non-link file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(lexical_path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if _is_link_or_reparse(opened) or not stat.S_ISREG(opened.st_mode):
                raise _failure(label, "opened object is not a regular non-link file")
            if _file_identity(before) != _file_identity(opened):
                raise _failure(label, "identity changed before open")
            payload = stream.read()
            after = os.fstat(stream.fileno())
            if _is_link_or_reparse(after) or not stat.S_ISREG(after.st_mode):
                raise _failure(label, "changed type during read")
            if _file_identity(opened) != _file_identity(after):
                raise _failure(label, "identity changed during read")
        rebound = lexical_path.lstat()
        if _is_link_or_reparse(rebound) or _file_identity(opened) != _file_identity(rebound):
            raise _failure(label, "identity changed after read")
        chain_after = _ancestor_snapshot(lexical_path, label)
    except SafeReadError:
        raise
    except OSError as error:
        raise _failure(label, "cannot be read") from error
    if chain_before != chain_after:
        raise _failure(label, "ancestor identity changed during read")
    return SafeRead(data=payload, metadata=opened)
