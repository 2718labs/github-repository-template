"""Contract tests for strict JSON-compatible template manifests."""

import hashlib
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest
from template_tools.errors import ManifestError
from template_tools.manifest import load_manifest
from template_tools.models import GenerationRequest

FIXTURE = Path(__file__).parents[1] / "fixtures" / "manifest" / "minimal.json"
EXPECTED_TOKENS = (
    "__2718LAB_CHECK_COMMAND__",
    "__2718LAB_CODEOWNERS__",
    "__2718LAB_DEFAULT_BRANCH__",
    "__2718LAB_DESCRIPTION__",
    "__2718LAB_DISPLAY_NAME__",
    "__2718LAB_GITHUB_OWNER__",
    "__2718LAB_LICENSE_SPDX__",
    "__2718LAB_PACKAGE_IMPORT__",
    "__2718LAB_REPOSITORY_NAME__",
    "__2718LAB_YEAR__",
)


def write_manifest(tmp_path: Path, payload: dict[str, object] | None = None) -> Path:
    """Write the exact fixture shape alongside every file it declares."""
    manifest_payload = (
        json.loads(FIXTURE.read_text(encoding="utf-8")) if payload is None else payload
    )
    for relative in (
        "blueprint/profiles/python",
        "blueprint/profiles/astrbot",
        "blueprint/profiles/web",
        "blueprint/profiles/node",
        "blueprint/packs/automation-max",
        "blueprint/packs/fun",
    ):
        (tmp_path / relative).mkdir(parents=True, exist_ok=True)
    for relative in (
        "blueprint/licenses/AGPL-3.0-only.txt",
        "blueprint/licenses/MIT.txt",
        "blueprint/licenses/Apache-2.0.txt",
        "governance/actions.lock.json",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        content = (
            '{"schema_version":1,"actions":{}}\n'
            if relative.endswith("actions.lock.json")
            else "fixture\n"
        )
        path.write_text(content, encoding="utf-8")
    manifest_path = tmp_path / "template.yaml"
    manifest_path.write_text(json.dumps(manifest_payload), encoding="utf-8")
    return manifest_path


def assert_invalid(path: Path) -> None:
    with pytest.raises(ManifestError, match=r"^MANIFEST_INVALID:"):
        load_manifest(path)


def test_loads_valid_manifest_and_preserves_inherited_layer_order(tmp_path: Path) -> None:
    manifest = load_manifest(write_manifest(tmp_path))

    assert manifest.schema_version == 1
    layers = tuple(
        layer.path.relative_to(tmp_path).as_posix() for layer in manifest.layers_for("web")
    )
    assert layers == (
        "blueprint/profiles/node",
        "blueprint/profiles/web",
    )
    assert manifest.profiles["python"].contains_astrbot_derivative is False
    assert manifest.tokens == EXPECTED_TOKENS
    assert manifest.profiles["python"].check_command == ("uv", "run", "pytest", "-q")
    assert manifest.profiles["astrbot"].check_command == ("uv", "run", "pytest", "-q")
    assert manifest.profiles["node"].check_command == ("pnpm", "test", "--", "--run")
    assert manifest.profiles["web"].check_command == ("pnpm", "test", "--", "--run")


def test_rejects_unknown_top_level_key(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["surprise"] = True

    assert_invalid(write_manifest(tmp_path, payload))


def test_rejects_unknown_profile_key(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["profiles"]["python"]["surprise"] = True

    assert_invalid(write_manifest(tmp_path, payload))


def test_rejects_profile_inheritance_cycle(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["profiles"]["node"]["extends"] = ["web"]

    assert_invalid(write_manifest(tmp_path, payload))


def test_rejects_missing_layer_directory(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["profiles"]["python"]["layers"] = ["blueprint/profiles/missing"]

    assert_invalid(write_manifest(tmp_path, payload))


def test_rejects_non_json_syntax(tmp_path: Path) -> None:
    manifest_path = tmp_path / "template.yaml"
    manifest_path.write_text("profiles: {}\n", encoding="utf-8")

    assert_invalid(manifest_path)


def test_rejects_non_utf8_manifest_as_manifest_error(tmp_path: Path) -> None:
    manifest_path = tmp_path / "template.yaml"
    manifest_path.write_bytes(b"\xff\n")

    assert_invalid(manifest_path)


@pytest.mark.parametrize("kind", ("missing", "invalid_json"))
def test_parse_failure_does_not_leak_absolute_paths(tmp_path: Path, kind: str) -> None:
    manifest_path = tmp_path / "private" / "template.yaml"
    if kind == "invalid_json":
        manifest_path.parent.mkdir()
        manifest_path.write_text("profiles: {}\n", encoding="utf-8")

    with pytest.raises(ManifestError, match=r"^MANIFEST_INVALID:") as error:
        load_manifest(manifest_path)

    message = str(error.value)
    assert str(manifest_path.parent) not in message
    assert str(tmp_path) not in message
    assert manifest_path.name in message


def test_rejects_bool_as_schema_version(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["schema_version"] = True

    assert_invalid(write_manifest(tmp_path, payload))


def test_rejects_casefold_duplicate_profile_names(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["profiles"]["Python"] = {
        "layers": ["blueprint/profiles/python"],
        "extends": [],
        "contains_astrbot_derivative": False,
    }

    assert_invalid(write_manifest(tmp_path, payload))


def test_rejects_path_outside_manifest_root(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["licenses"]["MIT"] = "../MIT.txt"

    assert_invalid(write_manifest(tmp_path, payload))


@pytest.mark.parametrize("missing", ("license", "action_lock"))
def test_rejects_missing_declared_file(tmp_path: Path, missing: str) -> None:
    manifest_path = write_manifest(tmp_path)
    target = (
        tmp_path / "blueprint/licenses/MIT.txt"
        if missing == "license"
        else tmp_path / "governance/actions.lock.json"
    )
    target.unlink()

    assert_invalid(manifest_path)


@pytest.mark.parametrize("field", ("layer", "license", "action_lock_directory", "action_lock_type"))
def test_rejects_declared_paths_with_the_wrong_type(tmp_path: Path, field: str) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if field == "layer":
        payload["profiles"]["python"]["layers"] = [True]
    elif field == "license":
        payload["licenses"]["MIT"] = ["blueprint/licenses/MIT.txt"]
    elif field == "action_lock_directory":
        payload["action_lock"] = "governance"
    else:
        payload["action_lock"] = ["governance/actions.lock.json"]

    assert_invalid(write_manifest(tmp_path, payload))


def test_manifest_nested_configuration_is_deeply_immutable(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["allowed_overrides"] = {"nested": {"items": ["fixed"]}}
    payload["removals"] = {"nested": [{"path": "fixed"}]}

    manifest = load_manifest(write_manifest(tmp_path, payload))
    overrides = manifest.allowed_overrides
    nested_override = cast(Mapping[str, object], overrides["nested"])
    override_items = cast(tuple[object, ...], nested_override["items"])
    removals = manifest.removals
    removal_items = cast(tuple[object, ...], removals["nested"])
    nested_removal = cast(Mapping[str, object], removal_items[0])

    with pytest.raises(TypeError):
        overrides["new"] = "value"  # type: ignore[index]
    with pytest.raises(TypeError):
        nested_override["new"] = "value"  # type: ignore[index]
    with pytest.raises(TypeError):
        override_items[0] = "changed"  # type: ignore[index]
    with pytest.raises(TypeError):
        nested_removal["path"] = "changed"  # type: ignore[index]
    assert override_items == ("fixed",)
    assert nested_removal["path"] == "fixed"


def test_handles_a_deep_profile_chain_without_recursion(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    profiles: dict[str, object] = {}
    for index in reversed(range(1100)):
        name = f"profile-{index}"
        parents = [] if index == 0 else [f"profile-{index - 1}"]
        profiles[name] = {
            "layers": ["blueprint/profiles/python"],
            "extends": parents,
            "contains_astrbot_derivative": False,
            "check_command": ["uv", "run", "pytest", "-q"],
        }
    payload["profiles"] = profiles

    manifest = load_manifest(write_manifest(tmp_path, payload))

    assert len(manifest.layers_for("profile-1099")) == 1


def test_resolves_diamond_inheritance_in_parent_declaration_order(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for name in ("root", "left", "right", "top"):
        (tmp_path / "blueprint" / "profiles" / name).mkdir(parents=True, exist_ok=True)
    payload["profiles"] = {
        "root": {
            "layers": ["blueprint/profiles/root"],
            "extends": [],
            "contains_astrbot_derivative": False,
            "check_command": ["uv", "run", "pytest", "-q"],
        },
        "left": {
            "layers": ["blueprint/profiles/left"],
            "extends": ["root"],
            "contains_astrbot_derivative": False,
            "check_command": ["uv", "run", "pytest", "-q"],
        },
        "right": {
            "layers": ["blueprint/profiles/right"],
            "extends": ["root"],
            "contains_astrbot_derivative": False,
            "check_command": ["uv", "run", "pytest", "-q"],
        },
        "top": {
            "layers": ["blueprint/profiles/top"],
            "extends": ["left", "right"],
            "contains_astrbot_derivative": False,
            "check_command": ["uv", "run", "pytest", "-q"],
        },
    }

    manifest = load_manifest(write_manifest(tmp_path, payload))

    assert tuple(layer.path.name for layer in manifest.layers_for("top")) == (
        "root",
        "left",
        "right",
        "top",
    )


def test_generation_request_normalizes_generation_inputs() -> None:
    request = GenerationRequest(
        profile=" Python ",
        repository_name=" Example_Project ",
        package_import=" Example-Package ",
        display_name="  Example   Project ",
        license=" MIT ",
        packs=("Fun", "automation-max"),
        year=2026,
    )

    assert request.profile == "python"
    assert request.repository_name == "example-project"
    assert request.package_import == "example_package"
    assert request.display_name == "Example Project"
    assert request.license == "MIT"
    assert request.packs == ("fun", "automation-max")


def test_generation_request_rejects_non_string_profile() -> None:
    with pytest.raises(ValueError, match="profile"):
        GenerationRequest(profile=cast(str, 1), repository_name="example-project")


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("profile", cast(str, "")),
        ("repository_name", cast(str, "")),
        ("license", cast(str, "")),
        ("license", cast(str, 1)),
        ("packs", cast(tuple[str, ...], "fun")),
        ("packs", cast(tuple[str, ...], (1,))),
    ),
)
def test_generation_request_rejects_wrong_type_or_empty_required_input(
    field: str, value: object
) -> None:
    arguments: dict[str, object] = {
        "profile": "python",
        "repository_name": "example-project",
        "year": 2026,
    }
    arguments[field] = value

    with pytest.raises(ValueError):
        GenerationRequest(**cast(object, arguments))  # type: ignore[arg-type]


def test_generation_request_rejects_explicit_empty_package_import() -> None:
    with pytest.raises(ValueError, match="package_import"):
        GenerationRequest(
            profile="python", repository_name="example-project", package_import="", year=2026
        )


@pytest.mark.parametrize("field", ("repository_name", "package_import"))
def test_generation_request_rejects_non_ascii_identifiers(field: str) -> None:
    arguments: dict[str, object] = {
        "profile": "python",
        "repository_name": "example-project",
        "package_import": "example_project",
        "year": 2026,
    }
    arguments[field] = "café"

    with pytest.raises(ValueError):
        GenerationRequest(**cast(object, arguments))  # type: ignore[arg-type]


def test_generation_request_preserves_unicode_display_name_and_description() -> None:
    request = GenerationRequest(
        profile="python",
        repository_name="example-project",
        display_name="示例 Café",
        description="面向研究者的 Café 工具",
        packs=["fun"],
        year=2026,
    )

    assert request.display_name == "示例 Café"
    assert request.description == "面向研究者的 Café 工具"
    assert request.packs == ("fun",)


def test_generation_request_normalizes_and_freezes_render_token_inputs() -> None:
    request = GenerationRequest(
        profile="python",
        repository_name="example-project",
        github_owner=" 2718Labs ",
        default_branch=" Feature/Template ",
        year="2026",
    )

    assert request.github_owner == "2718labs"
    assert request.default_branch == "feature/template"
    assert request.year == 2026


def test_generation_request_requires_explicit_year() -> None:
    with pytest.raises(ValueError, match="year"):
        GenerationRequest(profile="python", repository_name="example-project")


@pytest.mark.parametrize("mutation", ("missing", "non_boolean"))
def test_profile_requires_explicit_boolean_derivative_policy(
    tmp_path: Path, mutation: str
) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if mutation == "missing":
        del payload["profiles"]["python"]["contains_astrbot_derivative"]
    else:
        payload["profiles"]["python"]["contains_astrbot_derivative"] = "false"

    assert_invalid(write_manifest(tmp_path, payload))


def test_rejects_child_that_understates_inherited_derivative_policy(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["profiles"]["node"]["contains_astrbot_derivative"] = True
    payload["profiles"]["web"]["contains_astrbot_derivative"] = False

    with pytest.raises(ManifestError, match="inherited derivative"):
        load_manifest(write_manifest(tmp_path, payload))


@pytest.mark.parametrize(
    "mutation",
    ("top_level", "profile", "derivative_flag", "nested_object"),
)
def test_rejects_duplicate_exact_json_keys_in_every_object(
    tmp_path: Path, mutation: str
) -> None:
    manifest_path = write_manifest(tmp_path)
    raw = FIXTURE.read_text(encoding="utf-8")
    if mutation == "top_level":
        raw = raw.replace('"schema_version": 1,', '"schema_version": 1, "schema_version": 1,', 1)
    elif mutation == "profile":
        python_profile = (
            '"python": {"layers": ["blueprint/profiles/python"], "extends": [], '
            '"contains_astrbot_derivative": false, '
            '"check_command": ["uv", "run", "pytest", "-q"]}'
        )
        raw = raw.replace(python_profile, f"{python_profile}, {python_profile}", 1)
    elif mutation == "derivative_flag":
        raw = raw.replace(
            '"contains_astrbot_derivative": false',
            '"contains_astrbot_derivative": true, "contains_astrbot_derivative": false',
            1,
        )
    else:
        raw = raw.replace('"allowed_overrides": {}', '"allowed_overrides": {"x": 1, "x": 2}')
    manifest_path.write_text(raw, encoding="utf-8")

    with pytest.raises(ManifestError, match="duplicate exact key") as error:
        load_manifest(manifest_path)

    assert str(tmp_path) not in str(error.value)


def test_load_manifest_binds_manifest_and_action_lock_digests(tmp_path: Path) -> None:
    manifest_path = write_manifest(tmp_path)
    action_lock = tmp_path / "governance" / "actions.lock.json"

    manifest = load_manifest(manifest_path)

    assert manifest.manifest_sha256 == hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    assert manifest.action_lock_sha256 == hashlib.sha256(action_lock.read_bytes()).hexdigest()


@pytest.mark.parametrize("changed_read", ("manifest", "action_lock"))
def test_load_manifest_rejects_identity_change_during_opened_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed_read: str
) -> None:
    manifest_path = write_manifest(tmp_path)
    real_fstat = os.fstat
    calls = 0
    changed_call = 2 if changed_read == "manifest" else 4

    def changing_fstat(file_descriptor: int) -> os.stat_result:
        nonlocal calls
        result = real_fstat(file_descriptor)
        calls += 1
        if calls == changed_call:
            values = list(result)
            values[1] = result.st_ino + 1
            return os.stat_result(values)
        return result

    monkeypatch.setattr(os, "fstat", changing_fstat)

    with pytest.raises(ManifestError, match="identity changed"):
        load_manifest(manifest_path)


def test_load_manifest_rejects_reparse_ancestor(tmp_path: Path) -> None:
    real_root = tmp_path / "real"
    manifest_path = write_manifest(real_root)
    alias = tmp_path / "alias"
    try:
        os.symlink(real_root, alias, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error.__class__.__name__}")

    with pytest.raises(ManifestError, match="unsafe") as captured:
        load_manifest(alias / manifest_path.name)

    assert str(tmp_path) not in str(captured.value)


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("github_owner", ""),
        ("github_owner", "owner/name"),
        ("github_owner", 1),
        ("default_branch", ""),
        ("default_branch", "../main"),
        ("default_branch", 1),
        ("year", True),
        ("year", "twenty"),
        ("year", 1969),
        ("year", 10000),
    ),
)
def test_generation_request_rejects_invalid_render_token_inputs(field: str, value: object) -> None:
    arguments: dict[str, object] = {
        "profile": "python",
        "repository_name": "example-project",
        "year": 2026,
    }
    arguments[field] = value

    with pytest.raises(ValueError, match=field):
        GenerationRequest(**cast(object, arguments))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("mutation", "error"),
    (
        ("missing_tokens", "missing keys: tokens"),
        ("unsorted_tokens", "tokens must be strictly sorted"),
        ("duplicate_tokens", "tokens contains case-insensitive duplicate"),
        ("invalid_token", "tokens contains an invalid token"),
        ("missing_text_extensions", "missing keys: text_extensions"),
        ("invalid_text_extension", "text_extensions contains an invalid extension"),
        ("overlapping_extensions", "text_extensions and binary_extensions overlap"),
        ("missing_check_command", "missing keys: check_command"),
        ("shell_check_command", "check_command contains an unsafe argument"),
    ),
)
def test_manifest_rejects_invalid_generator_token_abi(
    tmp_path: Path, mutation: str, error: str
) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if mutation == "missing_tokens":
        del payload["tokens"]
    elif mutation == "unsorted_tokens":
        payload["tokens"] = list(reversed(cast(list[str], payload["tokens"])))
    elif mutation == "duplicate_tokens":
        payload["tokens"] = [*cast(list[str], payload["tokens"]), EXPECTED_TOKENS[-1]]
    elif mutation == "invalid_token":
        payload["tokens"][0] = "__2718LAB_BAD TOKEN__"
    elif mutation == "missing_text_extensions":
        del payload["text_extensions"]
    elif mutation == "invalid_text_extension":
        payload["text_extensions"][0] = ".Aaa"
    elif mutation == "overlapping_extensions":
        binary_extensions = cast(list[str], payload["binary_extensions"])
        binary_extensions.insert(binary_extensions.index(".ttf") + 1, ".txt")
    elif mutation == "missing_check_command":
        del payload["profiles"]["python"]["check_command"]
    else:
        payload["profiles"]["python"]["check_command"] = ["uv", "run", "pytest", ";"]

    with pytest.raises(ManifestError, match=error):
        load_manifest(write_manifest(tmp_path, payload))


def test_generation_request_canonicalizes_codeowners_without_owner_derivation() -> None:
    request = GenerationRequest(
        profile="python",
        repository_name="example-project",
        github_owner="Unrelated-Owner",
        codeowners=("@Zed", "@2718Labs/Maintainers", "@zed"),
        year=2026,
    )

    assert request.github_owner == "unrelated-owner"
    assert request.codeowners == ("@2718labs/maintainers", "@zed")


@pytest.mark.parametrize(
    "value",
    (
        "owner",
        " @owner",
        "@owner ",
        "@owner@example.com",
        "@@owner",
        "@org/",
        "@org/a/b",
        "@org/-team",
        "@org/team-",
        "@org/*",
    ),
)
def test_generation_request_rejects_invalid_codeowner_handles(value: str) -> None:
    with pytest.raises(ValueError, match="codeowner"):
        GenerationRequest(
            profile="python", repository_name="example-project", codeowners=(value,), year=2026
        )


def test_rejects_casefold_duplicate_default_packs(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["defaults"]["packs"] = ["fun", "fun"]

    assert_invalid(write_manifest(tmp_path, payload))
