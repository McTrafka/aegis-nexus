# V05 implementation notes

Status: **IN REVIEW**. The package is not a production certification claim.

## Contract alignment

- JSON uses Revision 05 schema version `1.0`.
- CSV headers are case-sensitive and use comma delimiter and dot decimals.
- CSV upload is a multipart batch containing `manifest.json` and required CSV
  files; ZIP archives are rejected.
- Validation is executed synchronously in the API process for Demo MVP+, while
  the contract retains HTTP 202 for the validate operation. A dedicated worker
  remains a production option.
- Preview is mandatory and commit always creates a new draft model version.
- Graph direction remains `provider_id → dependent_id`.
- `weight` and `propagation_probability` remain separate concepts.

## Explicit compatibility decisions

- `common_cause_group_id` is present in the R05 import schema but has no target
  column in the R05 infrastructure ER model. A non-null value is therefore a
  blocking semantic validation error instead of being silently discarded.
- `parameter` provenance is not committed by an infrastructure import because
  the batch contains no simulation parameter entity.
- Uploaded source files are retained locally for audit/revalidation. Retention
  duration is an open operational decision.
- Validation reports are capped at 1,000 issues in Demo MVP+.

## Project Lead questions

1. Approve or map `common_cause_group_id` to a future scenario entity.
2. Define upload retention and secure deletion periods.
3. Decide whether synchronous Demo validation remains acceptable at the full
   25 MiB protective limit.
4. Confirm whether imported draft publication requires at least one business
   service.
