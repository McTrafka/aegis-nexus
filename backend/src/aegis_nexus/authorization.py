from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request

from aegis_nexus.auth import (
    AuthenticatedUser,
    audit_permission_denied,
    current_user_from_request,
)
from aegis_nexus.permissions import Permission, has_permission
from aegis_nexus.problem import ProblemException


def require_permission(
    permission: Permission,
) -> Callable[..., AuthenticatedUser]:
    def dependency(
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(current_user_from_request)],
    ) -> AuthenticatedUser:
        if not has_permission(set(user.roles), permission):
            audit_permission_denied(
                user=user,
                correlation_id=request.state.correlation_id,
                permission=permission.value,
            )
            raise ProblemException(
                status=403,
                code="auth.forbidden",
                title="Permission denied",
                detail="The requested action is not permitted",
            )
        return user

    return dependency
