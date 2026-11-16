from __future__ import annotations

from datetime import datetime
import json
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.ml_engine import (
    FEATURE_NAMES,
    ML_ALGORITHM,
    ML_FEATURE_SCHEMA_VERSION,
    build_dataset_document,
    canonical_hash,
    feature_vector,
    predict,
    risk_band,
    train_ridge,
)
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.settings import get_settings


router = APIRouter(tags=["Synthetic ML"])

DatasetManager = Annotated[
    AuthenticatedUser, Depends(require_permission(Permission.ML_DATASET_MANAGE))
]
ModelTrainer = Annotated[
    AuthenticatedUser, Depends(require_permission(Permission.ML_MODEL_TRAIN))
]
ModelPublisher = Annotated[
    AuthenticatedUser, Depends(require_permission(Permission.ML_MODEL_PUBLISH))
]
InferenceUser = Annotated[
    AuthenticatedUser, Depends(require_permission(Permission.ML_INFERENCE))
]
MlReader = Annotated[
    AuthenticatedUser, Depends(require_permission(Permission.ML_READ))
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DatasetCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    max_runs: int = Field(default=200, ge=4, le=1000)


class DatasetRead(BaseModel):
    id: UUID
    name: str
    version_no: int
    feature_schema_version: str
    row_count: int
    checksum: str
    validation_status: str
    created_at: datetime


class DatasetPage(BaseModel):
    items: list[DatasetRead]
    total: int


class TrainCreate(StrictModel):
    dataset_id: UUID
    name: str = Field(min_length=1, max_length=200)
    alpha: float = Field(default=1.0, ge=0.0001, le=10000)


class ModelRead(BaseModel):
    id: UUID
    dataset_id: UUID
    name: str
    version_no: int
    status: Literal["draft", "published", "archived"]
    algorithm: str
    feature_schema_version: str
    metrics: dict[str, Any]
    checksum: str
    created_at: datetime
    published_at: datetime | None = None


class ModelPage(BaseModel):
    items: list[ModelRead]
    total: int


class PredictionCreate(StrictModel):
    run_id: UUID


class PredictionRead(BaseModel):
    id: UUID
    model_id: UUID
    run_id: UUID
    predicted_impact_score: float
    risk_band: str
    validation_status: str
    feature_checksum: str
    prediction_checksum: str
    created_at: datetime


def _feature_query(include_result: bool) -> str:
    result_columns = (
        ", result.impact_score, result.result_checksum"
        if include_result
        else ""
    )
    result_join = "JOIN simulation_result result ON result.run_id = sr.id" if include_result else ""
    return f"""
        SELECT sr.id AS run_id, sr.control_set_id, sr.iteration_count,
               sps.mode::text AS mode, sps.max_steps
               {result_columns},
               (SELECT count(*) FROM technical_component tc WHERE tc.model_id = sr.model_id)
                   AS component_count,
               (SELECT count(*) FROM dependency d WHERE d.model_id = sr.model_id)
                   AS dependency_count,
               (SELECT count(*) FROM business_service bs WHERE bs.model_id = sr.model_id)
                   AS service_count,
               (SELECT count(*) FROM redundancy_group rg WHERE rg.model_id = sr.model_id)
                   AS redundancy_group_count,
               (SELECT count(*) FROM scenario_seed ss
                    WHERE ss.scenario_version_id = sr.scenario_version_id)
                   AS scenario_seed_count,
               (SELECT count(*) FROM scenario_recovery recovery
                    WHERE recovery.scenario_version_id = sr.scenario_version_id)
                   AS recovery_rule_count,
               (SELECT count(*) FROM common_cause_event cce
                    WHERE cce.scenario_version_id = sr.scenario_version_id)
                   AS common_cause_count,
               (SELECT coalesce(avg(
                   CASE tc.criticality::text
                       WHEN 'critical' THEN 1.0
                       WHEN 'high' THEN 0.75
                       WHEN 'medium' THEN 0.5
                       WHEN 'low' THEN 0.25
                       ELSE 0.0
                   END
               ), 0) FROM technical_component tc
                    WHERE tc.model_id = sr.model_id)
                   AS average_criticality,
               (SELECT coalesce(avg(d.weight), 0) FROM dependency d
                    WHERE d.model_id = sr.model_id)
                   AS average_dependency_weight
        FROM simulation_run sr
        JOIN simulation_parameter_set sps ON sps.id = sr.parameter_set_version_id
        {result_join}
    """


@router.get("/ml-capabilities")
def ml_capabilities(user: MlReader) -> dict[str, Any]:
    return {
        "synthetic_only": True,
        "local_execution": True,
        "cloud_services": False,
        "feature_schema_version": ML_FEATURE_SCHEMA_VERSION,
        "algorithm": ML_ALGORITHM,
        "feature_names": list(FEATURE_NAMES),
        "minimum_training_rows": 4,
        "validation": "leave_one_out",
        # V14.6a: governed external datasets reach eligibility and feature mapping.
        # V14.6b: data preparation (prepare jobs) when the worker flag is on and a
        # valid split key ID is configured (Stage 2C, C0.7).
        # Training, inference and publication on them stay disabled.
        "approved_external": {
            "eligibility": True,
            "mapping": True,
            "worker": get_settings().ml_worker_ready,
            "training": False,
            "inference": False,
            "publication": False,
        },
    }


@router.post("/ml/datasets", response_model=DatasetRead, status_code=201)
def create_dataset(payload: DatasetCreate, request: Request, user: DatasetManager) -> DatasetRead:
    validate_csrf(request, user)
    dataset_id = uuid4()
    with get_engine().begin() as connection:
        rows = connection.execute(
            text(
                _feature_query(True)
                + """
                  WHERE sr.organization_id = :organization_id
                    AND sr.status = 'completed'
                    AND result.validation_status = 'synthetic_only'
                  ORDER BY sr.created_at DESC, sr.id DESC
                  LIMIT :max_runs
                """
            ),
            {"organization_id": user.organization_id, "max_runs": payload.max_runs},
        ).mappings().all()
        if len(rows) < 4:
            raise ProblemException(
                status=409,
                code="ml.insufficient_training_data",
                title="Insufficient synthetic training data",
                detail="At least four completed synthetic simulation results are required",
                extra={"available_rows": len(rows), "required_rows": 4},
            )
        document = build_dataset_document([dict(row) for row in rows])
        version_no = connection.execute(
            text(
                "SELECT coalesce(max(version_no), 0) + 1 FROM ml_dataset "
                "WHERE organization_id = :organization_id AND name = :name"
            ),
            {"organization_id": user.organization_id, "name": payload.name},
        ).scalar_one()
        created = connection.execute(
            text(
                """
                INSERT INTO ml_dataset (
                    id, organization_id, name, version_no, feature_schema_version,
                    row_count, source_run_ids, dataset_document, checksum,
                    validation_status, created_by
                ) VALUES (
                    :id, :organization_id, :name, :version_no, :feature_schema_version,
                    :row_count, CAST(:source_run_ids AS jsonb),
                    CAST(:dataset_document AS jsonb), :checksum,
                    'synthetic_only', :created_by
                )
                RETURNING id, name, version_no, feature_schema_version, row_count,
                          checksum, validation_status, created_at
                """
            ),
            {
                "id": dataset_id,
                "organization_id": user.organization_id,
                "name": payload.name,
                "version_no": version_no,
                "feature_schema_version": ML_FEATURE_SCHEMA_VERSION,
                "row_count": len(rows),
                "source_run_ids": json.dumps([str(row["run_id"]) for row in rows]),
                "dataset_document": json.dumps(document, sort_keys=True),
                "checksum": document["checksum"],
                "created_by": user.id,
            },
        ).mappings().one()
        append_audit(
            connection,
            user=user,
            action="ml.datasets.create",
            object_type="ml_dataset",
            object_id=dataset_id,
            result="success",
            correlation_id=request.state.correlation_id,
            after_hash=document["checksum"],
            details={"row_count": len(rows), "synthetic_only": True},
        )
    return DatasetRead(**created)


@router.get("/ml/datasets", response_model=DatasetPage)
def list_datasets(user: MlReader, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> DatasetPage:
    with get_engine().connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT id, name, version_no, feature_schema_version, row_count,
                       checksum, validation_status, created_at
                FROM ml_dataset WHERE organization_id = :organization_id
                ORDER BY created_at DESC, id DESC LIMIT :limit
                """
            ),
            {"organization_id": user.organization_id, "limit": limit},
        ).mappings().all()
        total = connection.execute(
            text("SELECT count(*) FROM ml_dataset WHERE organization_id = :organization_id"),
            {"organization_id": user.organization_id},
        ).scalar_one()
    return DatasetPage(items=[DatasetRead(**row) for row in rows], total=total)


@router.post("/ml/models/train", response_model=ModelRead, status_code=201)
def train_model(payload: TrainCreate, request: Request, user: ModelTrainer) -> ModelRead:
    validate_csrf(request, user)
    model_id = uuid4()
    with get_engine().begin() as connection:
        dataset = connection.execute(
            text(
                """
                SELECT id, feature_schema_version, dataset_document, checksum
                FROM ml_dataset
                WHERE id = :id AND organization_id = :organization_id
                """
            ),
            {"id": payload.dataset_id, "organization_id": user.organization_id},
        ).mappings().one_or_none()
        if dataset is None:
            raise ProblemException(
                status=404,
                code="ml.dataset_not_found",
                title="ML dataset not found",
                detail="The requested synthetic dataset was not found",
            )
        try:
            document = train_ridge(dict(dataset["dataset_document"]), payload.alpha)
        except ValueError as exc:
            raise ProblemException(
                status=422,
                code="ml.training_rejected",
                title="ML training rejected",
                detail=str(exc),
            ) from exc
        version_no = connection.execute(
            text(
                "SELECT coalesce(max(version_no), 0) + 1 FROM ml_model_version "
                "WHERE organization_id = :organization_id AND name = :name"
            ),
            {"organization_id": user.organization_id, "name": payload.name},
        ).scalar_one()
        created = connection.execute(
            text(
                """
                INSERT INTO ml_model_version (
                    id, organization_id, dataset_id, name, version_no, status,
                    algorithm, feature_schema_version, hyperparameters, metrics,
                    model_document, checksum, validation_status, created_by
                ) VALUES (
                    :id, :organization_id, :dataset_id, :name, :version_no, 'draft',
                    :algorithm, :feature_schema_version, CAST(:hyperparameters AS jsonb),
                    CAST(:metrics AS jsonb), CAST(:model_document AS jsonb),
                    :checksum, 'synthetic_only', :created_by
                )
                RETURNING id, dataset_id, name, version_no, status, algorithm,
                          feature_schema_version, metrics, checksum, created_at, published_at
                """
            ),
            {
                "id": model_id,
                "organization_id": user.organization_id,
                "dataset_id": payload.dataset_id,
                "name": payload.name,
                "version_no": version_no,
                "algorithm": ML_ALGORITHM,
                "feature_schema_version": dataset["feature_schema_version"],
                "hyperparameters": json.dumps({"alpha": payload.alpha}, sort_keys=True),
                "metrics": json.dumps(document["metrics"], sort_keys=True),
                "model_document": json.dumps(document, sort_keys=True),
                "checksum": document["checksum"],
                "created_by": user.id,
            },
        ).mappings().one()
        append_audit(
            connection,
            user=user,
            action="ml.models.train",
            object_type="ml_model_version",
            object_id=model_id,
            result="success",
            correlation_id=request.state.correlation_id,
            after_hash=document["checksum"],
            details={"dataset_id": str(payload.dataset_id), "metrics": document["metrics"]},
        )
    return ModelRead(**created)


@router.get("/ml/models", response_model=ModelPage)
def list_models(user: MlReader, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> ModelPage:
    with get_engine().connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT id, dataset_id, name, version_no, status, algorithm,
                       feature_schema_version, metrics, checksum, created_at, published_at
                FROM ml_model_version WHERE organization_id = :organization_id
                ORDER BY created_at DESC, id DESC LIMIT :limit
                """
            ),
            {"organization_id": user.organization_id, "limit": limit},
        ).mappings().all()
        total = connection.execute(
            text(
                "SELECT count(*) FROM ml_model_version "
                "WHERE organization_id = :organization_id"
            ),
            {"organization_id": user.organization_id},
        ).scalar_one()
    return ModelPage(items=[ModelRead(**row) for row in rows], total=total)


