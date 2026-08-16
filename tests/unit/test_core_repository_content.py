"""Contracts for generator-independent core and mother-repository content."""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import cast
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "blueprint" / "core"
EXPECTED = ROOT / "tests" / "fixtures" / "expected" / "core-content-files.txt"

ISSUE_KINDS = ("bug", "feature", "docs", "design-rfc", "research")
ISSUE_LABELS = {
    "bug": "type:bug",
    "feature": "type:feature",
    "docs": "type:docs",
    "design-rfc": "type:design-rfc",
    "research": "type:research",
}
PLATFORM_OPTIONS = ["Windows", "Linux", "macOS", "Web", "AstrBot", "Other / not applicable"]
PR_HEADINGS = [
    "Problem and user impact",
    "Linked issue",
    "Scope and contracts",
    "Change classification",
    "RED and GREEN evidence",
    "Verification commands",
    "Documentation, changelog, and versioning",
    "Screenshots or recordings",
    "Dependencies and licenses",
    "AI assistance disclosure",
    "Author checklist",
]
RELEASE_CATEGORIES = [
    "Breaking Changes",
    "Features",
    "Bug Fixes",
    "Documentation",
    "Research",
    "Dependencies",
    "Other Changes",
]
ALLOWED_CORE_TOKENS = {
    "__2718LAB_CODEOWNERS__",
    "__2718LAB_DISPLAY_NAME__",
    "__2718LAB_GITHUB_OWNER__",
    "__2718LAB_LICENSE_SPDX__",
    "__2718LAB_REPOSITORY_NAME__",
}
TOKEN_PATTERN = re.compile(r"__2718LAB_[A-Z0-9_]+__")
MARKDOWN_LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")


def expected_core_files() -> set[str]:
    return {
        line
        for line in EXPECTED.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def tree_files(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}


def mother_files() -> set[str]:
    return {
        relative
        for relative in expected_core_files()
        if relative.startswith(".github/") or "/" not in relative
    }


def load_json_yaml(path: Path) -> dict[str, object]:
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict), path
    return cast(dict[str, object], loaded)


def iter_text_files(root: Path, relative_paths: set[str]) -> Iterator[Path]:
    for relative in sorted(relative_paths):
        path = root / relative
        if path.name != ".gitkeep":
            yield path


def markdown_files(root: Path, relative_paths: set[str]) -> Iterator[Path]:
    return (path for path in iter_text_files(root, relative_paths) if path.suffix == ".md")


