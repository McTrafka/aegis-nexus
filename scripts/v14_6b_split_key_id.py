#!/usr/bin/env python3
"""Print the non-secret ID of a V14.6b split key (Stage 2C, C0.7).

    python3 -I scripts/v14_6b_split_key_id.py <key-file>

ID = SHA-256("aegis.ml.prep.split-key-id.v1" || 0x1F || key), lowercase hex, where
``key`` is the file content without surrounding whitespace (as the worker reads it,
aegis_nexus.settings.Settings.ml_split_key). Same formula as
aegis_nexus.ml_prepare.split.split_key_id; standard library only, so it runs on the
host without the application. The key itself is never printed.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import sys

DOMAIN = b"aegis.ml.prep.split-key-id.v1"


def split_key_id(key: bytes) -> str:
    if len(key) < 32:
        raise ValueError("split key must be at least 32 bytes")
    return hashlib.sha256(DOMAIN + b"\x1f" + key).hexdigest()


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: v14_6b_split_key_id.py <key-file>", file=sys.stderr)
        return 2
    try:
        key = Path(argv[0]).read_bytes().strip()
        print(split_key_id(key))
    except (OSError, ValueError) as error:
        print(f"ERROR: {type(error).__name__}: split key file is unavailable or too short", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
