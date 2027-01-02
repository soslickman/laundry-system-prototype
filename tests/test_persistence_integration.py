"""Cross-workflow checks using real SQLite files rather than mocks."""

import csv
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from laundry.db import LaundryDB


class PersistenceIntegrationTests(unittest.TestCase):
    def test_leap_day_month_boundary_and_drawer_variance(self):
        with tempfile.TemporaryDirectory() as directory:
            current_time = [datetime(2024, 2, 29, 10, 0)]
            database = LaundryDB(
                Path(directory) / "shop.sqlite3", create=True, clock=lambda: current_time[0]
            )
            try:
                database.set_opening("2024-02-29", 10_000)
                old = database.create_order("First customer", 1, 100_000)
                database.add_payment(old["id"], 20_000, "cash")
                database.add_payment(old["id"], 10_000, "gcash")
                database.add_expense("Soap", 5_000)
                first_counts = dict.fromkeys((1000, 500, 200, 100, 50, 20, 10, 5, 1), 0)
                first_counts.update({200: 1, 50: 1})
                first = database.close_day("2024-02-29", first_counts, 15_000)
                self.assertEqual(first["expected_cents"], 25_000)
                self.assertEqual(first["variance_cents"], 0)
                current_time[0] = datetime(2024, 3, 1, 10, 0)
                database.add_payment(old["id"], 30_000, "cash")
                new = database.create_order("Second customer", 1, 10_000)
                database.add_payment(new["id"], 7_500, "cash")
                database.add_payment(new["id"], 2_500, "gcash")
                database.add_expense("Water", 4_000)
                second_counts = dict.fromkeys((1000, 500, 200, 100, 50, 20, 10, 5, 1), 0)
                second_counts.update({200: 2, 50: 1, 20: 1, 10: 1})
                second = database.close_day("2024-03-01", second_counts, 10_000)
                self.assertEqual(second["opening_cents"], 15_000)
                self.assertEqual(second["previous_order_cash_cents"], 30_000)
                self.assertEqual(second["new_order_cash_cents"], 7_500)
                self.assertEqual(second["expected_cents"], 48_500)
                self.assertEqual(second["variance_cents"], -500)
                self.assertEqual(database.monthly_report("2024-02")["net_cash_cents"], 15_000)
                self.assertEqual(database.monthly_report("2024-03")["net_cash_cents"], 33_500)
            finally:
                database.close()

    def test_mixed_payments_and_backup_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current_time = [datetime(2026, 12, 31, 10, 0)]
            database = LaundryDB(root / "shop.sqlite3", create=True, clock=lambda: current_time[0])
            order = database.create_order("Same Customer", 2, 100_000)
            database.add_payment(order["id"], 20_000, "gcash")
            current_time[0] = datetime(2027, 1, 1, 10, 0)
            database.set_opening("2027-01-01", 10_000)
            database.add_payment(order["id"], 50_000, "cash")
            database.add_payment(order["id"], 30_000, "gcash")
            database.add_expense("Supplies", 5_000)
            backup = root / "backup.sqlite3"
            database.backup(backup)
            database.close()

            restored = LaundryDB(backup)
            try:
                report = restored.daily_report("2027-01-01")
                self.assertEqual(report["previous_order_cash_cents"], 50_000)
                self.assertEqual(report["new_order_cash_cents"], 0)
                self.assertEqual(report["gcash_receipts_cents"], 30_000)
                self.assertEqual(report["expense_cents"], 5_000)
                self.assertEqual(report["expected_cents"], 55_000)
                self.assertEqual(restored.get_order(order["id"])["balance_cents"], 0)
                month = restored.monthly_report("2027-01")
                self.assertEqual(month["cash_receipts_cents"], 50_000)
                self.assertEqual(month["gcash_receipts_cents"], 30_000)
                self.assertEqual(month["expense_cents"], 5_000)
            finally:
                restored.close()

    def test_backup_refuses_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = LaundryDB(root / "shop.sqlite3", create=True)
            destination = root / "existing.sqlite3"
            destination.write_bytes(b"do not replace")
            try:
                with self.assertRaises((ValueError, OSError)):
                    database.backup(destination)
                self.assertEqual(destination.read_bytes(), b"do not replace")
            finally:
                database.close()

    def test_gcash_is_separate_from_cash_report_exports(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = LaundryDB(
                root / "shop.sqlite3", create=True, clock=lambda: datetime(2027, 1, 1, 10)
            )
            try:
                order = database.create_order("Customer", 1, 10000)
                database.add_payment(order["id"], 4000, "cash")
                database.add_payment(order["id"], 6000, "gcash")
                database.export_csv("daily", root / "daily.csv", day="2027-01-01")
                database.export_csv("monthly", root / "monthly.csv", month="2027-01")
                database.export_csv("gcash", root / "gcash.csv", day="2027-01-01")
                for name in ("daily.csv", "monthly.csv"):
                    with (root / name).open(encoding="utf-8-sig", newline="") as handle:
                        self.assertNotIn("gcash_receipts_cents", next(csv.reader(handle)))
                with (root / "gcash.csv").open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.DictReader(handle))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["method"], "gcash")
                self.assertEqual(rows[0]["amount_cents"], "6000")
            finally:
                database.close()


if __name__ == "__main__":
    unittest.main()
