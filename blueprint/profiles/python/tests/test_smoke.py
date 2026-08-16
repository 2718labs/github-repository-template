"""Smoke coverage for the generated public package."""

from __2718LAB_PACKAGE_IMPORT__ import __version__, hello


def test_public_package_smoke() -> None:
    assert __version__ == "0.1.0"
    assert hello() == "Hello from __2718LAB_DISPLAY_NAME__!"
