"""Canonical deterministic repository-generator command line."""

# ruff: noqa: E402

from __future__ import annotations

import sys


def _lexical_search_key(value: str) -> str:
    return value.replace("\\", "/").rstrip("/").casefold()


_module_path = __file__.replace("\\", "/")
_tools_search_path = _module_path.rsplit("/", maxsplit=2)[0]
_repository_search_path = _tools_search_path.rsplit("/", maxsplit=1)[0]
sys.path[:] = [
    item
    for item in sys.path
    if item
    and _lexical_search_key(item)
    not in {
        _lexical_search_key(_tools_search_path),
        _lexical_search_key(_repository_search_path),
    }
]

import argparse
import hashlib
import os
import re
import stat
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, cast

from template_tools.errors import ManifestError, PathSafetyError, RenderError, StateError
from template_tools.jsonio import arguments_are_utf8, error_result, write_canonical_json
from template_tools.licenses import select_license
from template_tools.manifest import load_manifest
from template_tools.models import GenerationRequest, TemplateManifest
from template_tools.paths import ensure_safe_target, iter_regular_files
from template_tools.render import RenderPlan, attach_planned_files, materialize, plan_render
from template_tools.safeio import AuthorityRead, SafeReadError, read_regular_file
from template_tools.state import attach_state, build_state, parse_state

_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
_STATE_RELATIVE = Path(".2718lab") / "template-state.json"
_GIT_MODE = re.compile(rb"100(?:644|755)\Z")


@dataclass(frozen=True)
class _AuthorityEntry:
    path: str
    mode: str
    oid: str
    sha256: str


@dataclass(frozen=True)
class _SourceAuthoritySnapshot:
    repository_root: Path
    commit: str
    entries: tuple[_AuthorityEntry, ...]

    def expected_files(self, directory: Path) -> tuple[Path, ...]:
        relative_directory = _relative_authority_path(self.repository_root, directory)
        prefix = f"{relative_directory}/"
        return tuple(
            self.repository_root.joinpath(*entry.path.split("/"))
            for entry in self.entries
            if entry.path.startswith(prefix)
        )

    def read(self, path: Path, *, label: str) -> AuthorityRead:
        relative = _relative_authority_path(self.repository_root, path)
        entry = next((item for item in self.entries if item.path == relative), None)
        if entry is None:
            raise StateError("template source consumption is outside the initial authority")
        try:
            source = read_regular_file(self.repository_root, path, label=label)
        except SafeReadError:
            raise StateError("template authority cannot be read safely") from None
        if (
            _git_blob_oid(source.data) != entry.oid
            or hashlib.sha256(source.data).hexdigest() != entry.sha256
        ):
            raise StateError("template source consumption does not match initial authority")
        git_mode = 0o755 if entry.mode == "100755" else 0o644
        if os.name != "nt" and stat.S_IMODE(source.metadata.st_mode) != git_mode:
            raise StateError("template source mode does not match initial authority")
        return AuthorityRead(data=source.data, git_mode=git_mode)


class _GeneratorParser(argparse.ArgumentParser):
    json_output = False

    def error(self, message: str) -> NoReturn:
        if self.json_output:
            self.print_usage(sys.stderr)
            self.exit(2, f"{self.prog}: error: invalid command-line arguments\n")
        super().error(message)


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _year(value: str) -> int:
    try:
        year = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "year must be an integer from 1970 through 9999"
        ) from error
    if not 1970 <= year <= 9999:
        raise argparse.ArgumentTypeError("year must be an integer from 1970 through 9999")
    return year