@router.post("/ml/models/{model_id}/publish", response_model=ModelRead)
def publish_model(model_id: UUID, request: Request, user: ModelPublisher) -> ModelRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        existing = connection.execute(
            text(
                """
                SELECT status FROM ml_model_version
                WHERE id = :id AND organization_id = :organization_id FOR UPDATE
                """
            ),
            {"id": model_id, "organization_id": user.organization_id},
        ).scalar_one_or_none()
        if existing is None:
            raise ProblemException(
                status=404, code="ml.model_not_found", title="ML model not found",
                detail="The requested model version was not found",
            )
        if existing != "draft":
            raise ProblemException(
                status=409, code="ml.model_not_draft", title="Draft model required",
                detail="Only a draft ML model version can be published",
            )
        row = connection.execute(
            text(
                """
                UPDATE ml_model_version
                SET status = 'published', published_at = clock_timestamp()
                WHERE id = :id
                RETURNING id, dataset_id, name, version_no, status, algorithm,
                          feature_schema_version, metrics, checksum, created_at, published_at
                """
            ),
            {"id": model_id},
        ).mappings().one()
        append_audit(
            connection, user=user, action="ml.models.publish",
            object_type="ml_model_version", object_id=model_id, result="success",
            correlation_id=request.state.correlation_id, after_hash=row["checksum"],
        )
    return ModelRead(**row)


