#!/usr/bin/env python3
"""Print the ALTER ROLE statement that activates aegis_worker (Stage 2C, C0.4).

    python3 -I scripts/v14_6b_role_password.py <password-file> | psql ...

The password (file content without surrounding whitespace, as the worker reads it,
aegis_nexus.settings.Settings.database_url) is turned into a SCRAM-SHA-256 verifier
(RFC 5802/7677, the format PostgreSQL stores in pg_authid). Only the verifier
reaches PostgreSQL, so neither the statement, nor server logs with log_statement,
nor pg_stat_activity ever contain the clear-text password. Standard library only;
the output goes to a pipe and is never printed to a terminal by the activation script.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from pathlib import Path
import re
import sys

ITERATIONS = 4096
# Generated passwords are base64 (v14_6b_worker_activate.sh --prepare); SASLprep is
# the identity for this alphabet, so the verifier matches what libpq sends.
ALPHABET = re.compile(r"[A-Za-z0-9+/=]{32,128}")


def scram_verifier(password: bytes, salt: bytes, iterations: int = ITERATIONS) -> str:
    salted = hashlib.pbkdf2_hmac("sha256", password, salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    b64 = lambda raw: base64.b64encode(raw).decode("ascii")  # noqa: E731
    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def statement(password: bytes, salt: bytes) -> str:
    return (f"/* q:set_login */ ALTER ROLE aegis_worker LOGIN CONNECTION LIMIT 3 "
            f"PASSWORD '{scram_verifier(password, salt)}';")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: v14_6b_role_password.py <password-file>", file=sys.stderr)
        return 2
    try:
        password = Path(argv[0]).read_bytes().strip()
    except OSError:
        print("ERROR: worker password file is unavailable", file=sys.stderr)
        return 1
    if not ALPHABET.fullmatch(password.decode("ascii", errors="replace")):
        print("ERROR: worker password must be 32-128 base64 characters", file=sys.stderr)
        return 1
    print(statement(password, os.urandom(16)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
