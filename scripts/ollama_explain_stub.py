"""Deterministic stand-in for a local Ollama server, for the LLM explanation E2E (issue #84).

NOT a model and says nothing about the quality of a real one: it answers /api/chat from fixed
rules so that the server-side checks can be tested on a real API and PostgreSQL 17.

Behaviour per request, read from files in $STUB_DIR (written by scripts/llm_explain_e2e.py):
  stub-mode   correct (default) | invented | wrong_kind | free_text
  stub-delay  seconds to wait before answering (browser check of the waiting state)
Every request body is appended to $STUB_DIR/stub-requests.jsonl so that the test can check
exactly what reached the "model" (no asset names, the fixed system prompt, the JSON schema).
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import time

STUB_DIR = Path(os.environ.get("STUB_DIR", "/work"))


def setting(name: str, default: str) -> str:
    try:
        return (STUB_DIR / name).read_text(encoding="utf-8").strip() or default
    except OSError:
        return default


def answer(facts: list[dict], mode: str) -> str:
    ids = {fact["fact_id"] for fact in facts}
    if mode == "free_text":
        return "The system is safe and nothing is at risk."
    if mode == "invented":
        return json.dumps({"statements": [{"template": "overall_impact", "fact_ids": ["F-IMPACT"]},
                                          {"template": "asset_affected", "fact_ids": ["F-ASSET-99"]}]})
    if mode == "wrong_kind":
        return json.dumps({"statements": [{"template": "overall_impact", "fact_ids": ["F-MODE"]}]})
    statements = [{"template": "overall_impact", "fact_ids": ["F-IMPACT"]},
                  {"template": "mode_meaning", "fact_ids": ["F-MODE"]}]
    if {"F-ZERO", "F-ITER"} <= ids:
        statements.append({"template": "no_impact_share", "fact_ids": ["F-ZERO", "F-ITER"]})
    if {"F-P50", "F-P95"} <= ids:
        statements.append({"template": "typical_and_tail", "fact_ids": ["F-P50", "F-P95"]})
    # every affected asset that still fits into the 6 statements (order of the server's fact ids)
    assets = sorted(i for i in ids if i.startswith("F-ASSET-"))
    for asset in assets[: max(0, 6 - len(statements))]:
        statements.append({"template": "asset_affected", "fact_ids": [asset]})
    return json.dumps({"statements": statements[:6]})


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, body: dict) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/tags":
            self._json(200, {"models": [{"name": "stub-explainer"}]})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/chat":
            self._json(404, {"error": "not found"})
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
        with (STUB_DIR / "stub-requests.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(body, ensure_ascii=False) + "\n")
        delay = float(setting("stub-delay", "0"))
        if delay > 0:
            time.sleep(min(delay, 30))
        user = next(m["content"] for m in body["messages"] if m["role"] == "user")
        content = answer(json.loads(user)["facts"], setting("stub-mode", "correct"))
        self._json(200, {"model": body.get("model"), "message": {"role": "assistant", "content": content}, "done": True})

    def log_message(self, *_args) -> None:  # quiet
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 11434), Handler).serve_forever()
