from zoneinfo import ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import authenticate_request
from app.core.database_pool import get_db_session
from app.models.auth import AuthenticatedUser
from app.services.cache import get_revenue_summary
from app.services.reservations import RevenueSummary, UnsupportedCurrency

router = APIRouter()


class DashboardProperty(BaseModel):
    id: str
    name: str
    timezone: str


def dashboard_tenant(
    response: Response, current_user: AuthenticatedUser = Depends(authenticate_request)
) -> str:
    response.headers["Cache-Control"] = "private, no-store"
    if not current_user.tenant_id:
        raise HTTPException(403, "Tenant access denied")
    return current_user.tenant_id


@router.get("/dashboard/properties")
async def get_dashboard_properties(
    tenant_id: str = Depends(dashboard_tenant),
    session: AsyncSession = Depends(get_db_session),
) -> list[DashboardProperty]:
    result = await session.execute(
        text("SELECT id, name, timezone FROM properties WHERE tenant_id = :tenant_id ORDER BY id"),
        {"tenant_id": tenant_id},
    )
    return [DashboardProperty(**row) for row in result.mappings()]


@router.get("/dashboard/summary")
async def get_dashboard_summary(
    property_id: str = Query(min_length=1),
    year: int = Query(ge=2, le=9998),
    month: int = Query(ge=1, le=12),
    tenant_id: str = Depends(dashboard_tenant),
    session: AsyncSession = Depends(get_db_session),
) -> RevenueSummary:
    # A property ID is only unique within a tenant. Authorize even on cache hits.
    timezone = await session.scalar(
        text("SELECT timezone FROM properties WHERE tenant_id = :tenant_id AND id = :property_id"),
        {"tenant_id": tenant_id, "property_id": property_id},
    )
    if timezone is None:
        raise HTTPException(404, "Property not found")

    try:
        return await get_revenue_summary(
            session,
            tenant_id=tenant_id,
            property_id=property_id,
            timezone=timezone,
            year=year,
            month=month,
        )
    except UnsupportedCurrency as exc:
        raise HTTPException(409, "A single currency is required for the revenue total") from exc
    except ZoneInfoNotFoundError as exc:
        raise HTTPException(503, "Property time zone is unavailable") from exc
