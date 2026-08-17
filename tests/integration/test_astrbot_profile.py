"""Contracts for the generated AstrBot v4 plugin profile."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import keyword
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "blueprint" / "profiles" / "astrbot"
VERSION = "0.1.0"
ACCEPTED_CORE_COMMIT = "37437f713abf3f9f99e5926ba11189659b92dafd"
CORE_BUG_FORM_PATH = "blueprint/core/.github/ISSUE_TEMPLATE/bug.yml"
PROFILE_FILES = {
    ".2718lab-profile",
    ".github/ISSUE_TEMPLATE/bug.yml",
    ".github/profile-ci.json",
    "__2718LAB_PACKAGE_IMPORT__/__init__.py",
    "_conf_schema.json",
    "main.py",
    "metadata.yaml",
    "pyproject.toml",
    "requirements.txt",
    "tests/test_metadata.py",
    "webui/README.md",
}
CORE_BUG_FIELDS = {
    "platform",
    "reproduction",
    "behavior",
    "logs",
    "acknowledgement",
}
ASTRBOT_BUG_FIELDS = {
    "plugin_version",
    "astrbot_version",
    "deployment_method",
    "adapter",
    "operating_system",
}
SUPPORTED_TOKENS = {
    "__2718LAB_DESCRIPTION__",
    "__2718LAB_DISPLAY_NAME__",
    "__2718LAB_GITHUB_OWNER__",
    "__2718LAB_PACKAGE_IMPORT__",
    "__2718LAB_REPOSITORY_NAME__",
}


def _environment() -> dict[str, str]:
    environment = dict(os.environ)
    environment.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    return environment


def _generate(
    source_root: Path,
    target: Path,
    license_name: str,
    repository_name: str = "astrbot_plugin_sample",
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(source_root / "tools" / "init.py"),
            "--profile",
            "astrbot",
            "--name",
            repository_name,
            "--description",
            "An example AstrBot plugin.",
            "--owner",
            "ExampleOrg",
            "--codeowner",
            "@2718labs/maintainers",
            "--target",
            str(target),
            "--year",
            "2026",
            "--license",
            license_name,
            "--no-default-packs",
            "--json",
        ],
        cwd=source_root,
        env=_environment(),
        check=False,
        capture_output=True,
        text=True,
        shell=False,
    )


def _accepted_core_bug_form() -> dict[str, object]:
    result = subprocess.run(
        [
            "git",
            "-C",
            str(ROOT),
            "show",
            f"{ACCEPTED_CORE_COMMIT}:{CORE_BUG_FORM_PATH}",
        ],
        check=False,
        capture_output=True,
        text=True,
        shell=False,
    )
    assert result.returncode == 0, result.stderr
    return cast(dict[str, object], json.loads(result.stdout))


def _git(repository: Path, *arguments: str) -> None:
    result = subprocess.run(
        [
            "git",
            "-c",
            f"safe.directory={repository}",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.autocrlf=false",
            "-C",
            str(repository),
            *arguments,
        ],
        env={key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
        check=False,
        capture_output=True,
        text=True,
        shell=False,
    )
    assert result.returncode == 0, result.stderr


def _simple_yaml_mapping(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    values: dict[str, str] = {}
    raw_values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.lstrip().startswith("#"):
            continue
        key, separator, raw_value = line.partition(":")
        assert separator == ":", f"not a simple metadata mapping line: {line!r}"
        raw = raw_value.strip()
        raw_values[key] = raw
        values[key] = raw[1:-1] if len(raw) >= 2 and raw[0] == raw[-1] == '"' else raw
    return values, raw_values


@pytest.fixture(scope="module")
def committed_source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    repository = tmp_path_factory.mktemp("astrbot-source") / "repository"
    shutil.copytree(
        ROOT,
        repository,
        ignore=shutil.ignore_patterns(
            ".git", ".venv", ".pytest_cache", ".ruff_cache", "__pycache__", "*.pyc"
        ),
    )
    _git(repository, "init")
    _git(repository, "config", "user.email", "fixture@example.invalid")
    _git(repository, "config", "user.name", "AstrBot Profile Fixture")
    _git(repository, "add", ".")
    _git(repository, "commit", "-m", "fixture: astrbot profile candidate")
    return repository


@pytest.fixture(scope="module")
def rendered_astrbot(tmp_path_factory: pytest.TempPathFactory, committed_source: Path) -> Path:
    target = tmp_path_factory.mktemp("astrbot-profile") / "generated"
    result = _generate(committed_source, target, "AGPL-3.0-only")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "generated"
    return target


def test_source_profile_has_only_the_frozen_file_set_and_safe_tokens() -> None:
    actual = {path.relative_to(PROFILE).as_posix() for path in PROFILE.rglob("*") if path.is_file()}
    assert actual == PROFILE_FILES

    token_pattern = re.compile(r"__2718LAB_[A-Z0-9_]+__")
    for relative in sorted(actual):
        path = PROFILE / relative
        payload = path.read_bytes()
        assert b"\x00" not in payload
        text = payload.decode("utf-8")
        assert "\r" not in text
        assert not re.search(r"(?i)(?:[A-Z]:\\|/home/|/Users/|AppData)", text)
        assert set(token_pattern.findall(text)) <= SUPPORTED_TOKENS
        assert "__pycache__" not in relative
        assert ".pytest_cache" not in relative
        assert Path(relative).suffix.casefold() not in {".zip", ".tar", ".gz", ".whl"}


def test_metadata_schema_requirements_and_versions_are_exact() -> None:
    metadata, raw_metadata = _simple_yaml_mapping(PROFILE / "metadata.yaml")
    assert metadata == {
        "name": "__2718LAB_PACKAGE_IMPORT__",
        "display_name": "__2718LAB_DISPLAY_NAME__",
        "desc": "__2718LAB_DESCRIPTION__",
        "version": VERSION,
        "author": "2718lab contributors",
        "repo": ("https://github.com/__2718LAB_GITHUB_OWNER__/__2718LAB_REPOSITORY_NAME__"),
        "astrbot_version": ">=4.0.0",
    }
    assert raw_metadata["astrbot_version"] == '">=4.0.0"'

    schema = json.loads((PROFILE / "_conf_schema.json").read_bytes())
    assert schema == {
        "enabled": {
            "type": "bool",
            "description": "Enable the plugin command.",
            "default": True,
        }
    }
    requirements = (PROFILE / "requirements.txt").read_text(encoding="utf-8")
    assert requirements == "# AstrBot provides the plugin API at runtime.\n"

    project = tomllib.loads((PROFILE / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["name"] == "__2718LAB_REPOSITORY_NAME__"
    assert project["project"]["version"] == VERSION
    assert project["project"]["dependencies"] == []
    package_source = (PROFILE / "__2718LAB_PACKAGE_IMPORT__" / "__init__.py").read_text(
        encoding="utf-8"
    )
    assert f'__version__ = "{VERSION}"' in package_source


def test_profile_ci_is_canonical_argv_data_with_deterministic_artifacts() -> None:
    path = PROFILE / ".github" / "profile-ci.json"
    raw = path.read_bytes()
    data = json.loads(raw)
    assert raw == (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
    assert data == {
        "artifacts": [
            "main.py",
            "metadata.yaml",
            "_conf_schema.json",
            "requirements.txt",
        ],
        "commands": [
            ["python", "-m", "ruff", "check", "."],
            ["python", "-m", "pyright"],
            ["python", "-m", "pytest", "-q"],
            ["python", "-m", "compileall", "-q", "main.py"],
        ],
        "schema_version": 1,
    }
    raw_commands = cast(object, data["commands"])
    assert isinstance(raw_commands, list)
    for command in cast(list[object], raw_commands):
        assert isinstance(command, list) and command
        assert all(
            isinstance(argument, str) and argument for argument in cast(list[object], command)
        )


def test_bug_form_is_valid_yaml_json_and_a_required_structural_superset() -> None:
    form = json.loads((PROFILE / ".github" / "ISSUE_TEMPLATE" / "bug.yml").read_bytes())
    core_form = _accepted_core_bug_form()
    assert form["labels"] == ["type:bug"]
    assert not any(
        label.startswith(("priority:", "status:", "resolution:")) for label in form["labels"]
    )
    fields = {item["id"]: item for item in form["body"] if "id" in item}
    core_fields = {
        item["id"]: item for item in cast(list[dict[str, Any]], core_form["body"]) if "id" in item
    }
    assert set(core_fields) == CORE_BUG_FIELDS
    assert set(fields) >= CORE_BUG_FIELDS | ASTRBOT_BUG_FIELDS
    for field_id in ASTRBOT_BUG_FIELDS | {"platform", "reproduction", "behavior", "logs"}:
        assert fields[field_id]["validations"] == {"required": True}
    for field_id, core_field in core_fields.items():
        profile_field = fields[field_id]
        assert profile_field["type"] == core_field["type"]
        if core_field.get("validations", {}).get("required", False):
            assert profile_field.get("validations", {}).get("required") is True
    assert (
        fields["platform"]["attributes"]["options"]
        == core_fields["platform"]["attributes"]["options"]
    )
    core_acknowledgements = {
        option["label"]: option
        for option in core_fields["acknowledgement"]["attributes"]["options"]
    }
    profile_acknowledgements = {
        option["label"]: option for option in fields["acknowledgement"]["attributes"]["options"]
    }
    assert set(profile_acknowledgements) >= set(core_acknowledgements)
    for label, core_option in core_acknowledgements.items():
        if core_option.get("required", False):
            assert profile_acknowledgements[label].get("required") is True


def test_non_agpl_is_rejected_before_publication(tmp_path: Path, committed_source: Path) -> None:
    target = tmp_path / "must-not-exist"
    result = _generate(committed_source, target, "MIT")
    assert result.returncode == 13
    assert json.loads(result.stdout) == {
        "code": 13,
        "error": "STATE_INVALID",
        "status": "error",
    }
    assert "AstrBot derivative requires AGPL-3.0-only" in result.stderr
    assert not target.exists()


@dataclass(frozen=True)
class _PlainResult:
    text: str


def _install_precise_astrbot_stub(monkeypatch: pytest.MonkeyPatch) -> tuple[type[Any], type[Any]]:
    astrbot = ModuleType("astrbot")
    api = ModuleType("astrbot.api")
    event = ModuleType("astrbot.api.event")
    event_filter = ModuleType("astrbot.api.event.filter")
    star = ModuleType("astrbot.api.star")

    class AstrBotConfig(dict[str, object]):
        pass

    class Context:
        pass

    class Star:
        def __init__(self, context: Context) -> None:
            self.context = context

    class AstrMessageEvent:
        def plain_result(self, text: str) -> _PlainResult:
            return _PlainResult(text)

    def command(
        name: str,
        alias: set[str] | None = None,
        priority: int = 0,
        desc: str | None = None,
    ) -> Callable[[Callable[..., object]], Callable[..., object]]:
        assert isinstance(name, str) and name and " " not in name

        def decorate(handler: Callable[..., object]) -> Callable[..., object]:
            handler.__dict__["__astrbot_command__"] = {
                "name": name,
                "alias": alias,
                "priority": priority,
                "desc": desc,
            }
            return handler

        return decorate

    api.__dict__["AstrBotConfig"] = AstrBotConfig
    event.__dict__["AstrMessageEvent"] = AstrMessageEvent
    event.__dict__["filter"] = event_filter
    event_filter.__dict__["command"] = command
    star.__dict__["Context"] = Context
    star.__dict__["Star"] = Star
    astrbot.__dict__["api"] = api
    api.__dict__["event"] = event
    api.__dict__["star"] = star
    for name, module in {
        "astrbot": astrbot,
        "astrbot.api": api,
        "astrbot.api.event": event,
        "astrbot.api.event.filter": event_filter,
        "astrbot.api.star": star,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    return Context, AstrBotConfig


async def _collect(results: AsyncIterator[object]) -> list[object]:
    return [result async for result in results]


def test_rendered_main_imports_registers_and_returns_async_result(
    rendered_astrbot: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context_type, config_type = _install_precise_astrbot_stub(monkeypatch)
    path = rendered_astrbot / "main.py"
    spec = importlib.util.spec_from_file_location("generated_astrbot_plugin", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    plugin_type = module.AstrBotPlugin
    context = context_type()
    plugin = plugin_type(context=context, config=config_type(enabled=True))
    assert plugin.context is context
    assert plugin.hello.__func__.__astrbot_command__ == {
        "name": "hello",
        "alias": None,
        "priority": 0,
        "desc": None,
    }
    event_type = cast(type[Any], sys.modules["astrbot.api.event"].__dict__["AstrMessageEvent"])
    state = json.loads((rendered_astrbot / ".2718lab" / "template-state.json").read_bytes())
    assert asyncio.run(_collect(plugin.hello(event_type()))) == [
        _PlainResult(f"Hello from {state['inputs']['display_name']}!")
    ]

    disabled = plugin_type(context=context, config=config_type(enabled=False))
    assert asyncio.run(_collect(disabled.hello(event_type()))) == []


def test_rendered_metadata_tokens_package_and_profile_tests(
    rendered_astrbot: Path,
) -> None:
    state = json.loads((rendered_astrbot / ".2718lab" / "template-state.json").read_bytes())
    metadata, raw_metadata = _simple_yaml_mapping(rendered_astrbot / "metadata.yaml")
    inputs = state["inputs"]
    assert metadata == {
        "name": inputs["package_import"],
        "display_name": inputs["display_name"],
        "desc": inputs["description"],
        "version": VERSION,
        "author": "2718lab contributors",
        "repo": (f"https://github.com/{inputs['github_owner']}/{inputs['repository_name']}"),
        "astrbot_version": ">=4.0.0",
    }
    assert raw_metadata["astrbot_version"] == '">=4.0.0"'
    package = rendered_astrbot / inputs["package_import"] / "__init__.py"
    assert package.is_file()
    assert f'__version__ = "{VERSION}"' in package.read_text(encoding="utf-8")

    generated_test = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_metadata.py", "-q"],
        cwd=rendered_astrbot,
        env=_environment(),
        check=False,
        capture_output=True,
        text=True,
        shell=False,
    )
    assert generated_test.returncode == 0, generated_test.stdout + generated_test.stderr
    assert not list(rendered_astrbot.rglob("__pycache__"))
    assert not list(rendered_astrbot.rglob("*.pyc"))
    assert not list(rendered_astrbot.rglob("*.zip"))


def test_rendered_public_package_preserves_the_python_profile_api(
    rendered_astrbot: Path,
) -> None:
    commands = {
        "public API": [
            sys.executable,
            "-c",
            (
                "from astrbot_plugin_sample import __version__, hello; "
                "assert __version__ == '0.1.0'; "
                "assert hello() == 'Hello from astrbot_plugin_sample!'"
            ),
        ],
        "pyright": [sys.executable, "-m", "pyright"],
        "pytest": [sys.executable, "-m", "pytest", "-q"],
    }
    results = {
        name: subprocess.run(
            command,
            cwd=rendered_astrbot,
            env=_environment(),
            check=False,
            capture_output=True,
            text=True,
            shell=False,
        )
        for name, command in commands.items()
    }
    failures = [
        f"{name} exited {result.returncode}\n{result.stdout}{result.stderr}"
        for name, result in results.items()
        if result.returncode != 0
    ]
    assert not failures, "\n".join(failures)


def test_hyphenated_repository_renders_importable_metadata_name(
    tmp_path: Path, committed_source: Path
) -> None:
    target = tmp_path / "hyphenated-astrbot-plugin"
    result = _generate(
        committed_source,
        target,
        "AGPL-3.0-only",
        repository_name="astrbot-plugin-sample",
    )
    assert result.returncode == 0, result.stderr

    state = json.loads((target / ".2718lab" / "template-state.json").read_bytes())
    inputs = state["inputs"]
    metadata, _ = _simple_yaml_mapping(target / "metadata.yaml")
    assert inputs["repository_name"] == "astrbot-plugin-sample"
    assert inputs["package_import"] == "astrbot_plugin_sample"
    assert metadata["name"] == inputs["package_import"]
    assert metadata["name"].isidentifier()
    assert not keyword.iskeyword(metadata["name"])
    assert metadata["repo"] == (
        f"https://github.com/{inputs['github_owner']}/{inputs['repository_name']}"
    )
