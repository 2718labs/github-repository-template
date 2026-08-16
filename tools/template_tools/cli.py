"""Canonical deterministic repository-generator command line."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn, cast

from template_tools.errors import ManifestError, PathSafetyError, RenderError, StateError
from template_tools.licenses import select_license
from template_tools.manifest import load_manifest
from template_tools.models import GenerationRequest, TemplateManifest
from template_tools.paths import ensure_safe_target
from template_tools.render import RenderPlan, attach_planned_files, materialize, plan_render
from template_tools.safeio import SafeReadError, read_regular_file
from template_tools.state import attach_state, build_state, parse_state

_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
_STATE_RELATIVE = Path(".2718lab") / "template-state.json"


def _json_line(payload: dict[str, object]) -> None:
    line = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8") + b"\n"
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()


def _error_result(code: int, error: str) -> dict[str, object]:
    return {"code": code, "error": error, "status": "error"}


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
    parser.add_argument("--license", choices=sorted(manifest.licenses), default=None)
    parser.add_argument("--pack", action="append", choices=sorted(manifest.packs), default=[])
    parser.add_argument("--no-default-packs", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser


def _selected_packs(
    manifest: TemplateManifest, explicit: Sequence[str], *, no_defaults: bool
) -> tuple[str, ...]:
    selected = set(() if no_defaults else manifest.default_packs)
    selected.update(explicit)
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
    parse_state(payload)
    raise StateError("target already contains canonical generation state")


def _safe_initial_target(repository_root: Path, target: Path) -> Path:
    try:
        return ensure_safe_target(repository_root, target)
    except PathSafetyError:
        _raise_if_duplicate_target(target)
        raise


def _source_commit(repository_root: Path) -> str:
    try:
        result = subprocess.run(
            [
                "git",
                "-c",
                f"safe.directory={repository_root}",
                "-C",
                str(repository_root),
                "rev-parse",
                "--verify",
                "HEAD^{commit}",
            ],
            check=False,
            capture_output=True,
            text=True,
            shell=False,
        )
    except OSError:
        raise StateError("template source commit cannot be read") from None
    commit = result.stdout.strip()
    if result.returncode != 0 or _HEX40.fullmatch(commit) is None:
        raise StateError("template source commit cannot be verified")
    return commit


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
            year=arguments.year,
        )
    except ValueError as error:
        parser.error(str(error))


def _build_plan(
    manifest: TemplateManifest,
    request: GenerationRequest,
    repository_root: Path,
) -> RenderPlan:
    plan = plan_render(manifest, request, repository_root)
    selection = select_license(manifest, request)
    plan = attach_planned_files(plan, (selection.as_planned_file(),))
    commit = _source_commit(repository_root)
    state = build_state(
        plan,
        manifest,
        request,
        template_source_commit=commit,
    )
    return attach_state(
        plan,
        state,
        manifest=manifest,
        request=request,
        template_source_commit=commit,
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
        _json_line(payload)
        return
    files = cast(list[object], payload["files"])
    print(f"{payload['status']}: {len(files)} files tree_sha256={payload['tree_sha256']}")


def generator_main(argv: Sequence[str] | None = None) -> int:
    """Parse inputs, build the canonical plan, and optionally publish it."""
    raw_arguments = tuple(sys.argv[1:] if argv is None else argv)
    json_output = "--json" in raw_arguments
    repository_root = _repository_root()
    try:
        manifest = load_manifest(repository_root / "template.yaml")
    except ManifestError as error:
        if json_output:
            _json_line(_error_result(10, ManifestError.code))
        print(error, file=sys.stderr)
        return 10

    parser = _parser(manifest, json_output=json_output)
    try:
        arguments = parser.parse_args(raw_arguments)
        request = _generation_request(parser, manifest, arguments)
    except SystemExit as error:
        if error.code != 0 and json_output:
            _json_line(_error_result(2, "CLI_USAGE"))
        raise
    try:
        safe_target = _safe_initial_target(repository_root, arguments.target)
        plan = _build_plan(manifest, request, repository_root)
        status = "planned" if arguments.dry_run else "generated"
        if not arguments.dry_run:
            materialize(plan, safe_target)
        _emit(_result(plan, status=status), json_output=arguments.json_output)
        return 0
    except PathSafetyError as error:
        if json_output:
            _json_line(_error_result(11, PathSafetyError.code))
        print(error, file=sys.stderr)
        return 11
    except RenderError as error:
        if json_output:
            _json_line(_error_result(12, RenderError.code))
        print(error, file=sys.stderr)
        return 12
    except StateError as error:
        if json_output:
            _json_line(_error_result(13, StateError.code))
        print(error, file=sys.stderr)
        return 13
