"""Shared state for the install_cloud_demo.sh test doubles (backend/tests/test_install_cloud_demo.py).

Every double appends its argv to $FAKE_STATE/calls.log and keeps its state in
$FAKE_STATE/state.json. Failures are injected with FAKE_FAIL (comma-separated keys).
"""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import sys

STATE_DIR = Path(os.environ["FAKE_STATE"])
STATE_FILE = STATE_DIR / "state.json"
CALLS = STATE_DIR / "calls.log"

DEFAULT = {
    "containers": {},          # name -> {"running": bool, "health": str, "image": id}
    "images": {},              # tag -> image id
    "builds": 0,
    "roles": {},               # name -> {"attrs": {...}, "password": str, "member_of": [...]}
    "registry": [],
    "tables": [],
    "applied": [],             # migration markers in the order they were applied
    "firewall_runtime": None,  # copy of the permanent zones taken by --reload
    "firewall_ops": 0,
    "units": {"enabled": [], "active": []},
    "events": [],
}


def fails(key: str) -> bool:
    return key in [k for k in os.environ.get("FAKE_FAIL", "").split(",") if k]


def record(name: str, argv: list[str]) -> None:
    with CALLS.open("a", encoding="utf-8") as handle:
        handle.write(name + " " + " ".join(argv) + "\n")


class State:
    def __enter__(self) -> dict:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = (STATE_DIR / ".lock").open("w")
        fcntl.flock(self._lock, fcntl.LOCK_EX)
        self.data = json.loads(json.dumps(DEFAULT))
        if STATE_FILE.exists():
            self.data.update(json.loads(STATE_FILE.read_text()))
        return self.data

    def __exit__(self, *exc) -> None:
        STATE_FILE.write_text(json.dumps(self.data, indent=1))
        fcntl.flock(self._lock, fcntl.LOCK_UN)
        self._lock.close()


def die(message: str, code: int = 1) -> None:
    sys.stderr.write(message + "\n")
    sys.exit(code)
