from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from aegis_nexus.auth import (
    AuthenticatedUser,
    authenticate,
    current_user_from_request,
    revoke_session,
    validate_csrf,
)
from aegis_nexus.permissions import Role
from aegis_nexus.settings import get_settings

router = APIRouter(prefix="/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class UserSummary(BaseModel):
    id: str
    username: str
    roles: list[Role]


CurrentUser = Annotated[AuthenticatedUser, Depends(current_user_from_request)]


@router.post("/login", status_code=204)
def login(payload: LoginRequest, request: Request, response: Response) -> None:
    settings = get_settings()
    result = authenticate(
        username=payload.username,
        password=payload.password,
        correlation_id=request.state.correlation_id,
        client_ip=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
    )
    max_age = settings.session_ttl_minutes * 60
    response.set_cookie(
        key=settings.session_cookie_name,
        value=result.session_token,
        max_age=max_age,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=result.csrf_token,
        max_age=max_age,
        secure=settings.cookie_secure,
        httponly=False,
        samesite="strict",
        path="/",
    )


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, user: CurrentUser) -> None:
    settings = get_settings()
    validate_csrf(request, user)
    revoke_session(user=user, correlation_id=request.state.correlation_id)
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")


@router.get("/me", response_model=UserSummary)
def me(user: CurrentUser) -> UserSummary:
    return UserSummary(
        id=str(user.id),
        username=user.username,
        roles=sorted(user.roles, key=lambda role: role.value),
    )
