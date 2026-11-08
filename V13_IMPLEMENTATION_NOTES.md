# V13 implementation notes

## API

- `GET|POST /api/v1/risks`
- `GET|PATCH /api/v1/risks/{risk_id}`
- `GET|POST /api/v1/risks/{risk_id}/assessments`
- `GET|POST /api/v1/risks/{risk_id}/actions`
- `PATCH /api/v1/risk-actions/{action_id}`
- `GET /api/v1/risk-dashboard`

All writes require CSRF validation and role permissions. Resource updates require `If-Match`; ETags are derived from canonical resource documents. Input models forbid unknown fields.

## Data integrity

- Every row is organization-scoped.
- Cross-references are checked against the current organization before insert.
- Assessments are append-only and checksummed.
- Risk/action updates increment `version_no` under a row lock.
- A completed response action receives `completed_at`; other statuses clear it.
- Audit entries are written in the same transaction as each mutation.

## Verification baseline

- Backend: 76 pytest tests.
- Frontend: 99 Vitest tests including exact method/path/payload contract coverage.
- TypeScript and Vite production build pass.
- Runtime smoke covers create, assess, treat, complete, close and dashboard reads.

## Known boundary

V13 implements the persisted risk register and treatment plan. A non-persisting “what-if” preview endpoint and risk-signal ingestion remain future work; the UI labels that boundary explicitly.
