import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from aegis_nexus.graph_validation import GraphEdge, validate_dag


CanonicalKey = Annotated[
    str,
    Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$",
    ),
]
Criticality = Literal["low", "medium", "high", "critical"]
DependencyType = Literal["hard", "soft", "capacity", "data", "control"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImportModel(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def reject_explicit_null_description(self) -> "ImportModel":
        if "description" in self.model_fields_set and self.description is None:
            raise ValueError("description cannot be null when supplied")
        return self


class ImportBusinessService(StrictModel):
    external_key: CanonicalKey
    name: str = Field(min_length=1, max_length=200)
    criticality: Criticality
    rto_target_minutes: int | None = Field(default=None, ge=0, le=525600)
    rpo_target_minutes: int | None = Field(default=None, ge=0, le=525600)


class ImportComponent(StrictModel):
    external_key: CanonicalKey
    name: str = Field(min_length=1, max_length=200)
    component_type: str = Field(min_length=1, max_length=64)
    criticality: Criticality
    capacity: Decimal | None = Field(default=None, ge=0)


class ImportDependency(StrictModel):
    provider_id: CanonicalKey
    dependent_id: CanonicalKey
    dependency_type: DependencyType
    weight: Decimal = Field(ge=0, le=1)
    propagation_probability: Decimal | None = Field(default=None, ge=0, le=1)
    delay_steps: int = Field(ge=0, le=100)

    @property
    def external_key(self) -> str:
        return f"{self.provider_id}->{self.dependent_id}:{self.dependency_type}"


class ImportServiceComponent(StrictModel):
    service_id: CanonicalKey
    component_id: CanonicalKey
    mandatory: bool
    weight: Decimal = Field(ge=0, le=1)
    redundancy_group_id: CanonicalKey | None = None


class ImportRedundancyGroup(StrictModel):
    external_key: CanonicalKey
    mode: Literal["active_passive", "active_active", "k_of_n"]
    members: list[CanonicalKey] = Field(min_length=1)
    min_required: int | None = Field(default=None, ge=1)
    failover_delay_steps: int = Field(ge=0, le=100)
    common_cause_group_id: str | None = None

    @model_validator(mode="after")
    def validate_group(self) -> "ImportRedundancyGroup":
        if len(set(self.members)) != len(self.members):
            raise ValueError("members must be unique")
        if self.mode == "k_of_n":
            if self.min_required is None:
                raise ValueError("min_required is required for k_of_n")
            if self.min_required > len(self.members):
                raise ValueError("min_required cannot exceed member count")
        return self


class ImportProvenance(StrictModel):
    entity_type: Literal["business_service", "component", "dependency", "parameter"]
    entity_key: str = Field(min_length=1, max_length=500)
    field_name: str | None = Field(default=None, max_length=128)
    source_type: Literal["manual", "csv", "json", "synthetic", "document", "derived"]
    source_ref: str | None = Field(default=None, max_length=500)
    observed_at: datetime
    confidence: Decimal = Field(ge=0, le=1)
    verified_by_role: Literal["Admin", "Modeler", "Analyst"] | None = None
    verification_status: Literal["unverified", "reviewed", "approved", "rejected"]
    note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_timezone(self) -> "ImportProvenance":
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("observed_at must include an RFC 3339 timezone")
        if self.field_name == "":
            self.field_name = None
        return self


class ImportEnvelope(StrictModel):
    schema_version: Literal["1.0"]
    model: ImportModel
    business_services: list[ImportBusinessService] = Field(max_length=10000)
    components: list[ImportComponent] = Field(max_length=2000)
    dependencies: list[ImportDependency] = Field(max_length=10000)
    service_components: list[ImportServiceComponent] = Field(default_factory=list)
    redundancy_groups: list[ImportRedundancyGroup] = Field(default_factory=list)
    provenance: list[ImportProvenance] = Field(default_factory=list)


class CsvManifest(StrictModel):
    schema_version: Literal["1.0"]
    model: ImportModel


CSV_HEADERS: dict[str, list[str]] = {
    "business_services.csv": [
        "external_key",
        "name",
        "criticality",
        "rto_target_minutes",
        "rpo_target_minutes",
    ],
    "components.csv": [
        "external_key",
        "name",
        "component_type",
        "criticality",
        "capacity",
    ],
    "dependencies.csv": [
        "provider_id",
        "dependent_id",
        "dependency_type",
        "weight",
        "propagation_probability",
        "delay_steps",
    ],
    "service_components.csv": [
        "service_id",
        "component_id",
        "mandatory",
        "weight",
        "redundancy_group_id",
    ],
    "redundancy_groups.csv": [
        "external_key",
        "mode",
        "member_component_ids",
        "min_required",
        "failover_delay_steps",
        "common_cause_group_id",
    ],
    "provenance.csv": [
        "entity_type",
        "entity_key",
        "field_name",
        "source_type",
        "source_ref",
        "observed_at",
        "confidence",
        "verified_by_role",
        "verification_status",
        "note",
    ],
}
REQUIRED_CSV_FILES = {
    "manifest.json",
    "business_services.csv",
    "components.csv",
    "dependencies.csv",
}
ALLOWED_CSV_FILES = REQUIRED_CSV_FILES | set(CSV_HEADERS)


def _validation_error(exc: ValidationError) -> ValueError:
    messages = []
    for error in exc.errors(include_input=False, include_url=False):
        location = ".".join(str(value) for value in error["loc"])
        messages.append(f"{location}: {error['msg']}")
    return ValueError("; ".join(messages[:50]))


def load_json_package(path: Path) -> ImportEnvelope:
    files = [item for item in path.iterdir() if item.is_file()]
    if len(files) != 1 or files[0].suffix.lower() != ".json":
        raise ValueError("JSON import requires exactly one .json file")
    try:
        payload = json.loads(files[0].read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid UTF-8 JSON: {exc}") from exc
    try:
        return ImportEnvelope.model_validate(payload)
    except ValidationError as exc:
        raise _validation_error(exc) from exc


def _csv_rows(path: Path, expected_headers: list[str]) -> list[dict[str, str]]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, delimiter=",")
            actual = reader.fieldnames or []
            if set(actual) != set(expected_headers) or len(actual) != len(expected_headers):
                missing = sorted(set(expected_headers) - set(actual))
                extra = sorted(set(actual) - set(expected_headers))
                raise ValueError(
                    f"{path.name}: invalid case-sensitive headers; missing={missing}, extra={extra}"
                )
            rows = []
            for index, row in enumerate(reader, start=2):
                if None in row:
                    raise ValueError(f"{path.name}:{index}: too many columns")
                rows.append({key: (value or "").strip() for key, value in row.items()})
            return rows
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name}: file must be UTF-8") from exc


def _nullable(value: str) -> str | None:
    return value if value != "" else None


def _integer(value: str, *, nullable: bool = False) -> int | None:
    if value == "" and nullable:
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"expected integer, got {value!r}") from exc


