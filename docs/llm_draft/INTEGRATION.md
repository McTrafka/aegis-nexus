# LLM draft: integration notes (contract 0.17.0-working)

Experimental, disabled by default (`AEGIS_LLM_DRAFT_ENABLED=false`). A local model (Ollama,
`qwen2.5:7b-instruct`) turns a text description into an import-batch draft. A human reviews it,
and it goes through the regular import. Nothing is created automatically.

## Flow

1. `POST /api/v1/imports/llm-draft` (`import:upload`, CSRF) validates the input and returns **202** with a `job_id`.
   A single in-process worker runs the model (about 77 s per case on the measured setup).
2. `GET /api/v1/imports/llm-draft/{job_id}` returns `queued | running | succeeded | failed` and, when done,
   the draft. Only the user who created the job can read it (404 otherwise).
3. In the UI (Import page, "Черновик из текста") the reviewer removes wrong components and links,
   reverses wrong arrows, ticks "I checked every link" and uploads the edited batch as a normal import
   (`ai-draft-reviewed.json`). Then the usual validate, preview, commit steps apply.
4. `POST /api/v1/imports/llm-draft/{job_id}/accept` links the uploaded import to the draft in the audit log.

## Audit events

| Action | When | Details (never the input text) |
|---|---|---|
| `imports.llm_draft` | job finished (success or failure) | model, `input_sha256`, input size, validation status, counts, error code |
| `imports.llm_draft.accept` | reviewed batch uploaded | draft job id, model, `input_sha256`, import content SHA-256, AI counts, reviewer-reported edit counts |

The edit counts are reported by the client, so they are stored as `reviewer_reported`. The
authoritative record of what was imported is the import itself (content hash, validation report).

## Audit is written first

The draft is released to the user only after its `imports.llm_draft` audit record is stored. If the audit write fails
the job ends as `failed` with `llm_draft.audit_unavailable` and no draft is exposed.

## Limits and operations

- Jobs are held **in memory** (no database change): lost on restart, not shared between processes.
  With the feature enabled the API takes an exclusive lock on `AEGIS_LLM_LOCK_PATH` (default `<import root>/.llm-draft.lock`);
  a second API process **refuses to start** instead of failing later. Run **one API worker**. Finished jobs expire after `AEGIS_LLM_JOB_TTL_SECONDS` (3600).
- At most `AEGIS_LLM_MAX_ACTIVE_JOBS` (3) queued or running jobs; more get **429**.
- Only local model endpoints are accepted (localhost, private IPs, internal names). No proxy is used.
- Quality: one run on 30 synthetic cases, dependencies F1 0.58 (recall 0.46, 42 reversed arrows).
  Not measured on real documents. This is why the review step is mandatory.
- Contract: three additive operations, `info.version` 0.17.0-working (snapshot `openapi-v1.8.json`).
  `/api/v1/version` still reports the application version 0.16.2-working because no migration changed.

## Deployment

`compose.llm.yaml` adds an isolated Ollama service (profile `llm`, internal network only, read-only weights, image pinned by digest
from `AEGIS_OLLAMA_IMAGE`). Runbook: `RUNBOOK_LINUX.md` (written from the config, not yet run against a real Ollama image).

## Not done yet

- Evaluation on real infrastructure descriptions.
- A persistent job store (needs a migration, so it needs Project Lead approval).
