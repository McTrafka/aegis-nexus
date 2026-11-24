"""Run the LLM draft evaluation against a LOCAL Ollama server and write metrics.

Usage (from the repository root, see docs/llm_draft/RUNBOOK_WINDOWS.md):

    python benchmarks/llm_draft/run_eval.py --model qwen2.5:7b-instruct --cases 30 \
        --out benchmarks/llm_draft/results/<name>.json

``--mock oracle|noisy`` exercises the harness without a model. Mock numbers are NOT
quality results and are labelled as such in the output file.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
import platform
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aegis_nexus import llm_draft  # noqa: E402
from llm_eval import SEED, aggregate, generate_cases, mock_chat, score_case  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="qwen2.5:7b-instruct")
    parser.add_argument("--cases", type=int, default=30)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--mock", choices=["oracle", "noisy"], default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    cases = generate_cases(args.cases, args.seed)
    chat = mock_chat(args.mock, cases) if args.mock else llm_draft.ollama_chat
    started = datetime.now(UTC)
    scores = []
    latencies = []
    for index, case in enumerate(cases, start=1):
        began = time.monotonic()
        draft = None
        status = None
        error = None
        try:
            result = llm_draft.generate_draft(
                case.text,
                base_url=args.base_url,
                llm_model=args.model,
                timeout_seconds=args.timeout,
                max_input_chars=50000,
                chat=chat,
            )
            draft, status = result.draft, result.validation.get("status")
        except llm_draft.LlmDraftError as exc:
            error = exc.code
        elapsed = time.monotonic() - began
        latencies.append(elapsed)
        score = score_case(case, draft, status)
        score["seconds"] = round(elapsed, 2)
        score["error"] = error
        scores.append(score)
        print(f"[{index}/{len(cases)}] {case.case_id} {elapsed:5.1f}s "
              f"comp tp/fp/fn={score['components']['tp']}/{score['components']['fp']}/{score['components']['fn']} "
              f"dep tp/fp/fn={score['dependencies']['tp']}/{score['dependencies']['fp']}/{score['dependencies']['fn']} "
              f"{status or error}", flush=True)

    report = {
        "WARNING": (
            "MOCK RUN: harness test only, not a model quality result"
            if args.mock
            else "Synthetic templated Russian text; real documents may give lower quality. "
            "Only components and dependency direction are measured."
        ),
        "meta": {
            "model": args.model if not args.mock else f"mock:{args.mock}",
            "prompt_version": llm_draft.PROMPT_VERSION,
            "generation_seed": args.seed,
            "model_seed": llm_draft.SEED,
            "temperature": 0,
            "cases": args.cases,
            "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "mean_seconds_per_case": round(sum(latencies) / len(latencies), 2) if latencies else None,
        },
        "metrics": aggregate(scores),
        "cases": scores,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2))
    print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
