from enum import StrEnum


class Role(StrEnum):
    ADMIN = "Admin"
    MODELER = "Modeler"
    ANALYST = "Analyst"
    VIEWER = "Viewer"


class Permission(StrEnum):
    USERS_MANAGE = "users:manage"
    DRAFT_MODEL_CREATE = "draft_model:create"
    DRAFT_MODEL_READ = "draft_model:read"
    DRAFT_MODEL_UPDATE = "draft_model:update"
    DRAFT_MODEL_DELETE = "draft_model:delete"
    MODEL_PUBLISH = "model:publish"
    PUBLISHED_MODEL_READ = "published_model:read"
    INFRASTRUCTURE_DRAFT_MANAGE = "infrastructure_draft:manage"
    INFRASTRUCTURE_PUBLISHED_READ = "infrastructure_published:read"
    IMPORT_UPLOAD = "import:upload"
    IMPORT_VALIDATE = "import:validate"
    IMPORT_PREVIEW = "import:preview"
    IMPORT_COMMIT = "import:commit"
    IMPORT_REPORT_READ = "import_report:read"
    SCENARIO_DRAFT_MANAGE = "scenario_draft:manage"
    SCENARIO_PUBLISH = "scenario:publish"
    SCENARIO_PUBLISHED_READ = "scenario_published:read"
    CONTROL_DRAFT_MANAGE = "control_draft:manage"
    CONTROL_PUBLISH = "control:publish"
    CONTROL_PUBLISHED_READ = "control_published:read"
    RUN_CREATE = "run:create"
    RUN_CANCEL = "run:cancel"
    RUN_READ = "run:read"
    RESULT_READ = "result:read"
    RESULT_PUBLICATION_MANAGE = "result_publication:manage"
    COMPARISON_CREATE = "comparison:create"
    COMPARISON_READ = "comparison:read"
    RESULT_EXPORT = "result:export"
    ML_DATASET_MANAGE = "ml_dataset:manage"
    ML_MODEL_TRAIN = "ml_model:train"
    ML_MODEL_PUBLISH = "ml_model:publish"
    ML_INFERENCE = "ml:inference"
    ML_READ = "ml:read"
    ML_EXTERNAL_DATASET_UPLOAD = "ml_external_dataset:upload"
    ML_EXTERNAL_DATASET_VALIDATE = "ml_external_dataset:validate"
    ML_EXTERNAL_DATASET_APPROVE = "ml_external_dataset:approve"
    ML_EXTERNAL_DATASET_READ = "ml_external_dataset:read"
    ML_EXTERNAL_TRAINING_READ = "ml_external_training:read"
    ML_EXTERNAL_MAPPING_EDIT = "ml_external_mapping:edit"
    ML_EXTERNAL_MAPPING_APPROVE = "ml_external_mapping:approve"
    ML_EXTERNAL_MAPPING_REVOKE = "ml_external_mapping:revoke"
    # V14.6b: enqueue and cancel data-preparation jobs (Admin only; never training).
    ML_EXTERNAL_PREP_RUN = "ml_external_prep:run"
    RISK_READ = "risk:read"
    RISK_MANAGE = "risk:manage"
    RISK_ASSESS = "risk:assess"
    RISK_RESPONSE_MANAGE = "risk_response:manage"
    AUDIT_READ_EXPORT = "audit:read_export"
    BACKUP_RUN_VERIFY = "backup:run_verify"


_ADMIN_PERMISSIONS = frozenset(Permission)

_MODELER_PERMISSIONS = frozenset(
    {
        Permission.DRAFT_MODEL_CREATE,
        Permission.DRAFT_MODEL_READ,
        Permission.DRAFT_MODEL_UPDATE,
        Permission.DRAFT_MODEL_DELETE,
        Permission.PUBLISHED_MODEL_READ,
        Permission.INFRASTRUCTURE_DRAFT_MANAGE,
        Permission.INFRASTRUCTURE_PUBLISHED_READ,
        Permission.IMPORT_UPLOAD,
        Permission.IMPORT_VALIDATE,
        Permission.IMPORT_PREVIEW,
        Permission.IMPORT_COMMIT,
        Permission.IMPORT_REPORT_READ,
        Permission.RISK_READ,
    }
)

_ANALYST_PERMISSIONS = frozenset(
    {
        Permission.DRAFT_MODEL_READ,
        Permission.PUBLISHED_MODEL_READ,
        Permission.INFRASTRUCTURE_PUBLISHED_READ,
        Permission.IMPORT_REPORT_READ,
        Permission.SCENARIO_DRAFT_MANAGE,
        Permission.SCENARIO_PUBLISHED_READ,
        Permission.CONTROL_DRAFT_MANAGE,
        Permission.CONTROL_PUBLISHED_READ,
        Permission.RUN_CREATE,
        Permission.RUN_CANCEL,
        Permission.RUN_READ,
        Permission.RESULT_READ,
        Permission.COMPARISON_CREATE,
        Permission.COMPARISON_READ,
        Permission.RESULT_EXPORT,
        Permission.ML_DATASET_MANAGE,
        Permission.ML_MODEL_TRAIN,
        Permission.ML_INFERENCE,
        Permission.ML_READ,
        Permission.ML_EXTERNAL_DATASET_UPLOAD,
        Permission.ML_EXTERNAL_DATASET_VALIDATE,
        Permission.ML_EXTERNAL_DATASET_READ,
        Permission.ML_EXTERNAL_TRAINING_READ,
        Permission.ML_EXTERNAL_MAPPING_EDIT,
        Permission.RISK_READ,
        Permission.RISK_MANAGE,
        Permission.RISK_ASSESS,
        Permission.RISK_RESPONSE_MANAGE,
    }
)

_VIEWER_PERMISSIONS = frozenset(
    {
        Permission.PUBLISHED_MODEL_READ,
        Permission.INFRASTRUCTURE_PUBLISHED_READ,
        Permission.SCENARIO_PUBLISHED_READ,
        Permission.CONTROL_PUBLISHED_READ,
        Permission.RUN_READ,
        Permission.RESULT_READ,
        Permission.COMPARISON_READ,
        Permission.RESULT_EXPORT,
        Permission.ML_READ,
        Permission.ML_EXTERNAL_DATASET_READ,
        Permission.ML_EXTERNAL_TRAINING_READ,
        Permission.RISK_READ,
    }
)

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: _ADMIN_PERMISSIONS,
    Role.MODELER: _MODELER_PERMISSIONS,
    Role.ANALYST: _ANALYST_PERMISSIONS,
    Role.VIEWER: _VIEWER_PERMISSIONS,
}


def has_permission(roles: set[Role], permission: Permission) -> bool:
    return any(permission in ROLE_PERMISSIONS[role] for role in roles)
