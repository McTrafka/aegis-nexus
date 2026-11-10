# V14.5 implementation notes

## Lifecycle

A profiled, policy-clean version is submitted once and moves to `review_required`. The uploader/creator cannot vote. One approval keeps the version pending; two distinct Admin reviewers approve it atomically. A reasoned rejection immediately moves it to `rejected`.

## Concurrency and integrity

Migration 0008 is forward-only. Version and submission rows are locked before votes. Database guards repeat checksum, provenance, active same-organization reviewer and blocker checks. A partial unique index prevents duplicate votes. Approved versions and profile, column, finding and provenance rows are immutable.

## Training boundary

The existing synthetic-only ML routes and model engine are unchanged. The existing `ml_training_run` external-dataset guard now accepts only a currently approved submission with two current votes and the unchanged profile checksum. V14.5 does not add a second training pipeline.

## Privacy and audit

Review responses expose decision metadata but not rationales or dataset values. Audit events contain identifiers, decision/status and checksums only. Findings, secrets and personal values remain excluded from API, audit and logs.

## Deployment

Apply migrations through `0008_external_dataset_approval.sql` before starting the updated backend. Deploy backend and synchronized frontend contract/types together. No backfill is required; existing versions must be submitted through the new workflow.

