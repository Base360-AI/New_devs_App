import unittest
from datetime import UTC, datetime

from app.services.reservations import get_month_utc_bounds


class MonthBoundaryTests(unittest.TestCase):
    def test_paris_march_uses_local_calendar_and_dst(self) -> None:
        start, end = get_month_utc_bounds(2024, 3, "Europe/Paris")

        self.assertEqual(start, datetime(2024, 2, 29, 23, 0, tzinfo=UTC))
        self.assertEqual(end, datetime(2024, 3, 31, 22, 0, tzinfo=UTC))

    def test_new_york_march_uses_local_calendar_and_dst(self) -> None:
        start, end = get_month_utc_bounds(2024, 3, "America/New_York")

        self.assertEqual(start, datetime(2024, 3, 1, 5, 0, tzinfo=UTC))
        self.assertEqual(end, datetime(2024, 4, 1, 4, 0, tzinfo=UTC))


if __name__ == "__main__":
    unittest.main()