def assert_local_links_resolve(path: Path, root: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for raw_target in MARKDOWN_LINK.findall(text):
        target = raw_target.strip().split(maxsplit=1)[0].strip("<>")
        if target.startswith(("#", "https://", "http://", "mailto:")):
            continue
        relative_target = unquote(target.split("#", maxsplit=1)[0])
        if not relative_target:
            continue
        resolved = (path.parent / relative_target).resolve()
        assert resolved.is_relative_to(root.resolve()), f"link escapes root: {path}: {target}"
        assert resolved.exists(), f"dead local link: {path}: {target}"


def normalize_identity(value: object) -> object:
    if isinstance(value, str):
        return (
            value.replace("__2718LAB_GITHUB_OWNER__", "2718labs")
            .replace("__2718LAB_REPOSITORY_NAME__", "github-repository-template")
            .replace("__2718LAB_DISPLAY_NAME__", "2718lab GitHub Repository Template")
            .replace("__2718LAB_LICENSE_SPDX__", "AGPL-3.0-only")
        )
    if isinstance(value, list):
        items = cast(list[object], value)
        return [normalize_identity(item) for item in items]
    if isinstance(value, dict):
        mapping = cast(dict[str, object], value)
        return {key: normalize_identity(item) for key, item in mapping.items()}
    return value


def test_exact_generator_independent_file_sets_exist() -> None:
    expected = expected_core_files()

    assert tree_files(CORE) == expected
    missing_mother = sorted(
        relative for relative in mother_files() if not (ROOT / relative).is_file()
    )
    assert missing_mother == []


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
def test_issue_routing_is_private_and_support_directed(repository_root: Path) -> None:
    config = load_json_yaml(repository_root / ".github" / "ISSUE_TEMPLATE" / "config.yml")
    owner = "__2718LAB_GITHUB_OWNER__" if repository_root == CORE else "2718labs"
    repository = (
        "__2718LAB_REPOSITORY_NAME__"
        if repository_root == CORE
        else "github-repository-template"
    )

    assert config == {
        "blank_issues_enabled": False,
        "contact_links": [
            {
                "name": "Questions and support",
                "url": f"https://github.com/{owner}/{repository}/discussions/categories/q-a",
                "about": "Ask usage and support questions in Discussions.",
            },
            {
                "name": "Security vulnerability",
                "url": f"https://github.com/{owner}/{repository}/security/advisories/new",
                "about": "Report vulnerabilities privately.",
            },
        ],
    }


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
@pytest.mark.parametrize("kind", ISSUE_KINDS)
def test_issue_forms_have_exact_type_label_and_required_acknowledgement(
    repository_root: Path, kind: str
) -> None:
    form = load_json_yaml(repository_root / ".github" / "ISSUE_TEMPLATE" / f"{kind}.yml")

    assert set(form) == {"name", "description", "title", "labels", "body"}
    assert all(isinstance(form[key], str) and form[key] for key in ("name", "description", "title"))
    assert form["labels"] == [ISSUE_LABELS[kind]]
    body = cast(list[dict[str, object]], form["body"])
    assert body
    acknowledgement = [item for item in body if item.get("id") == "acknowledgement"]
    assert len(acknowledgement) == 1
    ack = acknowledgement[0]
    assert ack.get("type") == "checkboxes"
    attributes = cast(dict[str, object], ack["attributes"])
    options = cast(list[dict[str, object]], attributes["options"])
    assert len(options) == 1
    assert options[0].get("required") is True
    label = str(options[0].get("label", "")).casefold()
    assert "searched existing issues" in label
    assert "removed secrets" in label


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
def test_bug_form_has_exact_required_platform_options(repository_root: Path) -> None:
    form = load_json_yaml(repository_root / ".github" / "ISSUE_TEMPLATE" / "bug.yml")
    body = cast(list[dict[str, object]], form["body"])
    platform = [item for item in body if item.get("id") == "platform"]

    assert len(platform) == 1
    field = platform[0]
    assert field.get("type") == "dropdown"
    assert cast(dict[str, object], field["attributes"])["options"] == PLATFORM_OPTIONS
    assert cast(dict[str, object], field["validations"]) == {"required": True}


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
def test_pull_request_template_has_exact_headings_and_checklist_topics(
    repository_root: Path,
) -> None:
    text = (repository_root / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(
        encoding="utf-8"
    )
    headings = re.findall(r"^## (.+)$", text, flags=re.MULTILINE)
    lowered = text.casefold()

    assert headings == PR_HEADINGS
    for topic in (
        "breaking, security, and release classification",
        "dco sign-off",
        "understood and reviewed",
        "secrets, caches, private paths, or unrelated changes",
        "exact test scope",
    ):
        assert topic in lowered


@pytest.mark.parametrize(
    ("repository_root", "owner"),
    ((CORE, "__2718LAB_CODEOWNERS__"), (ROOT, "@2718labs/maintainers")),
    ids=("blueprint", "mother"),
)
def test_codeowners_protects_sensitive_paths(repository_root: Path, owner: str) -> None:
    lines = {
        line.split()[0]: line.split()[1:]
        for line in (repository_root / ".github" / "CODEOWNERS")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    protected = {
        "*",
        "/.github/CODEOWNERS",
        "/.github/dependabot.yml",
        "/.github/release.yml",
        "/.github/workflows/**",
        "/.release-please-manifest.json",
        "/CHANGELOG.md",
        "/SECURITY.md",
        "/governance/**",
        "/release-please-config.json",
        "/renovate.json5",
    }

    assert protected <= set(lines)
    assert all(lines[path] == [owner] for path in protected)


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
def test_labeler_maps_only_area_namespace(repository_root: Path) -> None:
    labeler = load_json_yaml(repository_root / ".github" / "labeler.yml")

    assert labeler
    assert all(label.startswith("area:") for label in labeler)
    assert set(labeler) == {"area:ci", "area:core", "area:docs", "area:governance", "area:release"}


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
def test_release_metadata_has_exact_categories(repository_root: Path) -> None:
    release = load_json_yaml(repository_root / ".github" / "release.yml")
    changelog = cast(dict[str, object], release["changelog"])
    categories = cast(list[dict[str, object]], changelog["categories"])

    assert set(release) == {"changelog"}
    assert cast(dict[str, object], changelog["exclude"])["labels"] == ["release:skip"]
    assert [category["title"] for category in categories] == RELEASE_CATEGORIES
    assert cast(list[str], categories[-1]["labels"]) == ["*"]


def test_mother_and_blueprint_github_structures_match_after_identity_substitution() -> None:
    for relative in (
        *(f".github/ISSUE_TEMPLATE/{kind}.yml" for kind in ISSUE_KINDS),
        ".github/ISSUE_TEMPLATE/config.yml",
        ".github/labeler.yml",
        ".github/release.yml",
    ):
        assert normalize_identity(load_json_yaml(CORE / relative)) == load_json_yaml(
            ROOT / relative
        )
    assert (CORE / ".github" / "PULL_REQUEST_TEMPLATE.md").read_bytes() == (
        ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md"
    ).read_bytes()


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
def test_language_entrypoints_are_reciprocal(repository_root: Path) -> None:
    english = (repository_root / "README.md").read_text(encoding="utf-8")
    chinese = (repository_root / "README.zh-CN.md").read_text(encoding="utf-8")

    assert "[English](README.md) | [简体中文](README.zh-CN.md)" in english
    assert "[English](README.md) | [简体中文](README.zh-CN.md)" in chinese


@pytest.mark.parametrize(
    ("repository_root", "owner", "private_route"),
    (
        (
            CORE,
            "__2718LAB_CODEOWNERS__",
            "https://github.com/__2718LAB_GITHUB_OWNER__/__2718LAB_REPOSITORY_NAME__"
            "/security/advisories/new",
        ),
        (
            ROOT,
            "@2718labs/maintainers",
            "https://github.com/2718labs/github-repository-template/security/advisories/new",
        ),
    ),
    ids=("blueprint", "mother"),
)
def test_conduct_enforcement_has_an_explicit_owner_and_confidential_route(
    repository_root: Path, owner: str, private_route: str
) -> None:
    conduct = (repository_root / "CODE_OF_CONDUCT.md").read_text(encoding="utf-8")
    maintainers = (repository_root / "MAINTAINERS.md").read_text(encoding="utf-8")
    lowered_conduct = conduct.casefold()
    lowered_maintainers = maintainers.casefold()

    for document in (conduct, maintainers):
        assert owner in document
        assert private_route in document
    assert "public issue" in lowered_conduct
    assert "public discussion" in lowered_conduct
    assert "conduct report" in lowered_conduct
    assert "does not prove" in lowered_maintainers
    assert "private reporting" in lowered_maintainers


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
def test_citation_has_exact_key_contract(repository_root: Path) -> None:
    citation = load_json_yaml(repository_root / "CITATION.cff")

    assert list(citation) == [
        "cff-version",
        "message",
        "title",
        "type",
        "authors",
        "repository-code",
        "license",
    ]
    assert citation["cff-version"] == "1.2.0"
    assert citation["type"] == "software"
    assert citation["authors"] == [{"name": "2718lab contributors"}]


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
def test_markdown_has_resolving_local_links_and_no_empty_headings(repository_root: Path) -> None:
    relative_paths = expected_core_files() if repository_root == CORE else mother_files()
    for path in markdown_files(repository_root, relative_paths):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"^#{1,6}\s*$", text, flags=re.MULTILINE), path
        assert_local_links_resolve(path, repository_root)


@pytest.mark.parametrize("repository_root", (CORE, ROOT), ids=("blueprint", "mother"))
def test_content_has_no_host_private_paths(repository_root: Path) -> None:
    relative_paths = expected_core_files() if repository_root == CORE else mother_files()
    private_patterns = (r"[A-Za-z]:\\", r"/home/", r"file://", r"\\\\[^\s]+\\")

    for path in iter_text_files(repository_root, relative_paths):
        text = path.read_text(encoding="utf-8")
        for pattern in private_patterns:
            assert re.search(pattern, text, flags=re.IGNORECASE) is None, path


def test_mother_content_has_exact_identity_and_no_generation_tokens() -> None:
    combined = "\n".join(
        path.read_text(encoding="utf-8") for path in iter_text_files(ROOT, mother_files())
    )

    assert TOKEN_PATTERN.findall(combined) == []
    assert "https://github.com/2718labs/github-repository-template" in combined
    assert "2718labs/github-repository-template" in combined


def test_blueprint_content_uses_only_frozen_token_allowlist() -> None:
    found: set[str] = set()
    for path in iter_text_files(CORE, expected_core_files()):
        found.update(TOKEN_PATTERN.findall(path.read_text(encoding="utf-8")))

    assert found <= ALLOWED_CORE_TOKENS
    assert found == ALLOWED_CORE_TOKENS


def test_mother_license_byte_matches_verified_agpl_payload() -> None:
    assert (ROOT / "LICENSE").read_bytes() == (
        ROOT / "blueprint" / "licenses" / "AGPL-3.0-only.txt"
    ).read_bytes()
