# V11 Implementation Notes

## ML lifecycle

1. `POST /api/v1/ml/datasets` snapshots eligible completed simulation results.
2. `POST /api/v1/ml/models/train` trains a deterministic ridge model locally.
3. `POST /api/v1/ml/models/{model_id}/publish` makes an immutable version eligible for inference.
4. `POST /api/v1/ml/models/{model_id}/predictions` creates an audited, idempotent prediction for a simulation run.

The model uses standardized numerical features and a closed-form ridge solution. Validation uses leave-one-out predictions so reported metrics are not in-sample training errors.

## Feature schema

`ML-FEATURES-2.0` contains topology size, scenario structure, parameter mode, iteration scale, recovery/common-cause counts and control presence. The observed `impact_score` is the target and is never included in the input feature vector.

## Persistence

Migration `0002_ml_foundation.sql` creates:

- `ml_dataset`
- `ml_model_version`
- `ml_prediction`

Every artifact records organization scope, provenance, checksum, creator and creation time. Model publication and all lifecycle mutations produce audit events.

## Compatibility

The frozen v1.0 OpenAPI snapshot is retained. Compatibility checks require every frozen path and method to remain registered while allowing the additive V11 ML routes.

## Current limitation

V11 is a research/demo ML foundation trained exclusively on synthetic simulation output. Its predictions must not be represented as production financial risk estimates or trained with real organizational data without a separate governance, privacy and validation phase.