@router.post("/ml/models/{model_id}/predictions", response_model=PredictionRead, status_code=201)
def create_prediction(
    model_id: UUID, payload: PredictionCreate, request: Request, user: InferenceUser
) -> PredictionRead:
    validate_csrf(request, user)
    prediction_id = uuid4()
    with get_engine().begin() as connection:
        model = connection.execute(
            text(
                """
                SELECT id, model_document, checksum FROM ml_model_version
                WHERE id = :id AND organization_id = :organization_id
                  AND status = 'published'
                """
            ),
            {"id": model_id, "organization_id": user.organization_id},
        ).mappings().one_or_none()
        if model is None:
            raise ProblemException(
                status=404, code="ml.published_model_not_found",
                title="Published ML model not found",
                detail="A published local model version is required for inference",
            )
        run = connection.execute(
            text(
                _feature_query(False)
                + " WHERE sr.id = :run_id AND sr.organization_id = :organization_id"
            ),
            {"run_id": payload.run_id, "organization_id": user.organization_id},
        ).mappings().one_or_none()
        if run is None:
            raise ProblemException(
                status=404, code="ml.run_not_found", title="Simulation run not found",
                detail="The requested run was not found",
            )
        features = feature_vector(dict(run))
        score = round(predict(dict(model["model_document"])["model"], features), 6)
        feature_checksum = canonical_hash(features)
        prediction_document = {
            "model_id": str(model_id), "model_checksum": model["checksum"],
            "run_id": str(payload.run_id), "features": features,
            "predicted_impact_score": score, "risk_band": risk_band(score),
            "validation_status": "synthetic_only",
        }
        prediction_checksum = canonical_hash(prediction_document)
        row = connection.execute(
            text(
                """
                INSERT INTO ml_prediction (
                    id, organization_id, model_id, run_id, features,
                    predicted_impact_score, risk_band, feature_checksum,
                    prediction_checksum, validation_status, created_by
                ) VALUES (
                    :id, :organization_id, :model_id, :run_id, CAST(:features AS jsonb),
                    :predicted_impact_score, :risk_band, :feature_checksum,
                    :prediction_checksum, 'synthetic_only', :created_by
                )
                ON CONFLICT (model_id, run_id) DO UPDATE
                SET prediction_checksum = ml_prediction.prediction_checksum
                RETURNING id, model_id, run_id, predicted_impact_score, risk_band,
                          validation_status, feature_checksum, prediction_checksum, created_at
                """
            ),
            {
                "id": prediction_id, "organization_id": user.organization_id,
                "model_id": model_id, "run_id": payload.run_id,
                "features": json.dumps(features, sort_keys=True),
                "predicted_impact_score": score, "risk_band": risk_band(score),
                "feature_checksum": feature_checksum,
                "prediction_checksum": prediction_checksum, "created_by": user.id,
            },
        ).mappings().one()
        append_audit(
            connection, user=user, action="ml.predictions.create",
            object_type="ml_prediction", object_id=row["id"], result="success",
            correlation_id=request.state.correlation_id,
            after_hash=row["prediction_checksum"],
            details={"model_id": str(model_id), "run_id": str(payload.run_id)},
        )
    return PredictionRead(**row)
