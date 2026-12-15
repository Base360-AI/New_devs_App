from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException
from typing import Any, Dict

from app.services.cache import get_revenue_summary
from app.core.auth import authenticate_request as get_current_user

router = APIRouter()


@router.get("/dashboard/summary")
async def get_dashboard_summary(
    property_id: str,
    current_user: Any = Depends(get_current_user)
) -> Dict[str, Any]:
    # Resolve the tenant from the authenticated principal only; never fall
    # back to a shared tenant (or trust tenant headers from the client).
    if isinstance(current_user, dict):
        tenant_id = current_user.get("tenant_id")
    else:
        tenant_id = getattr(current_user, "tenant_id", None)

    if not tenant_id:
        raise HTTPException(
            status_code=403,
            detail="Tenant context is required to access dashboard data",
        )

    revenue_data = await get_revenue_summary(property_id, tenant_id)

    # Keep financial values in Decimal until the final rounding step so no
    # float artifacts/cent drift reach the presentation layer.
    total_revenue = Decimal(str(revenue_data["total"])).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    return {
        "property_id": revenue_data["property_id"],
        "total_revenue": float(total_revenue),
        "currency": revenue_data["currency"],
        "reservations_count": revenue_data["count"]
    }
