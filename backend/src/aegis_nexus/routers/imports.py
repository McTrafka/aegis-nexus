import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Request, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, current_user_from_request, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus import infrastructure_dataset
from aegis_nexus.import_commit import commit_envelope
from aegis_nexus.import_validation import (
    ALLOWED_CSV_FILES,
    load_import_package,
    package_sha256,
    validate_envelope,
)
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.settings import get_settings


router = APIRouter(prefix="/imports", tags=["Imports"])
SAFE_JSON_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}\.json$")

ImportUploader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.IMPORT_UPLOAD)),
]
ImportValidator = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.IMPORT_VALIDATE)),
]
ImportReader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.IMPORT_REPORT_READ)),
]
ImportCommitter = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.IMPORT_COMMIT)),
]
CurrentUser = Annotated[AuthenticatedUser, Depends(current_user_from_request)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImportUploaded(StrictModel):
    import_id: UUID
    format: str
    status: str
    size_bytes: int
    content_sha256: str
    validate_url: str
    preview_url: str


class ImportValidationAccepted(StrictModel):
    import_id: UUID
    status: str
    validation_status: str
    preview_url: str
    issue_count: int


class ImportPreview(StrictModel):
    import_id: UUID
    status: str
    format: str
    original_filename: str
    size_bytes: int
    content_sha256: str
    validation_report: dict[str, Any] | None
    committed_model_id: UUID | None


class ImportCommitted(StrictModel):
    import_id: UUID
    model_id: UUID
    model_status: str
    model_url: str


def _safe_filename(filename: str | None) -> str:
    if not filename or len(filename) > 255:
        raise ProblemException(
            status=422,
            code="import.filename_invalid",
            title="Invalid upload filename",
            detail="Every uploaded file must have a valid filename",
        )
    if Path(filename).name != filename or "/" in filename or "\\" in filename or "\x00" in filename:
        raise ProblemException(
            status=422,
            code="import.filename_invalid",
            title="Invalid upload filename",
            detail="Upload filenames cannot contain paths or control characters",
        )
    return filename


def _detect_format(names: list[str]) -> str:
    if len(names) == 1 and SAFE_JSON_NAME.fullmatch(names[0]):
        return "json"
    if set(names).issubset(ALLOWED_CSV_FILES) and "manifest.json" in names:
        return "csv"
    raise ProblemException(
        status=422,
        code="import.batch_invalid",
        title="Invalid import batch",
        detail="Upload one infrastructure JSON file or one CSV batch with manifest.json",
    )


def _job(connection, import_id: UUID, user: AuthenticatedUser, *, lock: bool = False):
    suffix = " FOR UPDATE" if lock else ""
    row = connection.execute(
        text(
            """
            SELECT id, organization_id, requested_by, target_model_id,
                   format, original_filename, stored_object_ref,
                   content_sha256, size_bytes, status::text AS status,
                   validation_report, committed_model_id,
                   created_at, updated_at, committed_at
            FROM import_job
            WHERE id = :id AND organization_id = :organization_id
            """ + suffix
        ),
        {"id": import_id, "organization_id": user.organization_id},
    ).mappings().one_or_none()
    if row is None:
        raise ProblemException(
            status=404,
            code="import.not_found",
            title="Import not found",
            detail="The requested import job was not found",
        )
    return row


def _stored_path(stored_object_ref: str) -> Path:
    settings = get_settings()
    if Path(stored_object_ref).name != stored_object_ref:
        raise ProblemException(
            status=500,
            code="import.storage_invalid",
            title="Import storage error",
            detail="Stored import reference is invalid",
        )
    path = (settings.import_root / stored_object_ref).resolve()
    root = settings.import_root.resolve()
    if path.parent != root or not path.is_dir() or path.is_symlink():
        raise ProblemException(
            status=500,
            code="import.storage_unavailable",
            title="Import storage unavailable",
            detail="Stored import files are unavailable",
        )
    return path


def _invalid_report(message: str) -> dict[str, object]:
    return {
        "status": "invalid",
        "schema_version": None,
        "summary": {
            "business_services": 0,
            "components": 0,
            "dependencies": 0,
            "service_components": 0,
            "redundancy_groups": 0,
            "provenance": 0,
            "errors": 1,
            "warnings": 0,
        },
        "issues": [
            {
                "code": "schema.invalid",
                "severity": "error",
                "message": message[:2000],
            }
        ],
    }


def _write_validation_result(
    connection,
    *,
    import_id: UUID,
    report: dict[str, object],
) -> None:
    connection.execute(
        text("DELETE FROM import_issue WHERE import_id = :import_id"),
        {"import_id": import_id},
    )
    for issue in report["issues"]:
        connection.execute(
            text(
                """
                INSERT INTO import_issue (
                    id, import_id, code, severity, message,
                    entity_type, entity_key, field_name,
                    node_ids, dependency_ids, cycle_path
                ) VALUES (
                    :id, :import_id, :code, :severity, :message,
                    :entity_type, :entity_key, :field_name,
                    CAST(:node_ids AS jsonb), CAST(:dependency_ids AS jsonb),
                    CAST(:cycle_path AS jsonb)
                )
                """
            ),
            {
                "id": uuid4(),
                "import_id": import_id,
                "code": issue["code"],
                "severity": issue["severity"],
                "message": issue["message"],
                "entity_type": issue.get("entity_type"),
                "entity_key": issue.get("entity_key"),
                "field_name": issue.get("field_name"),
                "node_ids": json.dumps(issue.get("node_ids")),
                "dependency_ids": json.dumps(issue.get("dependency_ids")),
                "cycle_path": json.dumps(issue.get("cycle_path")),
            },
        )
    status = "valid" if report["status"] == "valid" else "invalid"
    connection.execute(
        text(
            """
            UPDATE import_job
            SET status = CAST(:status AS import_status),
                validation_report = CAST(:report AS jsonb)
            WHERE id = :id
            """
        ),
        {"status": status, "report": json.dumps(report, default=str), "id": import_id},
    )


@router.post("", response_model=ImportUploaded, status_code=201)
async def upload_import(
    request: Request,
    user: ImportUploader,
    files: Annotated[list[UploadFile], File(description="JSON file or CSV batch")],
) -> ImportUploaded:
    validate_csrf(request, user)
    settings = get_settings()
    if not 1 <= len(files) <= 7:
        raise ProblemException(
            status=422,
            code="import.file_count_invalid",
            title="Invalid file count",
            detail="An import batch must contain between 1 and 7 files",
        )

    names = [_safe_filename(item.filename) for item in files]
    if len(set(names)) != len(names):
        raise ProblemException(
            status=422,
            code="import.duplicate_filename",
            title="Duplicate upload filename",
            detail="Every filename in an import batch must be unique",
        )
    import_format = _detect_format(names)

    try:
        settings.import_root.mkdir(mode=0o770, parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=".upload-", dir=settings.import_root))
    except OSError as exc:
        raise ProblemException(
            status=503,
            code="import.storage_unavailable",
            title="Import storage unavailable",
            detail="The local import storage is not writable",
        ) from exc

    import_id = uuid4()
    final_path = settings.import_root / str(import_id)
    total_size = 0
    try:
        for upload, name in zip(files, names, strict=True):
            target = temporary / name
            file_size = 0
            first_chunk = True
            with target.open("xb") as output:
                while chunk := await upload.read(1024 * 1024):
                    if first_chunk and chunk.startswith(b"PK\x03\x04"):
                        raise ProblemException(
                            status=422,
                            code="import.archive_forbidden",
                            title="Archive uploads are forbidden",
                            detail="Upload JSON or CSV files directly, not ZIP archives",
                        )
                    first_chunk = False
                    total_size += len(chunk)
                    file_size += len(chunk)
                    if total_size > settings.import_max_bytes:
                        raise ProblemException(
                            status=413,
                            code="import.too_large",
                            title="Import file is too large",
                            detail="The maximum import batch size is 25 MiB",
                        )
                    output.write(chunk)
            if file_size == 0:
                raise ProblemException(
                    status=422,
                    code="import.empty_file",
                    title="Empty import file",
                    detail=f"{name} is empty",
                )
            await upload.close()

        content_hash = package_sha256(temporary)
        os.replace(temporary, final_path)
        original_filename = names[0] if import_format == "json" else f"csv-batch:{len(names)}"

        with get_engine().begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO import_job (
                        id, organization_id, requested_by, format,
                        original_filename, stored_object_ref,
                        content_sha256, size_bytes, status
                    ) VALUES (
                        :id, :organization_id, :requested_by, :format,
                        :original_filename, :stored_object_ref,
                        :content_sha256, :size_bytes, 'uploaded'
                    )
                    """
                ),
                {
                    "id": import_id,
                    "organization_id": user.organization_id,
                    "requested_by": user.id,
                    "format": import_format,
                    "original_filename": original_filename,
                    "stored_object_ref": str(import_id),
                    "content_sha256": content_hash,
                    "size_bytes": total_size,
                },
            )
            append_audit(
                connection,
                user=user,
                action="imports.upload",
                object_type="import_job",
                object_id=import_id,
                result="success",
                correlation_id=request.state.correlation_id,
                details={
                    "format": import_format,
                    "file_count": len(files),
                    "size_bytes": total_size,
                    "content_sha256": content_hash,
                },
            )
    except Exception:
        if temporary.exists():
            shutil.rmtree(temporary)
        if final_path.exists():
            shutil.rmtree(final_path)
        raise

    return ImportUploaded(
        import_id=import_id,
        format=import_format,
        status="uploaded",
        size_bytes=total_size,
        content_sha256=content_hash,
        validate_url=f"/api/v1/imports/{import_id}/validate",
        preview_url=f"/api/v1/imports/{import_id}/preview",
    )


@router.post("/{import_id}/validate", response_model=ImportValidationAccepted, status_code=202)
def validate_import(
    import_id: UUID,
    request: Request,
    user: ImportValidator,
) -> ImportValidationAccepted:
    validate_csrf(request, user)
    settings = get_settings()
    with get_engine().begin() as connection:
        row = _job(connection, import_id, user, lock=True)
        if row["status"] in {"committing", "committed"}:
            raise ProblemException(
                status=409,
                code="import.immutable",
                title="Import is immutable",
                detail="A committed import cannot be validated again",
            )
        connection.execute(
            text("UPDATE import_job SET status = 'validating' WHERE id = :id"),
            {"id": import_id},
        )

    stored = _stored_path(row["stored_object_ref"])
    try:
        current_hash = package_sha256(stored)
        if current_hash != row["content_sha256"]:
            report = _invalid_report("Stored import content checksum does not match the upload record")
            report["issues"][0]["code"] = "storage.hash_mismatch"
        else:
            envelope = load_import_package(stored, row["format"])
            report = validate_envelope(envelope, max_issues=settings.import_max_issues)
    except ValueError as exc:
        report = _invalid_report(str(exc))

    with get_engine().begin() as connection:
        _write_validation_result(connection, import_id=import_id, report=report)
        append_audit(
            connection,
            user=user,
            action="imports.validate",
            object_type="import_job",
            object_id=import_id,
            result="success" if report["status"] == "valid" else "failed",
            correlation_id=request.state.correlation_id,
            details={
                "validation_status": report["status"],
                "issue_count": len(report["issues"]),
            },
        )

    return ImportValidationAccepted(
        import_id=import_id,
        status="valid" if report["status"] == "valid" else "invalid",
        validation_status=str(report["status"]),
        preview_url=f"/api/v1/imports/{import_id}/preview",
        issue_count=len(report["issues"]),
    )


@router.get("/{import_id}/preview", response_model=ImportPreview)
def preview_import(import_id: UUID, user: ImportReader) -> ImportPreview:
    with get_engine().connect() as connection:
        row = _job(connection, import_id, user)
    return ImportPreview(
        import_id=row["id"],
        status=row["status"],
        format=row["format"],
        original_filename=row["original_filename"],
        size_bytes=row["size_bytes"],
        content_sha256=row["content_sha256"],
        validation_report=row["validation_report"],
        committed_model_id=row["committed_model_id"],
    )


def _recheck_dataset_source(import_id: UUID, job, user: AuthenticatedUser, correlation_id: str) -> None:
    """Issue #83: an import from a dataset version is committed only by the granted account and only
    while the dataset version still passes every check (audited when refused)."""
    engine = get_engine()
    version_id = job["source_dataset_version_id"]
    with engine.connect() as connection:
        granted = infrastructure_dataset.holds_grant(connection, user)
        reasons = infrastructure_dataset.blockers(connection, version_id, user, job["source_sha256"]) if granted else []
    if granted and not reasons:
        return
    with engine.begin() as connection:
        append_audit(connection, user=user, action="imports.commit", object_type="import_job", object_id=import_id,
                     result="denied", correlation_id=correlation_id,
                     details={"dataset_version_id": str(version_id), "reason": "not_granted" if not granted else "not_ready"})
    if not granted:
        raise infrastructure_dataset.not_granted()
    raise infrastructure_dataset.not_ready(reasons)


@router.post("/{import_id}/commit", response_model=ImportCommitted, status_code=201)
def commit_import(
    import_id: UUID,
    request: Request,
    user: ImportCommitter,
) -> ImportCommitted:
    validate_csrf(request, user)
    settings = get_settings()
    with get_engine().connect() as connection:
        initial = _job(connection, import_id, user)
    if initial["status"] != "valid":
        raise ProblemException(
            status=409,
            code="import.not_valid",
            title="Import is not valid",
            detail="Preview and successful validation are required before commit",
        )

    stored = _stored_path(initial["stored_object_ref"])
    if package_sha256(stored) != initial["content_sha256"]:
        raise ProblemException(
            status=409,
            code="import.content_changed",
            title="Import content changed",
            detail="Stored content no longer matches the validated upload",
        )
    try:
        envelope = load_import_package(stored, initial["format"])
    except ValueError as exc:
        raise ProblemException(
            status=409,
            code="import.validation_changed",
            title="Import validation changed",
            detail=str(exc)[:2000],
        ) from exc
    report = validate_envelope(envelope, max_issues=settings.import_max_issues)
    if report["status"] != "valid":
        raise ProblemException(
            status=409,
            code="import.validation_changed",
            title="Import validation changed",
            detail="The import no longer passes semantic validation",
        )

    with get_engine().connect() as connection:
        source = connection.execute(
            text("SELECT source_dataset_version_id, source_sha256 FROM import_job WHERE id = :id"), {"id": import_id}
        ).mappings().one()
    if source["source_dataset_version_id"] is not None:
        _recheck_dataset_source(import_id, source, user, request.state.correlation_id)

    with get_engine().begin() as connection:
        current = _job(connection, import_id, user, lock=True)
        if current["status"] != "valid" or current["content_sha256"] != initial["content_sha256"]:
            raise ProblemException(
                status=409,
                code="import.state_changed",
                title="Import state changed",
                detail="The import job changed while commit was being prepared",
            )
        try:
            with connection.begin_nested():
                # issue #83: the database guard re-checks the right of committed_by and the dataset state
                connection.execute(
                    text("UPDATE import_job SET status = 'committing', committed_by = :user WHERE id = :id"),
                    {"id": import_id, "user": user.id},
                )
        except DBAPIError as exc:
            raise infrastructure_dataset.db_problem(exc) from exc
        model_id = commit_envelope(connection, envelope=envelope, user=user)
        try:
            # 0016: for an import from a dataset version the database checks the right and the data state
            # again on the entry into committed
            connection.execute(
                text(
                    """
                    UPDATE import_job
                    SET status = 'committed', committed_model_id = :model_id,
                        committed_at = clock_timestamp()
                    WHERE id = :id
                    """
                ),
                {"model_id": model_id, "id": import_id},
            )
        except DBAPIError as exc:
            raise infrastructure_dataset.db_problem(exc) from exc
        append_audit(
            connection,
            user=user,
            action="imports.commit",
            object_type="import_job",
            object_id=import_id,
            result="success",
            correlation_id=request.state.correlation_id,
            details={
                "committed_model_id": str(model_id),
                "content_sha256": initial["content_sha256"],
                "summary": report["summary"],
            },
        )

    return ImportCommitted(
        import_id=import_id,
        model_id=model_id,
        model_status="draft",
        model_url=f"/api/v1/models/{model_id}",
    )
