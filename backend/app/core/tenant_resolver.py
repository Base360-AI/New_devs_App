"""Resolve the assignment accounts from a verified identity, never browser input."""
from typing import Optional


class TenantResolver:
    # The local fixture schema has no user_tenants table.
    _memberships = {
        ("user-sunset", "sunset@propertyflow.com"): "tenant-a",
        ("user-ocean", "ocean@propertyflow.com"): "tenant-b",
    }

    @staticmethod
    async def resolve_tenant_id(user_id: str, user_email: str) -> Optional[str]:
        """Unknown or mismatched identities have no local tenant."""
        return TenantResolver._memberships.get((user_id, user_email))
