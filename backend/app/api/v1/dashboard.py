from fastapi import APIRouter, Depends, HTTPException
from typing import Dict, Any
from sqlalchemy import text
from app.services.cache import get_revenue_summary
from app.core.auth import authenticate_request as get_current_user
from app.core.database_pool import db_pool

router = APIRouter()


def _require_tenant(current_user) -> str:
    # Never fall back to a shared default tenant: that would mix tenants' data.
    tenant_id = getattr(current_user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant associated with user")
    return tenant_id


@router.get("/dashboard/summary")
async def get_dashboard_summary(
    property_id: str,
    current_user: dict = Depends(get_current_user)
) -> Dict[str, Any]:

    tenant_id = _require_tenant(current_user)
    revenue_data = await get_revenue_summary(property_id, tenant_id)
    return {
        "property_id": revenue_data['property_id'],
        # total is already rounded to cents with Decimal; float only for JSON transport
        "total_revenue": float(revenue_data['total']),
        "currency": revenue_data['currency'],
        "reservations_count": revenue_data['count']
    }

@router.get("/dashboard/properties")
async def get_dashboard_properties(current_user: dict = Depends(get_current_user)):
    """Properties of the current tenant only (the dashboard used to hardcode all of them)."""
    tenant_id = _require_tenant(current_user)
    if not db_pool.session_factory:
        await db_pool.initialize()
    async with db_pool.get_session() as session:
        rows = await session.execute(
            text("SELECT id, name FROM properties WHERE tenant_id = :tenant_id ORDER BY id"),
            {"tenant_id": tenant_id},
        )
        return [dict(r._mapping) for r in rows]
