# Verification — frontend 0.4.0

**Date:** 2026-11-10  
**Contract:** `0.13.0-working` / `contract/openapi-0.13.0-working.json` (после Backend V14.5)

| Check | Result |
|---|---|
| OpenAPI-generated TypeScript freshness (`gen:api` → `schema.d.ts`) | PASS — без изменений |
| Strict TypeScript (`tsc`, src + e2e) | PASS |
| Vitest unit + contract tests | 159/159 PASS |
| Playwright smoke (Chromium) | 9/9 PASS |
| `npm run check:dist` (мок-данные в production-сборке) | PASS; негативная проверка с подложенной фикстурой — FAIL, как ожидается |
| CI (GitHub Actions) | см. PR — Backend pytest, Frontend test + build, Playwright smoke, Docker, secret scan |

V14.5 smoke covers: registry (25 uploads, pagination, status filter, row → asset), submission by the creator,
self-approval blocked for the submitter, first approval by a second admin, «awaiting second decision»,
duplicate vote blocked, second independent approval → `approved`. Every mocked request and fixture is
validated against OpenAPI; the suite fails on any contract violation.

Runtime verification after deployment: open «Риски → Внешние датасеты», upload a file, run validation,
record provenance, submit as the creator, approve as two other Admin users.

---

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
