"""Export the catalog of server problem messages for the frontend.

Writes ``frontend/src/i18n/problemCatalog.json``: every ``code`` / ``title`` / ``detail`` the backend
can send in an ``application/problem+json`` body. The SPA translates server errors by ``code`` (and
by the exact English ``detail`` when a code has several variants), see
``frontend/src/i18n/messages/problems.ts`` and ``docs/i18n.md``.

Sources are read with ``ast`` (nothing is imported or executed):

* direct calls of ``ProblemException`` and of the error classes that routers re-raise as problems
  (``LlmDraftError``, ``LlmExplainError``, ``AssetUploadError``), all with ``code=/title=/detail=``;
* helper functions that build such an exception from their own parameters
  (``_problem(status, code, title, detail)``, ``_state(...)``, ``not_found(kind)``,
  ``_translate_integrity_error(...)``): every call site of a helper is expanded with its literal
  arguments, so ``not_found("asset")`` yields ``ml.dataset.asset_not_found``.

Module-level string constants are resolved. What stays dynamic is recorded, not guessed:

* a detail that is an f-string becomes a pattern in ``detail_patterns`` (``{}`` = substituted value);
* a detail that is any other expression (``str(exc)``) sets ``dynamic_detail`` for the code;
* a code that cannot be resolved to a literal goes to ``dynamic_codes`` with its file and expression.
  Re-raises such as ``code=exc.code`` are not listed: their codes are created at the
  ``LlmDraftError(...)`` / ``LlmExplainError(...)`` / ``AssetUploadError(...)`` call sites.

Usage: ``python scripts/export_problem_catalog.py [--check]``
"""

import argparse
import ast
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT_ROOT / "backend" / "src" / "aegis_nexus"
TARGET = PROJECT_ROOT / "frontend" / "src" / "i18n" / "problemCatalog.json"

# Calls that carry (status, code, title, detail) of a problem response.
SOURCE_CALLS = {"ProblemException", "problem_response", "LlmDraftError", "LlmExplainError", "AssetUploadError"}
FIELDS = ("status", "code", "title", "detail")


class Dynamic(Exception):
    """Raised when an expression cannot be reduced to a literal string."""

    def __init__(self, expression: str, pattern: str | None = None) -> None:
        super().__init__(expression)
        self.expression = expression
        self.pattern = pattern


def _module_constants(tree: ast.Module) -> dict[str, object]:
    constants: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants[target.id] = node.value.value
    return constants


