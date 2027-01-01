from fastapi import APIRouter, Depends, HTTPException
from typing import Dict, Any, Optional
from app.services.cache import get_revenue_summary
from app.core.auth import authenticate_request as get_current_user

router = APIRouter()

@router.get("/dashboard/summary")
async def get_dashboard_summary(
    property_id: str,
    month: Optional[int] = None,
    year: Optional[int] = None,
    current_user: dict = Depends(get_current_user)
) -> Dict[str, Any]:
    
    tenant_id = getattr(current_user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant for this user")
    
    revenue_data = await get_revenue_summary(property_id, tenant_id, month, year)
    
    total_revenue = revenue_data['total']  # exact string, e.g. "2250.00"
    
    return {
        "property_id": revenue_data['property_id'],
        "total_revenue": total_revenue,
        "currency": revenue_data['currency'],
        "reservations_count": revenue_data['count']
    }


@router.get("/dashboard/properties")
async def get_properties(current_user: dict = Depends(get_current_user)):
    tenant_id = getattr(current_user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant for this user")
    from app.core.database_pool import DatabasePool
    from sqlalchemy import text
    pool = DatabasePool()
    await pool.initialize()
    async with pool.get_session() as session:
        result = await session.execute(
            text("SELECT id, name FROM properties WHERE tenant_id = :t ORDER BY id"),
            {"t": tenant_id},
        )
        return [{"id": r.id, "name": r.name} for r in result.fetchall()]