def _parser(manifest: TemplateManifest, *, json_output: bool) -> argparse.ArgumentParser:
    parser = _GeneratorParser(
        prog="init.py",
        description="Generate one deterministic 2718lab repository tree.",
    )
    parser.json_output = json_output
    parser.add_argument("--profile", required=True, choices=sorted(manifest.profiles))
    parser.add_argument("--name", required=True)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--year", required=True, type=_year)
    parser.add_argument("--description", default="")
    parser.add_argument("--owner", default="2718labs")
    parser.add_argument("--codeowner", action="append", default=[], metavar="HANDLE")
    parser.add_argument("--license", choices=sorted(manifest.licenses), default=None)
    pack_metavar = "{" + ",".join(sorted(manifest.packs)) + "}"
    parser.add_argument("--pack", action="append", metavar=pack_metavar, default=[])
    parser.add_argument("--no-default-packs", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser


def _selected_packs(
    manifest: TemplateManifest, explicit: Sequence[str], *, no_defaults: bool
) -> tuple[str, ...]:
    selected = set(() if no_defaults else manifest.default_packs)
    explicit_casefold: set[str] = set()
    for pack in explicit:
        casefold = pack.casefold()
        if casefold in explicit_casefold:
            raise ValueError("duplicate explicit pack")
        explicit_casefold.add(casefold)
        if pack not in manifest.packs:
            raise ValueError("unknown pack")
        selected.add(pack)
    return tuple(name for name in manifest.packs if name in selected)


def _is_link_or_reparse(metadata: os.stat_result) -> bool:
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    attributes = getattr(metadata, "st_file_attributes", 0) or 0
    return stat.S_ISLNK(metadata.st_mode) or bool(attributes & reparse_flag)


def _raise_if_duplicate_target(target: Path) -> None:
    """Raise StateError only after safely observing the canonical state file."""
    try:
        absolute = Path(os.path.abspath(target))
        target_metadata = absolute.lstat()
        if _is_link_or_reparse(target_metadata) or not stat.S_ISDIR(target_metadata.st_mode):
            return
        state_parent = absolute / _STATE_RELATIVE.parent
        parent_metadata = state_parent.lstat()
        if _is_link_or_reparse(parent_metadata) or not stat.S_ISDIR(parent_metadata.st_mode):
            return
        state_path = absolute / _STATE_RELATIVE
        state_metadata = state_path.lstat()
        if _is_link_or_reparse(state_metadata) or not stat.S_ISREG(state_metadata.st_mode):
            return
        payload = read_regular_file(absolute, state_path, label="generated state").data
    except FileNotFoundError:
        return
    except (OSError, SafeReadError):
        return
    try:
        parse_state(payload)
    except StateError:
        return
    raise StateError("target already contains canonical generation state")


def _safe_initial_target(repository_root: Path, target: Path) -> Path:
    try:
        return ensure_safe_target(repository_root, target)
    except PathSafetyError:
        _raise_if_duplicate_target(target)
        raise


def _git_environment() -> dict[str, str]:
    environment = {
        key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")
    }
    environment.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_PROTOCOL_FROM_USER": "0",
            "LC_ALL": "C",
            "LANG": "C",
            "LANGUAGE": "C",
        }
    )
    return environment


def _git_safe_directory(repository_root: Path) -> str:
    try:
        raw_path = os.fspath(repository_root)
    except TypeError:
        raise StateError("template source repository path is invalid") from None
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in raw_path):
        raise StateError("template source repository path is invalid")
    try:
        safe_directory = repository_root.resolve(strict=True).as_posix()
    except (OSError, RuntimeError, ValueError):
        raise StateError("template source repository path is invalid") from None
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in safe_directory):
        raise StateError("template source repository path is invalid")
    return safe_directory


def _git(repository_root: Path, *arguments: str) -> bytes:
    safe_directory = _git_safe_directory(repository_root)
    try:
        result = subprocess.run(
            [
                "git",
                "-c",
                f"safe.directory={safe_directory}",
                "-c",
                "color.ui=false",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.untrackedCache=false",
                "-C",
                str(repository_root),
                *arguments,
            ],
            check=False,
            capture_output=True,
            env=_git_environment(),
            shell=False,
            stdin=subprocess.DEVNULL,
            text=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        raise StateError("template source repository cannot be inspected") from None
    if result.returncode != 0:
        raise StateError("template source repository cannot be verified")
    return result.stdout


def _single_git_line(payload: bytes) -> str:
    if payload.endswith(b"\r\n"):
        payload = payload[:-2]
    elif payload.endswith(b"\n"):
        payload = payload[:-1]
    if not payload or b"\n" in payload or b"\r" in payload or b"\x00" in payload:
        raise StateError("template source repository returned invalid data")
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError:
        raise StateError("template source repository returned non-UTF-8 data") from None


def _canonical_filesystem_path(path: Path) -> str:
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(path)))
    except OSError:
        raise StateError("template source repository path is invalid") from None


