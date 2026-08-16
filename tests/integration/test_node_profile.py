"""Generated Node profile contract tests."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "tools" / "init.py"


def test_node_profile_renders_a_locked_esm_library(tmp_path: Path) -> None:
    blueprint_package = json.loads(
        ROOT.joinpath("blueprint", "profiles", "node", "package.json").read_text(encoding="utf-8")
    )
    assert blueprint_package["scripts"]["test"] == "vitest --configLoader runner --run"

    target = tmp_path / "node-profile"
    result = subprocess.run(
        [
            sys.executable,
            str(INIT),
            "--profile",
            "node",
            "--name",
            "Node Profile",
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
    assert package["engines"] == {"node": ">=22.0.0 <23.0.0 || >=24.0.0 <25.0.0"}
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
