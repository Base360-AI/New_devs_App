from typing import Any, Dict, List, Optional

import psycopg2
import psycopg2.extras
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.config import settings
from app.core.auth import authenticate_request as get_current_user

router = APIRouter()


def _fetch_properties(tenant_id: str) -> List[Dict[str, Any]]:
    with psycopg2.connect(settings.database_url) as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, tenant_id, name, timezone, created_at
                FROM properties
                WHERE tenant_id = %s
                ORDER BY name
                """,
                (tenant_id,),
            )
            return [dict(row) for row in cur.fetchall()]


@router.get("/properties")
def list_properties(
    tenant_id: Optional[str] = Query(
        None, description="Tenant to list properties for. Defaults to the caller's tenant."
    ),
    current_user=Depends(get_current_user),
) -> Dict[str, Any]:
    """List all properties belonging to a tenant.

    Non-admin users may only list properties of their own tenant.
    """
    user_tenant = getattr(current_user, "tenant_id", None)
    target_tenant = tenant_id or user_tenant

    if not target_tenant:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No tenant_id provided or associated with user")

    if target_tenant != user_tenant and not getattr(current_user, "is_admin", False):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to access another tenant's properties")

    try:
        properties = _fetch_properties(target_tenant)
    except psycopg2.Error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database unavailable")

    return {
        "tenant_id": target_tenant,
        "count": len(properties),
        "properties": properties,
    }