def _verify_local_git_repository(repository_root: Path) -> None:
    metadata_path = repository_root / ".git"
    try:
        metadata = metadata_path.lstat()
    except OSError:
        raise StateError("template source repository has no local Git metadata") from None
    if _is_link_or_reparse(metadata) or not (
        stat.S_ISDIR(metadata.st_mode) or stat.S_ISREG(metadata.st_mode)
    ):
        raise StateError("template source Git metadata is unsafe")
    top_level = Path(_single_git_line(_git(repository_root, "rev-parse", "--show-toplevel")))
    if _canonical_filesystem_path(top_level) != _canonical_filesystem_path(repository_root):
        raise StateError("template source repository root does not match Git")


def _head_commit(repository_root: Path) -> str:
    commit = _single_git_line(_git(repository_root, "rev-parse", "--verify", "HEAD^{commit}"))
    if _HEX40.fullmatch(commit) is None:
        raise StateError("template source commit cannot be verified")
    return commit


def _relative_authority_path(repository_root: Path, path: Path) -> str:
    try:
        relative = Path(os.path.abspath(path)).relative_to(Path(os.path.abspath(repository_root)))
    except (OSError, ValueError):
        raise StateError("template authority path is outside the repository") from None
    value = relative.as_posix()
    if not value or value == "." or any(part in {"", ".", ".."} for part in relative.parts):
        raise StateError("template authority path is invalid")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise StateError("template authority path is not valid UTF-8") from None
    return value


def _authority_spec(
    repository_root: Path,
    action_lock: Path,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[Path, ...], tuple[Path, ...]]:
    exact_paths = {
        repository_root / "template.yaml",
        action_lock,
    }
    directory_paths = {
        repository_root / "blueprint",
        repository_root / "tools",
    }
    exact = tuple(sorted(_relative_authority_path(repository_root, path) for path in exact_paths))
    directories = tuple(
        sorted(_relative_authority_path(repository_root, path) for path in directory_paths)
    )
    return exact, directories, tuple(exact_paths), tuple(directory_paths)


def _is_authority_path(path: str, exact: tuple[str, ...], directories: tuple[str, ...]) -> bool:
    return path in exact or any(
        path == directory or path.startswith(f"{directory}/") for directory in directories
    )