def _decimal(value: str, *, nullable: bool = False) -> Decimal | None:
    if value == "" and nullable:
        return None
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"expected decimal with dot separator, got {value!r}") from exc


def _boolean(value: str) -> bool:
    if value == "true":
        return True
    if value == "false":
        return False
    raise ValueError(f"expected true or false, got {value!r}")


def _convert_rows(filename: str, rows: list[dict[str, str]]) -> list[dict[str, object]]:
    converted: list[dict[str, object]] = []
    for index, row in enumerate(rows, start=2):
        try:
            if filename == "business_services.csv":
                item = {
                    **row,
                    "rto_target_minutes": _integer(row["rto_target_minutes"], nullable=True),
                    "rpo_target_minutes": _integer(row["rpo_target_minutes"], nullable=True),
                }
            elif filename == "components.csv":
                item = {**row, "capacity": _decimal(row["capacity"], nullable=True)}
            elif filename == "dependencies.csv":
                item = {
                    **row,
                    "weight": _decimal(row["weight"]),
                    "propagation_probability": _decimal(
                        row["propagation_probability"], nullable=True
                    ),
                    "delay_steps": _integer(row["delay_steps"]),
                }
            elif filename == "service_components.csv":
                item = {
                    **row,
                    "mandatory": _boolean(row["mandatory"]),
                    "weight": _decimal(row["weight"]),
                    "redundancy_group_id": _nullable(row["redundancy_group_id"]),
                }
            elif filename == "redundancy_groups.csv":
                members = [value.strip() for value in row["member_component_ids"].split(";") if value.strip()]
                item = {
                    "external_key": row["external_key"],
                    "mode": row["mode"],
                    "members": members,
                    "min_required": _integer(row["min_required"], nullable=True),
                    "failover_delay_steps": _integer(row["failover_delay_steps"]),
                    "common_cause_group_id": _nullable(row["common_cause_group_id"]),
                }
            elif filename == "provenance.csv":
                item = {
                    **row,
                    "field_name": _nullable(row["field_name"]),
                    "source_ref": _nullable(row["source_ref"]),
                    "confidence": _decimal(row["confidence"]),
                    "verified_by_role": _nullable(row["verified_by_role"]),
                    "note": _nullable(row["note"]),
                }
            else:
                raise ValueError("unsupported CSV file")
        except ValueError as exc:
            raise ValueError(f"{filename}:{index}: {exc}") from exc
        converted.append(item)
    return converted


