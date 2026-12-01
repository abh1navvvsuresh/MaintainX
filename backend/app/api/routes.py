"""Phase 1 REST endpoints. Later phases add routers per domain under app/api/."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select, text

from app.api import knowledge as knowledge_api
from app.api import maintenance as maintenance_api
from app.api import ml as ml_api
from app.api import operations as operations_api
from app.api import system as system_api
from app.api import telemetry as telemetry_api
from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.config import get_settings
from app.core.errors import AuthenticationError, RateLimitedError
from app.core.middleware import build_limiter
from app.core.security import (
    Role,
    create_access_token,
    verify_password,
)
from app.database.session import utcnow
from app.models import AuditLog, Facility, User
from app.repositories import machines as machine_repo
from app.schemas.common import (
    DashboardSummary,
    FacilityOut,
    LoginRequest,
    LoginResponse,
    MachineCreate,
    MachineDetail,
    MachineOut,
    Page,
    TelemetryActivity,
    TelemetrySeries,
    UserOut,
)
from app.services import dashboard as dashboard_service
from app.services import machines as machine_service
from app.services import ml as ml_service
from app.telemetry.profiles import PROFILES

settings = get_settings()
login_limiter = build_limiter(
    settings.redis_url, settings.login_rate_limit_attempts, settings.login_rate_limit_window_seconds, "ratelimit:login"
)

health_router = APIRouter(tags=["health"])
auth_router = APIRouter(prefix="/auth", tags=["auth"])
machines_router = APIRouter(prefix="/machines", tags=["machines"])
dashboard_router = APIRouter(prefix="/dashboard", tags=["dashboard"])
admin_router = APIRouter(tags=["administration"])


def _user_out(user: User) -> UserOut:
    out = UserOut.model_validate(user)
    out.organization_name = user.organization.name
    return out


# ---------- health ----------

@health_router.get("/health")
def health(db: DbSession) -> dict:
    db.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "environment": settings.environment,
        "database": db.get_bind().dialect.name,
    }


# ---------- auth ----------

@auth_router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, response: Response, db: DbSession) -> LoginResponse:
    client_ip = request.client.host if request.client else "unknown"
    if not login_limiter.allow(f"{client_ip}:{body.email.lower()}"):
        raise RateLimitedError("Too many sign-in attempts. Try again in a minute.")

    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        db.add(AuditLog(action="auth.login_failed", details={"email": body.email.lower()}, ip_address=client_ip))
        db.commit()  # keep the audit row even though the request fails
        raise AuthenticationError("Incorrect email or password")

    user.last_login_at = utcnow()
    db.add(
        AuditLog(
            organization_id=user.organization_id,
            user_id=user.id,
            action="auth.login",
            ip_address=client_ip,
        )
    )
    token = create_access_token(user.id, user.role, user.organization_id)
    response.set_cookie(
        settings.cookie_name,
        token,
        max_age=settings.access_token_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return LoginResponse(access_token=token, user=_user_out(user))


@auth_router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(settings.cookie_name, path="/")


@auth_router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return _user_out(user)


# ---------- machines ----------

@machines_router.get("", response_model=Page[MachineOut])
def list_machines(
    user: CurrentUser,
    db: DbSession,
    search: Annotated[str | None, Query(max_length=80)] = None,
    equipment_type: str | None = None,
    status: str | None = None,
    facility_id: int | None = None,
    criticality: str | None = None,
    risk: Literal["critical", "high", "medium", "low"] | None = None,
    sort: str = "code",
    order: Literal["asc", "desc"] = "asc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[MachineOut]:
    # Risk comes from the latest model prediction, so unscored machines never match.
    risk_ids = ml_service.machine_ids_at_risk(db, user.organization_id, risk) if risk else None
    rows, total = machine_repo.list_machines(
        db,
        user.organization_id,
        machine_ids=risk_ids,
        search=search,
        equipment_type=equipment_type,
        status=status,
        facility_id=facility_id,
        criticality=criticality,
        sort=sort,
        descending=order == "desc",
        page=page,
        page_size=page_size,
    )
    return Page(
        items=machine_service.build_machine_views(db, rows),
        total=total,
        page=page,
        page_size=page_size,
    )


@machines_router.post("", response_model=MachineOut, status_code=201)
def create_machine(
    body: MachineCreate,
    db: DbSession,
    user: Annotated[User, Depends(require_roles(Role.ADMIN, Role.OPS_MANAGER))],
) -> MachineOut:
    machine = machine_service.create_machine(db, user.organization_id, body)
    db.add(
        AuditLog(
            organization_id=user.organization_id,
            user_id=user.id,
            action="machine.create",
            entity_type="machine",
            entity_id=machine.code,
        )
    )
    return machine_service.build_machine_views(db, [machine])[0]


@machines_router.get("/{code}", response_model=MachineDetail)
def get_machine(code: str, user: CurrentUser, db: DbSession) -> MachineDetail:
    return machine_service.get_machine_detail(db, user.organization_id, code)


@machines_router.get("/{code}/telemetry", response_model=TelemetrySeries)
def get_machine_telemetry(
    code: str,
    user: CurrentUser,
    db: DbSession,
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
) -> TelemetrySeries:
    return machine_service.get_telemetry(db, user.organization_id, code, hours)


# ---------- dashboard ----------

@dashboard_router.get("/summary", response_model=DashboardSummary)
def dashboard_summary(
    user: CurrentUser,
    db: DbSession,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> DashboardSummary:
    return dashboard_service.build_summary(db, user.organization_id, days)


@dashboard_router.get("/telemetry-activity", response_model=TelemetryActivity)
def telemetry_activity(
    user: CurrentUser,
    db: DbSession,
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
) -> TelemetryActivity:
    return dashboard_service.build_telemetry_activity(db, user.organization_id, hours)


# ---------- reference data / administration ----------

@admin_router.get("/facilities", response_model=list[FacilityOut], tags=["reference"])
def list_facilities(user: CurrentUser, db: DbSession) -> list[Facility]:
    return list(
        db.scalars(
            select(Facility).where(Facility.organization_id == user.organization_id).order_by(Facility.name)
        )
    )


@admin_router.get("/equipment-types", tags=["reference"])
def list_equipment_types(_: CurrentUser) -> list[dict[str, str]]:
    return [{"key": key.value, "label": profile.label} for key, profile in PROFILES.items()]


@admin_router.get("/users", response_model=list[UserOut])
def list_users(
    db: DbSession,
    user: Annotated[User, Depends(require_roles(Role.ADMIN))],
) -> list[UserOut]:
    rows = db.scalars(
        select(User).where(User.organization_id == user.organization_id).order_by(User.full_name)
    )
    return [_user_out(u) for u in rows]


api_router = APIRouter()
for router in (health_router, auth_router, machines_router, dashboard_router, admin_router, ml_api.router, telemetry_api.router, knowledge_api.router,
               operations_api.alerts_router, operations_api.agents_router, operations_api.copilot_router,
               operations_api.settings_router, maintenance_api.work_orders_router, maintenance_api.maintenance_router,
               maintenance_api.analytics_router, maintenance_api.admin_router, system_api.router):
    api_router.include_router(router)
