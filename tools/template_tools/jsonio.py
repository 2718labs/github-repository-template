"""One canonical UTF-8 JSON-line writer for public template CLIs."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence


def write_canonical_json(payload: Mapping[str, object]) -> None:
    """Write exactly one sorted compact JSON object followed by one physical LF."""
    line = (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        + b"\n"
    )
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()


def error_result(code: int, error: str) -> dict[str, object]:
    """Return the stable public CLI usage/domain error object."""
    return {"code": code, "error": error, "status": "error"}


def arguments_are_utf8(arguments: Sequence[object]) -> bool:
    """Return true only for public argv strings encodable as strict UTF-8."""
    for argument in arguments:
        if not isinstance(argument, str):
            return False
        try:
            argument.encode("utf-8")
        except UnicodeEncodeError:
            return False
    return True