def load_csv_package(path: Path) -> ImportEnvelope:
    names = {item.name for item in path.iterdir() if item.is_file()}
    missing = sorted(REQUIRED_CSV_FILES - names)
    extra = sorted(names - ALLOWED_CSV_FILES)
    if missing or extra:
        raise ValueError(f"invalid CSV batch; missing={missing}, extra={extra}")

    try:
        manifest = CsvManifest.model_validate(
            json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
        if isinstance(exc, ValidationError):
            raise _validation_error(exc) from exc
        raise ValueError(f"manifest.json is invalid: {exc}") from exc

    raw: dict[str, list[dict[str, object]]] = {}
    for filename, headers in CSV_HEADERS.items():
        raw[filename] = (
            _convert_rows(filename, _csv_rows(path / filename, headers))
            if filename in names
            else []
        )

    payload = {
        "schema_version": manifest.schema_version,
        "model": manifest.model.model_dump(mode="json", exclude_unset=True),
        "business_services": raw["business_services.csv"],
        "components": raw["components.csv"],
        "dependencies": raw["dependencies.csv"],
        "service_components": raw["service_components.csv"],
        "redundancy_groups": raw["redundancy_groups.csv"],
        "provenance": raw["provenance.csv"],
    }
    try:
        return ImportEnvelope.model_validate(payload)
    except ValidationError as exc:
        raise _validation_error(exc) from exc


def load_import_package(path: Path, import_format: str) -> ImportEnvelope:
    if not path.is_dir() or path.is_symlink():
        raise ValueError("stored import path is invalid")
    if import_format == "json":
        return load_json_package(path)
    if import_format == "csv":
        return load_csv_package(path)
    raise ValueError("unsupported import format")


def package_sha256(path: Path) -> str:
    digest = sha256()
    files = sorted((item for item in path.iterdir() if item.is_file()), key=lambda item: item.name)
    for item in files:
        if item.is_symlink():
            raise ValueError("symbolic links are forbidden")
        digest.update(item.name.encode("utf-8"))
        digest.update(b"\0")
        with item.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
    return digest.hexdigest()


def dependency_key(item: ImportDependency) -> str:
    return item.external_key


def validate_envelope(envelope: ImportEnvelope, *, max_issues: int = 1000) -> dict[str, object]:
    issues: list[dict[str, object]] = []

    def add(
        code: str,
        message: str,
        *,
        entity_type: str | None = None,
        entity_key: str | None = None,
        field_name: str | None = None,
        node_ids: list[str] | None = None,
        dependency_ids: list[str] | None = None,
        cycle_path: list[str] | None = None,
    ) -> None:
        if len(issues) >= max_issues:
            return
        issue: dict[str, object] = {
            "code": code,
            "severity": "error",
            "message": message,
        }
        optional = {
            "entity_type": entity_type,
            "entity_key": entity_key,
            "field_name": field_name,
            "node_ids": node_ids,
            "dependency_ids": dependency_ids,
            "cycle_path": cycle_path,
        }
        issue.update({key: value for key, value in optional.items() if value is not None})
        issues.append(issue)

    def unique_keys(items, entity_type: str) -> set[str]:
        seen: set[str] = set()
        for item in items:
            key = item.external_key
            if key in seen:
                add(
                    "schema.duplicate_key",
                    f"Duplicate {entity_type} external_key",
                    entity_type=entity_type,
                    entity_key=key,
                )
            seen.add(key)
        return seen

    component_keys = unique_keys(envelope.components, "component")
    service_keys = unique_keys(envelope.business_services, "business_service")
    group_keys = unique_keys(envelope.redundancy_groups, "redundancy_group")

    dependency_keys: set[str] = set()
    graph_edges: list[GraphEdge] = []
    for item in envelope.dependencies:
        key = dependency_key(item)
        if key in dependency_keys:
            add(
                "schema.duplicate_dependency",
                "Duplicate dependency edge",
                entity_type="dependency",
                entity_key=key,
            )
        dependency_keys.add(key)
        if item.provider_id not in component_keys:
            add(
                "reference.not_found",
                "provider_id does not reference a component in this batch",
                entity_type="dependency",
                entity_key=key,
                field_name="provider_id",
            )
        if item.dependent_id not in component_keys:
            add(
                "reference.not_found",
                "dependent_id does not reference a component in this batch",
                entity_type="dependency",
                entity_key=key,
                field_name="dependent_id",
            )
        graph_edges.append(
            GraphEdge(  # type: ignore[arg-type]
                id=key,
                provider_id=item.provider_id,
                dependent_id=item.dependent_id,
            )
        )

    graph_report = validate_dag(graph_edges)
    for issue in graph_report["issues"]:
        if len(issues) < max_issues:
            issues.append(issue)

    service_component_pairs: set[tuple[str, str]] = set()
    for item in envelope.service_components:
        pair = (item.service_id, item.component_id)
        if pair in service_component_pairs:
            add(
                "schema.duplicate_link",
                "Duplicate service-component link",
                entity_type="service_component",
                entity_key=f"{item.service_id}->{item.component_id}",
            )
        service_component_pairs.add(pair)
        if item.service_id not in service_keys:
            add("reference.not_found", "service_id not found", entity_type="service_component", entity_key=item.service_id)
        if item.component_id not in component_keys:
            add("reference.not_found", "component_id not found", entity_type="service_component", entity_key=item.component_id)
        if item.redundancy_group_id and item.redundancy_group_id not in group_keys:
            add("reference.not_found", "redundancy_group_id not found", entity_type="service_component", entity_key=item.redundancy_group_id)

    for group in envelope.redundancy_groups:
        for member in group.members:
            if member not in component_keys:
                add(
                    "reference.not_found",
                    "redundancy-group member component not found",
                    entity_type="redundancy_group",
                    entity_key=group.external_key,
                    field_name="members",
                )
        if group.common_cause_group_id is not None:
            add(
                "schema.unsupported_field",
                "common_cause_group_id has no canonical storage mapping in the R05 infrastructure model",
                entity_type="redundancy_group",
                entity_key=group.external_key,
                field_name="common_cause_group_id",
            )

    known_entities = {
        "business_service": service_keys,
        "component": component_keys,
        "dependency": dependency_keys,
    }
    for provenance in envelope.provenance:
        if provenance.entity_type == "parameter":
            add(
                "schema.unsupported_entity",
                "parameter provenance is not part of an infrastructure import batch",
                entity_type="parameter",
                entity_key=provenance.entity_key,
            )
        elif provenance.entity_key not in known_entities[provenance.entity_type]:
            add(
                "reference.not_found",
                "provenance entity_key cannot be resolved in this batch",
                entity_type=provenance.entity_type,
                entity_key=provenance.entity_key,
            )

    if len(issues) >= max_issues:
        issues.append(
            {
                "code": "validation.issue_limit",
                "severity": "warning",
                "message": f"Issue output was truncated at {max_issues} errors",
            }
        )

    return {
        "status": "invalid" if any(item["severity"] == "error" for item in issues) else "valid",
        "schema_version": envelope.schema_version,
        "summary": {
            "business_services": len(envelope.business_services),
            "components": len(envelope.components),
            "dependencies": len(envelope.dependencies),
            "service_components": len(envelope.service_components),
            "redundancy_groups": len(envelope.redundancy_groups),
            "provenance": len(envelope.provenance),
            "errors": sum(item["severity"] == "error" for item in issues),
            "warnings": sum(item["severity"] == "warning" for item in issues),
        },
        "issues": issues,
    }
