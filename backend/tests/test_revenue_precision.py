import unittest
from decimal import Decimal

from app.services.reservations import quantize_currency


class RevenuePrecisionTests(unittest.TestCase):
    def test_fractional_cents_are_summed_before_rounding(self) -> None:
        raw_total = Decimal("333.333") + Decimal("333.333") + Decimal("333.334")

        self.assertEqual(raw_total, Decimal("1000.000"))
        self.assertEqual(quantize_currency(raw_total), Decimal("1000.00"))

    def test_currency_rounding_uses_half_up(self) -> None:
        self.assertEqual(quantize_currency(Decimal("10.005")), Decimal("10.01"))


if __name__ == "__main__":
    unittest.main()