def _decode_git_path(payload: bytes) -> str:
    try:
        value = payload.decode("utf-8")
    except UnicodeDecodeError:
        raise StateError("template source repository contains a non-UTF-8 path") from None
    if (
        not value
        or value.startswith("/")
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise StateError("template source repository contains an invalid path")
    return value


def _head_authority(
    repository_root: Path,
    commit: str,
    exact: tuple[str, ...],
    directories: tuple[str, ...],
) -> dict[str, tuple[str, str]]:
    entries: dict[str, tuple[str, str]] = {}
    casefold_paths: set[str] = set()
    payload = _git(repository_root, "ls-tree", "-r", "-z", "--full-tree", commit)
    for record in payload.split(b"\x00"):
        if not record:
            continue
        header, separator, raw_path = record.partition(b"\t")
        if not separator:
            raise StateError("template source tree returned invalid data")
        path = _decode_git_path(raw_path)
        if not _is_authority_path(path, exact, directories):
            continue
        parts = header.split(b" ")
        if len(parts) != 3 or _GIT_MODE.fullmatch(parts[0]) is None or parts[1] != b"blob":
            raise StateError("template authority is not a regular Git blob")
        try:
            mode = parts[0].decode("ascii")
            oid = parts[2].decode("ascii")
        except UnicodeDecodeError:
            raise StateError("template source tree returned invalid data") from None
        if _HEX40.fullmatch(oid) is None:
            raise StateError("template authority object identifier is invalid")
        if path in entries or path.casefold() in casefold_paths:
            raise StateError("template authority contains a path collision")
        entries[path] = (mode, oid)
        casefold_paths.add(path.casefold())
    return entries


def _index_authority(
    repository_root: Path,
    exact: tuple[str, ...],
    directories: tuple[str, ...],
) -> dict[str, tuple[str, str]]:
    entries: dict[str, tuple[str, str]] = {}
    payload = _git(repository_root, "ls-files", "--stage", "-z")
    for record in payload.split(b"\x00"):
        if not record:
            continue
        header, separator, raw_path = record.partition(b"\t")
        if not separator:
            raise StateError("template source index returned invalid data")
        path = _decode_git_path(raw_path)
        if not _is_authority_path(path, exact, directories):
            continue
        parts = header.split(b" ")
        if len(parts) != 3 or _GIT_MODE.fullmatch(parts[0]) is None or parts[2] != b"0":
            raise StateError("template authority index entry is invalid")
        try:
            mode = parts[0].decode("ascii")
            oid = parts[1].decode("ascii")
        except UnicodeDecodeError:
            raise StateError("template source index returned invalid data") from None
        if _HEX40.fullmatch(oid) is None or path in entries:
            raise StateError("template authority index entry is invalid")
        entries[path] = (mode, oid)
    return entries


def _working_authority(
    repository_root: Path,
    exact_paths: tuple[Path, ...],
    directory_paths: tuple[Path, ...],
) -> dict[str, Path]:
    entries: dict[str, Path] = {}
    casefold_paths: dict[str, str] = {}
    try:
        candidates = [*exact_paths]
        for directory in directory_paths:
            candidates.extend(iter_regular_files(directory))
    except (OSError, PathSafetyError):
        raise StateError("template authority working tree is unsafe") from None
    for candidate in candidates:
        path = _relative_authority_path(repository_root, candidate)
        relative = Path(path)
        if (
            relative.parent.name == "__pycache__"
            and relative.suffix.casefold() in {".pyc", ".pyo"}
            and (
                repository_root
                / relative.parent.parent
                / f"{relative.name.split('.', maxsplit=1)[0]}.py"
            ).is_file()
        ):
            continue
        prior = casefold_paths.get(path.casefold())
        if prior is not None and prior != path:
            raise StateError("template authority contains a path collision")
        casefold_paths[path.casefold()] = path
        entries[path] = candidate
    return entries


def _git_blob_oid(payload: bytes) -> str:
    # Git SHA-1 object identity is a compatibility checksum, not a security primitive.
    digest = hashlib.sha1(usedforsecurity=False)
    digest.update(b"blob ")
    digest.update(str(len(payload)).encode("ascii"))
    digest.update(b"\x00")
    digest.update(payload)
    return digest.hexdigest()


def _capture_source_authority(repository_root: Path, action_lock: Path) -> _SourceAuthoritySnapshot:
    _verify_local_git_repository(repository_root)
    commit = _head_commit(repository_root)
    exact, directories, exact_paths, directory_paths = _authority_spec(repository_root, action_lock)
    head = _head_authority(repository_root, commit, exact, directories)
    index = _index_authority(repository_root, exact, directories)
    working = _working_authority(repository_root, exact_paths, directory_paths)
    if set(head) != set(index) or set(head) != set(working):
        raise StateError("template authority file set does not match HEAD")

    entries: list[_AuthorityEntry] = []
    for path in sorted(head):
        head_mode, head_oid = head[path]
        if index[path] != (head_mode, head_oid):
            raise StateError("template authority index does not match HEAD")
        try:
            source = read_regular_file(repository_root, working[path], label="template authority")
        except SafeReadError:
            raise StateError("template authority cannot be read safely") from None
        if _git_blob_oid(source.data) != head_oid:
            raise StateError("template authority bytes do not match HEAD")
        expected_mode = 0o755 if head_mode == "100755" else 0o644
        if os.name != "nt" and stat.S_IMODE(source.metadata.st_mode) != expected_mode:
            raise StateError("template authority mode does not match HEAD")
        entries.append(
            _AuthorityEntry(
                path=path,
                mode=head_mode,
                oid=head_oid,
                sha256=hashlib.sha256(source.data).hexdigest(),
            )
        )

    if _head_commit(repository_root) != commit:
        raise StateError("template source commit changed during inspection")
    return _SourceAuthoritySnapshot(
        repository_root=repository_root,
        commit=commit,
        entries=tuple(entries),
    )


def _generation_request(
    parser: argparse.ArgumentParser,
    manifest: TemplateManifest,
    arguments: argparse.Namespace,
) -> GenerationRequest:
    try:
        return GenerationRequest(
            profile=arguments.profile,
            repository_name=arguments.name,
            display_name=arguments.name,
            description=arguments.description,
            license=arguments.license or manifest.default_license,
            packs=_selected_packs(
                manifest,
                arguments.pack,
                no_defaults=arguments.no_default_packs,
            ),
            github_owner=arguments.owner,
            default_branch="main",
            codeowners=arguments.codeowner,
            year=arguments.year,
        )
    except ValueError as error:
        parser.error(str(error))


def _build_plan(
    manifest: TemplateManifest,
    request: GenerationRequest,
    repository_root: Path,
    *,
    template_source_commit: str,
) -> RenderPlan:
    plan = plan_render(manifest, request, repository_root)
    selection = select_license(manifest, request)
    plan = attach_planned_files(plan, (selection.as_planned_file(),))
    state = build_state(
        plan,
        manifest,
        request,
        template_source_commit=template_source_commit,
    )
    return attach_state(
        plan,
        state,
        manifest=manifest,
        request=request,
        template_source_commit=template_source_commit,
    )


def _result(plan: RenderPlan, *, status: str) -> dict[str, object]:
    if plan.state is None:
        raise StateError("generation plan has no state")
    return {
        "files": [item.output_path.as_posix() for item in plan.files],
        "license": plan.request.license,
        "packs": list(plan.request.packs),
        "profile": plan.request.profile,
        "state_sha256": plan.state.sha256,
        "status": status,
        "tree_sha256": plan.tree_sha256,
    }


def _emit(payload: dict[str, object], *, json_output: bool) -> None:
    if json_output:
        write_canonical_json(payload)
        return
    files = cast(list[object], payload["files"])
    print(f"{payload['status']}: {len(files)} files tree_sha256={payload['tree_sha256']}")


def generator_main(argv: Sequence[str] | None = None) -> int:
    """Parse inputs, build the canonical plan, and optionally publish it."""
    raw_arguments = tuple(sys.argv[1:] if argv is None else argv)
    json_output = "--json" in raw_arguments
    if not arguments_are_utf8(raw_arguments):
        if json_output:
            write_canonical_json(error_result(2, "CLI_USAGE"))
        print("usage: init.py [options]", file=sys.stderr)
        print("init.py: error: invalid command-line arguments", file=sys.stderr)
        raise SystemExit(2)
    repository_root = _repository_root()
    try:
        initial_manifest = load_manifest(repository_root / "template.yaml")
    except ManifestError as error:
        if json_output:
            write_canonical_json(error_result(10, ManifestError.code))
        print(error, file=sys.stderr)
        return 10

    parser = _parser(initial_manifest, json_output=json_output)
    try:
        arguments = parser.parse_args(raw_arguments)
        initial_request = _generation_request(parser, initial_manifest, arguments)
    except SystemExit as error:
        if error.code != 0 and json_output:
            write_canonical_json(error_result(2, "CLI_USAGE"))
        raise
    try:
        safe_target = _safe_initial_target(repository_root, arguments.target)
        source_authority = _capture_source_authority(repository_root, initial_manifest.action_lock)
        manifest = load_manifest(
            repository_root / "template.yaml",
            authority=source_authority,
        )
        request = _generation_request(parser, manifest, arguments)
        if manifest != initial_manifest or request != initial_request:
            raise StateError("template authority changed before planning")
        plan = _build_plan(
            manifest,
            request,
            repository_root,
            template_source_commit=source_authority.commit,
        )
        if _capture_source_authority(repository_root, manifest.action_lock) != source_authority:
            raise StateError("template authority changed during planning")
        status = "planned" if arguments.dry_run else "generated"
        if not arguments.dry_run:
            materialize(plan, safe_target)
        _emit(_result(plan, status=status), json_output=arguments.json_output)
        return 0
    except PathSafetyError as error:
        if json_output:
            write_canonical_json(error_result(11, PathSafetyError.code))
        print(error, file=sys.stderr)
        return 11
    except ManifestError as error:
        if json_output:
            write_canonical_json(error_result(10, ManifestError.code))
        print(error, file=sys.stderr)
        return 10
    except RenderError as error:
        if json_output:
            write_canonical_json(error_result(12, RenderError.code))
        print(error, file=sys.stderr)
        return 12
    except StateError as error:
        if json_output:
            write_canonical_json(error_result(13, StateError.code))
        print(error, file=sys.stderr)
        return 13
