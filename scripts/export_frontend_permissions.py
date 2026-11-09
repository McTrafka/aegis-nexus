"""Export the backend RBAC matrix for the frontend.

Writes ``frontend/contract/permissions.json``: role → permissions (from ``ROLE_PERMISSIONS``) and
"METHOD /path" → permissions required by the route's ``require_permission`` dependencies.
An empty list means the route only requires authentication or checks access per object
(for example draft vs published models). The frontend uses this file only to hide or disable
controls; the backend remains the authority (HTTP 403).

Usage: ``python scripts/export_frontend_permissions.py [--check]``
"""

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend" / "src"))

from aegis_nexus.main import app  # noqa: E402
from aegis_nexus.permissions import ROLE_PERMISSIONS  # noqa: E402

TARGET = PROJECT_ROOT / "frontend" / "contract" / "permissions.json"


def _route_permissions(dependant) -> set[str]:
    found: set[str] = set()
    for sub in dependant.dependencies:
        call = sub.call
        code = getattr(call, "__code__", None)
        if code is not None and call.__closure__ and "permission" in code.co_freevars:
            value = call.__closure__[code.co_freevars.index("permission")].cell_contents
            found.add(str(value.value if hasattr(value, "value") else value))
        found |= _route_permissions(sub)
    return found


def build() -> dict:
    documented = {
        f"{method.upper()} {path}"
        for path, item in app.openapi()["paths"].items()
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    }
    operations: dict[str, list[str]] = {}
    # Обход всех маршрутов (включая вложенные роутеры); тип не проверяется — достаточно dependant/methods.
    stack = list(app.routes)
    while stack:
        route = stack.pop()
        stack.extend(getattr(route, "routes", None) or [])
        dependant = getattr(route, "dependant", None)
        methods = getattr(route, "methods", None)
        if dependant is None or not methods:
            continue
        for method in sorted(set(methods) - {"HEAD", "OPTIONS"}):
            key = f"{method} {route.path}"
            if key in documented:
                operations[key] = sorted(set(operations.get(key, [])) | _route_permissions(dependant))
    missing = documented - operations.keys()
    if missing:
        raise RuntimeError(f"routes not found for documented operations: {sorted(missing)[:5]}")
    return {
        "roles": {role.value: sorted(p.value for p in perms) for role, perms in ROLE_PERMISSIONS.items()},
        "operations": dict(sorted(operations.items())),
    }


def encoded(document: dict) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if the checked-in file is outdated")
    args = parser.parse_args()
    current = encoded(build())
    if args.check:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != current:
            raise SystemExit(f"FAIL: {TARGET.relative_to(PROJECT_ROOT)} is outdated; run scripts/export_frontend_permissions.py")
        print("PASS: frontend permissions match backend RBAC")
    else:
        TARGET.write_text(current, encoding="utf-8")
        print(f"WROTE {TARGET.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