def _call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _evaluate(node: ast.expr, env: dict[str, object]) -> object:
    """Evaluate a literal-only expression: constants, names, f-strings and ``str.replace``."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise Dynamic(node.id)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(str(value.value))
            else:
                assert isinstance(value, ast.FormattedValue)
                try:
                    parts.append(str(_evaluate(value.value, env)))
                except Dynamic:
                    parts.append("{}")
        text = "".join(parts)
        if "{}" in text:
            raise Dynamic(ast.unparse(node), pattern=text)
        return text
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "replace"
        and len(node.args) == 2
    ):
        base = _evaluate(node.func.value, env)
        old, new = _evaluate(node.args[0], env), _evaluate(node.args[1], env)
        if isinstance(base, str) and isinstance(old, str) and isinstance(new, str):
            return base.replace(old, new)
    raise Dynamic(ast.unparse(node))


def _helpers(tree: ast.Module) -> dict[str, tuple[list[str], dict[str, object], ast.Call]]:
    """Functions that build a problem from their own parameters: name -> (params, defaults, call)."""
    helpers: dict[str, tuple[list[str], dict[str, object], ast.Call]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        params = [a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs]
        defaults: dict[str, object] = {}
        positional = node.args.posonlyargs + node.args.args
        for arg, default in zip(positional[len(positional) - len(node.args.defaults):], node.args.defaults):
            if isinstance(default, ast.Constant):
                defaults[arg.arg] = default.value
        for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
            if isinstance(default, ast.Constant):
                defaults[arg.arg] = default.value
        for inner in ast.walk(node):
            if not (isinstance(inner, ast.Call) and _call_name(inner) in SOURCE_CALLS):
                continue
            used = {n.id for kw in inner.keywords if kw.arg in FIELDS for n in ast.walk(kw.value) if isinstance(n, ast.Name)}
            if used & set(params):
                helpers[node.name] = (params, defaults, inner)
                break
    return helpers


def _bind(params: list[str], defaults: dict[str, object], call: ast.Call, env: dict[str, object]) -> dict[str, object]:
    bound: dict[str, object] = dict(defaults)
    for name, arg in zip(params, call.args):
        try:
            bound[name] = _evaluate(arg, env)
        except Dynamic:
            bound.pop(name, None)
    for kw in call.keywords:
        if kw.arg:
            try:
                bound[kw.arg] = _evaluate(kw.value, env)
            except Dynamic:
                bound.pop(kw.arg, None)
    return bound


class Collector:
    def __init__(self) -> None:
        self.codes: dict[str, dict] = {}
        self.dynamic_codes: list[dict] = []

    def add(self, file: str, source: ast.Call, env: dict[str, object]) -> None:
        kwargs = {kw.arg: kw.value for kw in source.keywords if kw.arg}
        if "code" not in kwargs:
            return
        values: dict[str, object] = {}
        patterns: dict[str, str] = {}
        failed: dict[str, str] = {}
        for field in FIELDS:
            if field not in kwargs:
                continue
            try:
                values[field] = _evaluate(kwargs[field], env)
            except Dynamic as exc:
                failed[field] = exc.expression
                if exc.pattern is not None:
                    patterns[field] = exc.pattern
        if "code" in failed:
            expression = failed["code"]
            if expression.endswith((".code",)) and "{" not in expression:
                return  # re-raise of an already built error: its call site is collected itself
            self.dynamic_codes.append(
                {
                    "file": file,
                    "code": patterns.get("code", expression),
                    "title": values.get("title", patterns.get("title", failed.get("title"))),
                    "detail": values.get("detail", patterns.get("detail", failed.get("detail"))),
                    "status": values.get("status"),
                }
            )
            return
        code = str(values["code"])
        entry = self.codes.setdefault(
            code, {"statuses": set(), "titles": set(), "details": set(), "detail_patterns": set(), "dynamic": False}
        )
        if isinstance(values.get("status"), int):
            entry["statuses"].add(values["status"])
        if isinstance(values.get("title"), str):
            entry["titles"].add(values["title"])
        elif "title" in patterns:
            entry["titles"].add(patterns["title"])
        if isinstance(values.get("detail"), str):
            entry["details"].add(values["detail"])
        elif "detail" in patterns:
            entry["detail_patterns"].add(patterns["detail"])
        elif "detail" in failed:
            entry["dynamic"] = True

    def result(self) -> dict:
        codes: dict[str, dict] = {}
        for code in sorted(self.codes):
            entry = self.codes[code]
            titles = sorted(entry["titles"])
            item: dict = {"statuses": sorted(entry["statuses"]), "title": titles[0] if titles else ""}
            if len(titles) > 1:
                item["extra_titles"] = titles[1:]
            item["details"] = sorted(entry["details"])
            if entry["detail_patterns"]:
                item["detail_patterns"] = sorted(entry["detail_patterns"])
            if entry["dynamic"]:
                item["dynamic_detail"] = True
            codes[code] = item
        rows = sorted(self.dynamic_codes, key=lambda row: json.dumps(row, sort_keys=True, default=str))
        unique = [row for index, row in enumerate(rows) if index == 0 or row != rows[index - 1]]
        return {"version": 1, "codes": codes, "dynamic_codes": unique}


def build() -> dict:
    collector = Collector()
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        env = _module_constants(tree)
        relative = path.relative_to(SOURCE).as_posix()
        helpers = _helpers(tree)
        helper_calls = {id(call) for _, _, call in helpers.values()}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name in SOURCE_CALLS:
                if id(node) in helper_calls:
                    continue  # template inside a helper; expanded at its call sites
                collector.add(relative, node, env)
            elif name in helpers and isinstance(node.func, ast.Name):
                params, defaults, template = helpers[name]
                collector.add(relative, template, {**env, **_bind(params, defaults, node, env)})
    return collector.result()


def encoded(catalog: dict) -> str:
    return json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail when the committed file is stale")
    args = parser.parse_args()
    expected = encoded(build())
    if args.check:
        actual = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if actual != expected:
            print(f"{TARGET.relative_to(PROJECT_ROOT)} is stale; run python scripts/export_problem_catalog.py", file=sys.stderr)
            return 1
        print("problem catalog is up to date")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(expected, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
