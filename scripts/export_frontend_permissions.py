"""Export the backend RBAC matrix for the frontend.

Writes ``frontend/contract/permissions.json``: role → permissions (``ROLE_PERMISSIONS``) and
"METHOD /path" → permissions required by the route's ``require_permission`` dependencies.

Route permissions are read from the router source code (``Annotated[..., Depends(require_permission(
Permission.X))]`` aliases and inline ``require_permission`` calls), so the export does not depend on
FastAPI internals. The result is cross-checked against ``app.openapi()``: every documented operation
must be found. An empty list means the route only requires authentication or checks access per
object (for example draft vs published models).

The frontend uses this file only to hide or disable controls; the backend remains the authority (403).

Usage: ``python scripts/export_frontend_permissions.py [--check]``
"""

import argparse
import ast
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT_ROOT / "backend" / "src"
ROUTERS = SOURCE / "aegis_nexus" / "routers"
TARGET = PROJECT_ROOT / "frontend" / "contract" / "permissions.json"
API_PREFIX = "/api/v1"
METHODS = {"get", "post", "put", "patch", "delete"}

sys.path.insert(0, str(SOURCE))

from aegis_nexus.main import app  # noqa: E402
from aegis_nexus.permissions import Permission, ROLE_PERMISSIONS  # noqa: E402


def _permissions_in(node: ast.AST) -> set[str]:
    found: set[str] = set()
    for item in ast.walk(node):
        if isinstance(item, ast.Call) and getattr(item.func, "id", None) == "require_permission":
            argument = item.args[0]
            if isinstance(argument, ast.Attribute):
                found.add(Permission[argument.attr].value)
    return found


def _router_operations(path: Path) -> dict[str, set[str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    prefix = ""
    aliases: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "APIRouter":
            for keyword in node.keywords:
                if keyword.arg == "prefix" and isinstance(keyword.value, ast.Constant):
                    prefix = keyword.value.value
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            permissions = _permissions_in(node.value)
            if permissions:
                aliases[node.targets[0].id] = permissions
    operations: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr in METHODS
                and getattr(decorator.func.value, "id", "") == "router"
            ):
                continue
            route = API_PREFIX + prefix + decorator.args[0].value
            found = _permissions_in(decorator)
            arguments = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            for argument in arguments:
                if argument.annotation is None:
                    continue
                for name in ast.walk(argument.annotation):
                    if isinstance(name, ast.Name) and name.id in aliases:
                        found |= aliases[name.id]
                found |= _permissions_in(argument.annotation)
            for default in node.args.defaults + [d for d in node.args.kw_defaults if d is not None]:
                found |= _permissions_in(default)
            operations[f"{decorator.func.attr.upper()} {route}"] = found
    return operations


def build() -> dict:
    operations: dict[str, set[str]] = {}
    for path in sorted(ROUTERS.glob("*.py")):
        for key, permissions in _router_operations(path).items():
            operations[key] = operations.get(key, set()) | permissions
    documented = {
        f"{method.upper()} {route}"
        for route, item in app.openapi()["paths"].items()
        for method in item
        if method in METHODS
    }
    missing = sorted(documented - operations.keys())
    if missing:
        raise RuntimeError(f"documented operations not found in routers: {missing[:5]}")
    return {
        "roles": {role.value: sorted(p.value for p in perms) for role, perms in ROLE_PERMISSIONS.items()},
        "operations": {key: sorted(operations[key]) for key in sorted(documented)},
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
