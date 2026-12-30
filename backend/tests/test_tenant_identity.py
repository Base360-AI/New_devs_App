import unittest

from app.core.tenant_resolver import TenantResolver


class TenantIdentity(unittest.IsolatedAsyncioTestCase):
    async def test_unassigned_user_has_no_default_company(self):
        self.assertIsNone(await TenantResolver.resolve_tenant_id("unknown", "unknown@example.com"))

    async def test_email_alone_does_not_grant_access(self):
        self.assertIsNone(await TenantResolver.resolve_tenant_id("user-ocean", "sunset@propertyflow.com"))
