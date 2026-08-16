"""Contracts for the canonical label catalog and its unique writers."""

import json
import re
from pathlib import Path
from typing import cast

import pytest

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "governance" / "labels.yml"
DOCUMENTS = (
    ROOT / "docs" / "governance" / "labels.md",
    ROOT / "blueprint" / "core" / "docs" / "governance" / "labels.md",
)
TARGETS = {"issue", "pull_request"}
HEX_COLOR = re.compile(r"^[0-9a-f]{6}$")

TYPE_LABELS = {
    "type:bug",
    "type:design-rfc",
    "type:docs",
    "type:feature",
    "type:research",
}
AREA_LABELS = {
    "area:astrbot",
    "area:automation",
    "area:code",
    "area:dependencies",
    "area:docs",
    "area:governance",
    "area:release",
    "area:security",
    "area:web",
}
HUMAN_BOTH = {
    "priority:p0",
    "priority:p1",
    "priority:p2",
    "priority:p3",
    "status:blocked",
    "status:in-progress",
    "status:needs-review",
    "status:ready",
}
DOSU_BOTH = {"status:needs-info", "status:stale"}
SIZE_LABELS = {"size:l", "size:m", "size:s", "size:xl", "size:xs"}
HUMAN_PR = {
    "compat:backward-compatible",
    "compat:breaking",
    "release:major",
    "release:minor",
    "release:patch",
    "release:skip",
}
RELEASE_PLEASE = {"autorelease:pending", "autorelease:tagged"}
PLATFORM_LABELS = {
    "platform:astrbot",
    "platform:linux",
    "platform:macos",
    "platform:web",
    "platform:windows",
}
COMMUNITY_LABELS = {"community:good-first-issue", "community:help-wanted"}
RESOLUTION_LABELS = {
    "resolution:duplicate",
    "resolution:invalid",
    "resolution:wontfix",
}


def expected_ownership() -> dict[tuple[str, str], str]:
    """Return the frozen one-writer expansion independently of the manifest."""
    ownership: dict[tuple[str, str], str] = {}

    def assign(target: str, labels: set[str], writer: str) -> None:
        for label in labels:
            key = (target, label)
            assert key not in ownership
            ownership[key] = writer

    assign("issue", TYPE_LABELS, "github:issue-form")
    assign("pull_request", TYPE_LABELS, "github-actions:semantic-pr")
    assign("issue", AREA_LABELS, "human:maintainer")
    assign("pull_request", AREA_LABELS, "github-actions:labeler")
    for target in TARGETS:
        assign(target, DOSU_BOTH, "dosu")
        assign(target, HUMAN_BOTH, "human:maintainer")
    assign("pull_request", SIZE_LABELS, "dosu")
    assign("pull_request", HUMAN_PR, "human:maintainer")
    assign("pull_request", RELEASE_PLEASE, "release-please")
    assign("issue", PLATFORM_LABELS, "github-actions:issue-field-labeler")
    assign("pull_request", PLATFORM_LABELS, "human:maintainer")
    assign("issue", COMMUNITY_LABELS, "human:maintainer")
    assign("pull_request", {"dependencies"}, "renovate")
    assign("pull_request", {"security-update"}, "dependabot")
    assign("issue", RESOLUTION_LABELS, "human:maintainer")
    return ownership


EXPECTED_OWNERSHIP = expected_ownership()
EXPECTED_LABELS = {label for _, label in EXPECTED_OWNERSHIP}


def load_manifest() -> dict[str, object]:
    loaded = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return cast(dict[str, object], loaded)


def manifest_rows() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    manifest = load_manifest()
    labels = cast(list[dict[str, object]], manifest["labels"])
    ownership = cast(list[dict[str, object]], manifest["ownership"])
    return labels, ownership


def table_rows(path: Path, heading: str) -> list[tuple[str, ...]]:
    text = path.read_text(encoding="utf-8")
    section = text.split(f"## {heading}\n", maxsplit=1)[1].split("\n## ", maxsplit=1)[0]
    lines = section.splitlines()
    table = [line for line in lines if line.startswith("|")]
    assert len(table) >= 2, (path, heading)
    return [tuple(cell.strip() for cell in line.strip("|").split("|")) for line in table[2:]]


def test_manifest_has_exact_schema_and_complete_sorted_catalog() -> None:
    manifest = load_manifest()
    labels, ownership = manifest_rows()

    assert list(manifest) == ["schema_version", "labels", "ownership"]
    assert manifest["schema_version"] == 1
    assert len(labels) == 49
    assert len(ownership) == 78
    assert [item["name"] for item in labels] == sorted(EXPECTED_LABELS)
    assert [(item["target"], item["label"]) for item in ownership] == sorted(EXPECTED_OWNERSHIP)


def test_labels_have_strict_keys_unique_names_valid_colors_and_descriptions() -> None:
    labels, _ = manifest_rows()
    names: list[str] = []

    for label in labels:
        assert set(label) == {"name", "color", "description", "targets"}
        name = label["name"]
        color = label["color"]
        description = label["description"]
        targets = label["targets"]
        assert isinstance(name, str) and name
        assert isinstance(color, str) and HEX_COLOR.fullmatch(color)
        assert isinstance(description, str) and description.strip()
        assert "managed by" in description.casefold()
        assert isinstance(targets, list) and targets
        target_values = cast(list[object], targets)
        assert all(isinstance(target, str) for target in target_values)
        target_names = cast(list[str], target_values)
        assert target_names == sorted(target_names)
        assert set(target_names) <= TARGETS
        names.append(name)

    assert len({name.casefold() for name in names}) == len(names)
    assert set(names) == EXPECTED_LABELS


def test_every_expanded_target_label_has_exactly_one_frozen_writer() -> None:
    labels, ownership = manifest_rows()
    declared_targets = {
        (target, cast(str, item["name"]))
        for item in labels
        for target in cast(list[str], item["targets"])
    }
    actual: dict[tuple[str, str], str] = {}

    for record in ownership:
        assert set(record) == {"target", "label", "writer"}
        target = record["target"]
        label = record["label"]
        writer = record["writer"]
        assert isinstance(target, str) and target in TARGETS
        assert isinstance(label, str) and label in EXPECTED_LABELS
        assert isinstance(writer, str) and writer
        key = (target, label)
        assert key not in actual, f"multiple writers for {key}"
        actual[key] = writer

    assert declared_targets == set(EXPECTED_OWNERSHIP)
    assert actual == EXPECTED_OWNERSHIP


@pytest.mark.parametrize("path", DOCUMENTS, ids=("mother", "blueprint"))
def test_document_tables_are_derived_from_the_manifest(path: Path) -> None:
    labels, ownership = manifest_rows()
    expected_labels = [
        (
            cast(str, item["name"]),
            ", ".join(cast(list[str], item["targets"])),
            cast(str, item["color"]),
            cast(str, item["description"]),
        )
        for item in labels
    ]
    expected_ownership = [
        (
            cast(str, item["target"]),
            cast(str, item["label"]),
            cast(str, item["writer"]),
        )
        for item in ownership
    ]

    assert table_rows(path, "Canonical labels") == expected_labels
    assert table_rows(path, "Unique writers") == expected_ownership
