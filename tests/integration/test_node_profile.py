"""Generated Node profile contract tests."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "tools" / "init.py"
NODE_ENGINE = ">=22.12.0 <23.0.0 || >=24.0.0 <25.0.0"
VITE_NODE_ENGINE = "^20.19.0 || >=22.12.0"
ESBUILD_VERSION = "0.28.2"
ESBUILD_PLATFORM_PACKAGES = {
    "@esbuild/aix-ppc64",
    "@esbuild/android-arm",
    "@esbuild/android-arm64",
    "@esbuild/android-x64",
    "@esbuild/darwin-arm64",
    "@esbuild/darwin-x64",
    "@esbuild/freebsd-arm64",
    "@esbuild/freebsd-x64",
    "@esbuild/linux-arm",
    "@esbuild/linux-arm64",
    "@esbuild/linux-ia32",
    "@esbuild/linux-loong64",
    "@esbuild/linux-mips64el",
    "@esbuild/linux-ppc64",
    "@esbuild/linux-riscv64",
    "@esbuild/linux-s390x",
    "@esbuild/linux-x64",
    "@esbuild/netbsd-arm64",
    "@esbuild/netbsd-x64",
    "@esbuild/openbsd-arm64",
    "@esbuild/openbsd-x64",
    "@esbuild/openharmony-arm64",
    "@esbuild/sunos-x64",
    "@esbuild/win32-arm64",
    "@esbuild/win32-ia32",
    "@esbuild/win32-x64",
}
ESBUILD_RESOLUTION_SUBSET_SHA256 = (
    "0c5a80518fb264cc34d0852ddb473ebdb56182b26fd9c5367e44d3208a7ed096"
)
LOCK_ENTRY = re.compile(r"^  (?P<key>\S.*?):(?: \{\})?$")


def lock_section_entries(lock_text: str, section: str) -> dict[str, list[str]]:
    marker = f"\n{section}:\n"
    assert marker in lock_text
    content = lock_text.split(marker, maxsplit=1)[1]
    if section == "packages":
        content = content.split("\nsnapshots:\n", maxsplit=1)[0]

    entries: dict[str, list[str]] = {}
    key: str | None = None
    body: list[str] = []
    for line in content.splitlines():
        match = LOCK_ENTRY.fullmatch(line)
        if match is not None:
            if key is not None:
                entries[key] = body
            key = match["key"]
            body = []
        elif key is not None:
            body.append(line)
    if key is not None:
        entries[key] = body
    return entries


def lock_name_and_version(key: str) -> tuple[str, str]:
    name, version = key.strip("'").rsplit("@", maxsplit=1)
    return name, version


def is_esbuild_package(name: str) -> bool:
    return name == "esbuild" or name.startswith("@esbuild/")


def esbuild_lock_entries(lock_text: str, section: str) -> dict[str, tuple[str, list[str]]]:
    return {
        name: (version, body)
        for key, body in lock_section_entries(lock_text, section).items()
        for name, version in [lock_name_and_version(key)]
        if is_esbuild_package(name)
    }


def normalized_esbuild_resolution_subset(lock_text: str) -> str:
    records: list[str] = []
    for section in ("packages", "snapshots"):
        for name, (version, body) in esbuild_lock_entries(lock_text, section).items():
            records.append(
                "|".join((section, name, version, *(line.strip() for line in body if line.strip())))
            )
    return "\n".join(sorted(records)) + "\n"


def assert_esbuild_lock_contract(lock_path: Path) -> None:
    lock_text = lock_path.read_text(encoding="utf-8")
    package_entries = esbuild_lock_entries(lock_text, "packages")
    snapshot_entries = esbuild_lock_entries(lock_text, "snapshots")
    expected_names = {"esbuild", *ESBUILD_PLATFORM_PACKAGES}

    assert set(package_entries) == expected_names
    assert set(snapshot_entries) == expected_names
    assert len(package_entries) == len(ESBUILD_PLATFORM_PACKAGES) + 1
    assert len(snapshot_entries) == len(ESBUILD_PLATFORM_PACKAGES) + 1
    assert all(version == ESBUILD_VERSION for version, _ in package_entries.values())
    assert all(version == ESBUILD_VERSION for version, _ in snapshot_entries.values())
    for _, body in package_entries.values():
        integrity = next(
            (line.strip() for line in body if line.strip().startswith("resolution: {integrity: ")),
            None,
        )
        assert integrity is not None
        assert re.fullmatch(r"resolution: \{integrity: sha512-[A-Za-z0-9+/=]+\}", integrity)

    digest = hashlib.sha256(
        normalized_esbuild_resolution_subset(lock_text).encode("utf-8")
    ).hexdigest()
    assert digest == ESBUILD_RESOLUTION_SUBSET_SHA256


def assert_vite_node_engine(lock_path: Path) -> None:
    vite_body = lock_section_entries(lock_path.read_text(encoding="utf-8"), "packages")[
        "vite@7.3.6"
    ]
    vite_engine = [line.strip() for line in vite_body if line.strip().startswith("engines: ")]
    assert vite_engine == [f"engines: {{node: {VITE_NODE_ENGINE}}}"]
    assert NODE_ENGINE.split(maxsplit=1)[0] == VITE_NODE_ENGINE.rsplit("||", maxsplit=1)[1].strip()


def test_node_profile_renders_a_locked_esm_library(tmp_path: Path) -> None:
    blueprint_package = json.loads(
        ROOT.joinpath("blueprint", "profiles", "node", "package.json").read_text(encoding="utf-8")
    )
    assert blueprint_package["scripts"]["test"] == "vitest --configLoader runner --run"
    assert_vite_node_engine(ROOT / "blueprint" / "profiles" / "node" / "pnpm-lock.yaml")
    assert blueprint_package["engines"] == {"node": NODE_ENGINE}

    target = tmp_path / "node-profile"
    result = subprocess.run(
        [
            sys.executable,
            str(INIT),
            "--profile",
            "node",
            "--name",
            "Node Profile",
            "--codeowner",
            "@2718labs/maintainers",
            "--target",
            str(target),
            "--year",
            "2026",
            "--no-default-packs",
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    package = json.loads(target.joinpath("package.json").read_text(encoding="utf-8"))
    assert package["name"] == "node-profile"
    assert package["version"] == "0.1.0"
    assert package["type"] == "module"
    assert package["packageManager"] == "pnpm@11.22.0"
    assert package["engines"] == {"node": NODE_ENGINE}
    assert package["scripts"] == {
        "build": "tsc -p tsconfig.json",
        "lint": "eslint src tests",
        "test": "vitest --configLoader runner --run",
        "typecheck": "tsc --noEmit",
    }
    assert package["devDependencies"] == {
        "@eslint/js": "^9.0.0",
        "@types/node": "^22.0.0",
        "eslint": "^9.0.0",
        "typescript": "^5.9.0",
        "typescript-eslint": "^8.0.0",
        "vitest": "^4.0.0",
    }
    assert target.joinpath("pnpm-lock.yaml").is_file()
    assert_esbuild_lock_contract(target / "pnpm-lock.yaml")
    assert target.joinpath("pnpm-workspace.yaml").read_text(encoding="utf-8") == (
        'packages:\n  - "."\nallowBuilds:\n  esbuild: true\n'
    )
    assert target.joinpath("src", "index.ts").read_text(encoding="utf-8") == (
        "export function hello(name: string): string {\n  return `Hello, ${name}!`;\n}\n"
    )
    ci = json.loads(target.joinpath(".github", "profile-ci.json").read_text(encoding="utf-8"))
    assert ci == {
        "artifact_patterns": ["dist/index.d.ts", "dist/index.js"],
        "commands": [
            ["pnpm", "install", "--frozen-lockfile"],
            ["pnpm", "lint"],
            ["pnpm", "typecheck"],
            ["pnpm", "test", "--", "--run"],
            ["pnpm", "build"],
        ],
        "schema_version": 1,
    }

    pnpm = os.environ.get("PNPM_EXECUTABLE") or shutil.which("pnpm")
    assert pnpm is not None, "a runnable pnpm executable is required for Node profile acceptance"
    for command in ci["commands"]:
        completed = subprocess.run(
            [pnpm, *command[1:]],
            cwd=target,
            check=False,
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, (
            f"{' '.join(command)}\n{completed.stdout}\n{completed.stderr}"
        )
