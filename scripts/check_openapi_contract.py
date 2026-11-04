import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "backend" / "src"
SNAPSHOT = SOURCE_ROOT / "aegis_nexus" / "openapi-v1.0.json"
sys.path.insert(0, str(SOURCE_ROOT))

from aegis_nexus.main import app  # noqa: E402


def encoded_contract(document: dict) -> bytes:
    return (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()


parser = argparse.ArgumentParser(description="Check the frozen AEGIS OpenAPI contract")
parser.add_argument("--write", action="store_true", help="replace the snapshot intentionally")
args = parser.parse_args()
current_document = app.openapi()
current = encoded_contract(current_document)

if args.write:
    SNAPSHOT.write_bytes(current)
    print(f"WROTE {SNAPSHOT}")
elif not SNAPSHOT.exists():
    raise SystemExit("FAIL: frozen v1.0 snapshot is missing")
else:
    frozen = json.loads(SNAPSHOT.read_text())
    for path, operations in frozen["paths"].items():
        if path not in current_document["paths"]:
            raise SystemExit(f"FAIL: frozen path removed: {path}")
        for method in operations:
            if method in {"get", "post", "put", "patch", "delete"} and method not in current_document["paths"][path]:
                raise SystemExit(f"FAIL: frozen operation removed: {method.upper()} {path}")

print(f"PASS: OpenAPI v1.0 compatibility; extended sha256={sha256(current).hexdigest()}")
