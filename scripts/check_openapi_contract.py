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


def encoded_contract() -> bytes:
    return (json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n").encode()


parser = argparse.ArgumentParser(description="Check the frozen AEGIS OpenAPI contract")
parser.add_argument("--write", action="store_true", help="replace the snapshot intentionally")
args = parser.parse_args()
current = encoded_contract()

if args.write:
    SNAPSHOT.write_bytes(current)
    print(f"WROTE {SNAPSHOT}")
elif not SNAPSHOT.exists() or SNAPSHOT.read_bytes() != current:
    raise SystemExit("FAIL: runtime OpenAPI differs from the frozen v1.0 snapshot")

print(f"PASS: OpenAPI v1.0 sha256={sha256(current).hexdigest()}")
