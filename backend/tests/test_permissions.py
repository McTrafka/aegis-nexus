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
