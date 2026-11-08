# Verification — frontend 0.3.1

**Date:** 2026-11-08  
**Contract:** `0.13.0-working` / `contract/openapi-0.13.0-working.json`

| Check | Result |
|---|---|
| `npm ci` | PASS |
| Vitest unit + contract tests | 99/99 PASS |
| OpenAPI-generated TypeScript freshness | PASS |
| Strict TypeScript build | PASS |
| Vite production build | PASS |
| Backend pytest | 76/76 PASS |

The contract suite validates every client operation against OpenAPI, including exact method, route, request body, query parameters, CSRF use, `If-Match`, and `Idempotency-Key`. V13 adds complete coverage for risk register, assessments, response actions and dashboard reads.

Runtime verification is performed after deployment by `scripts/run_v13_risk_response_smoke.sh` through the same frontend reverse proxy used by the browser.
