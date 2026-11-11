from aegis_nexus.permissions import Permission, Role, has_permission


def test_modeler_infrastructure_permissions() -> None:
    roles = {Role.MODELER}
    assert has_permission(roles, Permission.DRAFT_MODEL_CREATE)
    assert has_permission(roles, Permission.DRAFT_MODEL_UPDATE)
    assert has_permission(roles, Permission.INFRASTRUCTURE_DRAFT_MANAGE)
    assert has_permission(roles, Permission.IMPORT_UPLOAD)
    assert has_permission(roles, Permission.IMPORT_VALIDATE)
    assert has_permission(roles, Permission.PUBLISHED_MODEL_READ)


def test_modeler_forbidden_permissions() -> None:
    roles = {Role.MODELER}
    assert not has_permission(roles, Permission.USERS_MANAGE)
    assert not has_permission(roles, Permission.MODEL_PUBLISH)
    assert not has_permission(roles, Permission.SCENARIO_DRAFT_MANAGE)
    assert not has_permission(roles, Permission.RUN_CREATE)
    assert not has_permission(roles, Permission.RUN_CANCEL)
    assert not has_permission(roles, Permission.COMPARISON_CREATE)
    assert not has_permission(roles, Permission.RESULT_EXPORT)
    assert not has_permission(roles, Permission.RESULT_PUBLICATION_MANAGE)


def test_admin_has_every_permission() -> None:
    for permission in Permission:
        assert has_permission({Role.ADMIN}, permission)


def test_analyst_can_train_and_infer_but_not_publish_ml() -> None:
    roles = {Role.ANALYST}
    assert has_permission(roles, Permission.ML_DATASET_MANAGE)
    assert has_permission(roles, Permission.ML_MODEL_TRAIN)
    assert has_permission(roles, Permission.ML_INFERENCE)
    assert has_permission(roles, Permission.ML_READ)
    assert not has_permission(roles, Permission.ML_MODEL_PUBLISH)


def test_risk_permissions_follow_operating_roles() -> None:
    analyst = {Role.ANALYST}
    assert has_permission(analyst, Permission.RISK_READ)
    assert has_permission(analyst, Permission.RISK_MANAGE)
    assert has_permission(analyst, Permission.RISK_ASSESS)
    assert has_permission(analyst, Permission.RISK_RESPONSE_MANAGE)

    assert has_permission({Role.MODELER}, Permission.RISK_READ)
    assert not has_permission({Role.MODELER}, Permission.RISK_MANAGE)
    assert has_permission({Role.VIEWER}, Permission.RISK_READ)
    assert not has_permission({Role.VIEWER}, Permission.RISK_ASSESS)


def test_external_dataset_governance_separates_operating_roles() -> None:
    analyst = {Role.ANALYST}
    assert has_permission(analyst, Permission.ML_EXTERNAL_DATASET_UPLOAD)
    assert has_permission(analyst, Permission.ML_EXTERNAL_DATASET_VALIDATE)
    assert has_permission(analyst, Permission.ML_EXTERNAL_DATASET_READ)
    assert not has_permission(analyst, Permission.ML_EXTERNAL_DATASET_APPROVE)

    viewer = {Role.VIEWER}
    assert has_permission(viewer, Permission.ML_EXTERNAL_DATASET_READ)
    assert not has_permission(viewer, Permission.ML_EXTERNAL_DATASET_UPLOAD)
    assert not has_permission(viewer, Permission.ML_EXTERNAL_DATASET_VALIDATE)
    assert not has_permission(viewer, Permission.ML_EXTERNAL_DATASET_APPROVE)

    admin = {Role.ADMIN}
    assert has_permission(admin, Permission.ML_EXTERNAL_DATASET_APPROVE)


def test_v14_6a_external_training_permissions() -> None:
    new = {
        Permission.ML_EXTERNAL_TRAINING_READ,
        Permission.ML_EXTERNAL_MAPPING_EDIT,
        Permission.ML_EXTERNAL_MAPPING_APPROVE,
        Permission.ML_EXTERNAL_MAPPING_REVOKE,
    }
    granted = {role: {p for p in new if has_permission({role}, p)} for role in Role}
    assert granted[Role.ADMIN] == new
    assert granted[Role.ANALYST] == {Permission.ML_EXTERNAL_TRAINING_READ, Permission.ML_EXTERNAL_MAPPING_EDIT}
    assert granted[Role.VIEWER] == {Permission.ML_EXTERNAL_TRAINING_READ}
    assert granted[Role.MODELER] == set()
    assert Permission.ML_EXTERNAL_MAPPING_REVOKE.value == "ml_external_mapping:revoke"
