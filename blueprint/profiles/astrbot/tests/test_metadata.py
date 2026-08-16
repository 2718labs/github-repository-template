"""Metadata and configuration smoke tests for the generated AstrBot plugin."""

from __future__ import annotations

import importlib
import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _metadata() -> tuple[dict[str, str], dict[str, str]]:
    values: dict[str, str] = {}
    raw_values: dict[str, str] = {}
    for line in (ROOT / "metadata.yaml").read_text(encoding="utf-8").splitlines():
        key, separator, raw_value = line.partition(":")
        assert separator == ":"
        raw = raw_value.strip()
        raw_values[key] = raw
        values[key] = raw[1:-1] if len(raw) >= 2 and raw[0] == raw[-1] == '"' else raw
    return values, raw_values


def test_metadata_and_package_versions_are_consistent() -> None:
    metadata, raw_metadata = _metadata()
    assert metadata == {
        "name": "__2718LAB_PACKAGE_IMPORT__",
        "display_name": "__2718LAB_DISPLAY_NAME__",
        "desc": "__2718LAB_DESCRIPTION__",
        "version": "0.1.0",
        "author": "2718lab contributors",
        "repo": ("https://github.com/__2718LAB_GITHUB_OWNER__/__2718LAB_REPOSITORY_NAME__"),
        "astrbot_version": ">=4.0.0",
    }
    assert raw_metadata["astrbot_version"] == '">=4.0.0"'
    assert metadata["name"].isidentifier()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package = importlib.import_module("__2718LAB_PACKAGE_IMPORT__")
    assert project["project"]["version"] == metadata["version"] == package.__version__


def test_configuration_and_runtime_requirements_are_minimal() -> None:
    schema = json.loads((ROOT / "_conf_schema.json").read_bytes())
    assert schema == {
        "enabled": {
            "type": "bool",
            "description": "Enable the plugin command.",
            "default": True,
        }
    }
    assert (ROOT / "requirements.txt").read_text(encoding="utf-8") == (
        "# AstrBot provides the plugin API at runtime.\n"
    )
