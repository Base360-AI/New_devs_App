import unittest

from app.services.cache import build_revenue_cache_key


class RevenueCacheKeyTests(unittest.TestCase):
    def test_same_property_isolated_by_tenant(self) -> None:
        tenant_a_key = build_revenue_cache_key("prop-001", "tenant-a")
        tenant_b_key = build_revenue_cache_key("prop-001", "tenant-b")

        self.assertEqual(tenant_a_key, "revenue:tenant-a:prop-001")
        self.assertEqual(tenant_b_key, "revenue:tenant-b:prop-001")
        self.assertNotEqual(tenant_a_key, tenant_b_key)


if __name__ == "__main__":
    unittest.main()
