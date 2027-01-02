import csv
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
import tempfile
import unittest

from laundry.db import APPLICATION_ID, DENOMINATIONS, LaundryDB, SCHEMA_VERSION


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "shop.sqlite3"
        self.now = datetime(2026, 1, 30, 9, 15, 30)
        self.db = LaundryDB(self.path, create=True, clock=lambda: self.now)
        self.addCleanup(self.db.close)

    def change_time(self, year, month, day, hour=9):
        self.now = datetime(year, month, day, hour, 15, 30)

    def test_orders_search_same_name_status_and_claim(self):
        first = self.db.create_order("  Alice Smith ", 2, 10000)
        second = self.db.create_order("Alice Smith", 1, 8000)
        self.assertNotEqual(first["reference"], second["reference"])
        self.assertEqual(len(self.db.search_orders("alice")), 2)
        self.assertEqual(self.db.search_orders(first["reference"].lower())[0]["id"], first["id"])
        self.db.add_payment(first["id"], 4000, "cash")
        before = self.db.daily_report("2026-01-30")
        updated = self.db.set_claimed(first["id"], True)
        self.assertTrue(updated["claimed"])
        self.assertEqual(updated["balance_cents"], 6000)
        self.assertEqual(updated["payment_status"], "partial")
        self.assertEqual(self.db.daily_report("2026-01-30"), before)
        self.assertEqual([x["id"] for x in self.db.search_orders(payment_status="partial", claimed=True)], [first["id"]])
        self.assertEqual([x["id"] for x in self.db.search_orders(payment_status="unpaid")], [second["id"]])
        self.db.add_payment(first["id"], 6000, "gcash")
        self.assertEqual(self.db.get_order(first["id"])["payment_status"], "paid")

    def test_mixed_payments_dates_months_and_unpaid(self):
        old = self.db.create_order("Old", 1, 20000)
        self.db.create_order("Unpaid", 1, 50000)
        self.db.add_payment(old["id"], 2000, "cash")
        self.db.add_payment(old["id"], 3000, "gcash")
        self.change_time(2026, 2, 1)
        new = self.db.create_order("New", 2, 15000)
        self.db.add_payment(old["id"], 4000, "cash")
        self.db.add_payment(old["id"], 1000, "gcash")
        self.db.add_payment(new["id"], 6000, "cash")
        self.db.add_payment(new["id"], 2000, "gcash")
        self.db.add_expense("Soap", 2500)
        self.db.set_opening("2026-02-01", 5000)
        report = self.db.daily_report("2026-02-01")
        self.assertEqual(report["previous_order_cash_cents"], 4000)
        self.assertEqual(report["new_order_cash_cents"], 6000)
        self.assertEqual(report["cash_receipts_cents"], 10000)
        self.assertEqual(report["gcash_receipts_cents"], 3000)
        self.assertEqual(report["expense_cents"], 2500)
        self.assertEqual(report["expected_cents"], 12500)
        self.assertIsNone(report["counted_cents"])
        january = self.db.monthly_report("2026-01")
        february = self.db.monthly_report("2026-02")
        self.assertEqual((january["cash_receipts_cents"], january["gcash_receipts_cents"]), (2000, 3000))
        self.assertEqual((february["cash_receipts_cents"], february["gcash_receipts_cents"], february["net_cash_cents"]), (10000, 3000, 7500))
        self.assertEqual(len(self.db.list_payments(day="2026-02-01", method="gcash")), 2)
        self.assertEqual(self.db.get_order(old["id"])["balance_cents"], 10000)

    def test_expense_correction_void_and_audit(self):
        expense = self.db.add_expense("Powder", 1100)
        self.change_time(2026, 1, 31)
        corrected = self.db.correct_expense(expense["id"], "Soap", 1250)
        self.assertEqual(corrected["created_at"][:10], "2026-01-30")
        self.assertEqual(corrected["updated_at"][:10], "2026-01-31")
        self.assertEqual(self.db.daily_report("2026-01-30")["expense_cents"], 1250)
        self.assertEqual(self.db.daily_report("2026-01-31")["expense_cents"], 0)
        self.assertTrue(self.db.void_expense(expense["id"])["voided"])
        self.assertEqual(self.db.monthly_report("2026-01")["expense_cents"], 0)
        self.assertEqual(self.db.list_expenses(), [])
        self.assertEqual(len(self.db.list_expenses(include_voided=True)), 1)
        history = self.db._connection.execute("SELECT label, amount_cents, action FROM expense_history ORDER BY id").fetchall()
        self.assertEqual([tuple(row) for row in history], [("Powder", 1100, "correct"), ("Soap", 1250, "void")])
        with self.assertRaises(ValueError):
            self.db.void_expense(expense["id"])
        with self.assertRaises(ValueError):
            self.db.correct_expense(expense["id"], "Again", 100)

    def test_close_counts_variance_float_and_movement(self):
        self.db.set_opening("2026-01-30", 100000)
        order = self.db.create_order("Customer", 1, 50000)
        self.db.add_payment(order["id"], 30000, "cash")
        self.db.add_payment(order["id"], 10000, "gcash")
        self.db.add_expense("Supplies", 10000)
        report = self.db.close_day("2026-01-30", {1000: 1, 100: 1, 50: 1, 20: 2, 10: 1}, 50000)
        self.assertEqual(report["counts"], {d: {1000: 1, 100: 1, 50: 1, 20: 2, 10: 1}.get(d, 0) for d in DENOMINATIONS})
        self.assertEqual(report["counted_cents"], 120000)
        self.assertEqual(report["expected_cents"], 120000)
        self.assertEqual(report["variance_cents"], 0)
        self.assertEqual(report["drawer_movement_cents"], -70000)
        tomorrow = self.db.daily_report("2026-01-31")
        self.assertEqual((tomorrow["opening_cents"], tomorrow["opening_source"]), (50000, "float"))
        self.assertEqual(self.db.monthly_report("2026-01")["expense_cents"], 10000)

    def test_negative_variance_and_drawer_addition(self):
        self.db.set_opening("2026-01-30", 10000)
        report = self.db.close_day("2026-01-30", {50: 1}, 7000)
        self.assertEqual(report["variance_cents"], -5000)
        self.assertEqual(report["drawer_movement_cents"], 2000)

    def test_manual_tomorrow_wins_and_closed_tomorrow_never_changes(self):
        self.db.set_opening("2026-01-30", 0)
        self.db.set_opening("2026-01-31", 2300)
        with self.assertRaises(ValueError):
            self.db.close_day("2026-01-30", {20: 1}, 2000)
        self.assertFalse(self.db.daily_report("2026-01-30")["closed"])
        self.db.close_day("2026-01-30", {20: 1}, 2300)
        self.assertEqual(self.db.daily_report("2026-01-31")["opening_cents"], 2300)
        self.assertEqual(self.db.daily_report("2026-01-31")["opening_source"], "manual")
        self.change_time(2026, 2, 2)
        self.db.set_opening("2026-02-02", 0)
        self.db.close_day("2026-02-02", {50: 1}, 3000)
        self.db.set_opening("2026-02-01", 0)
        with self.assertRaises(ValueError):
            self.db.close_day("2026-02-01", {100: 1}, 7000)
        self.assertFalse(self.db.daily_report("2026-02-01")["closed"])
        closed = self.db.daily_report("2026-02-02")
        self.assertTrue(closed["closed"])
        self.assertEqual(closed["opening_cents"], 0)
        self.assertEqual(self.db.daily_report("2026-02-03")["opening_cents"], 3000)

    def test_close_previous_day_never_cascades_through_closed_days(self):
        self.change_time(2026, 2, 1)
        self.db.set_opening("2026-02-01", 0)
        self.db.close_day("2026-02-01", {100: 1}, 5000)
        before = self.db.daily_report("2026-02-01")
        self.db.set_opening("2026-01-31", 0)
        with self.assertRaises(ValueError):
            self.db.close_day("2026-01-31", {200: 1}, 15000)
        self.assertEqual(self.db.daily_report("2026-02-01"), before)
        self.assertEqual(self.db.daily_report("2026-02-02")["opening_cents"], 5000)

    def test_closed_day_rejects_financial_mutation_but_not_claim(self):
        order = self.db.create_order("A", 1, 10000)
        expense = self.db.add_expense("E", 500)
        self.db.set_opening("2026-01-30", 0)
        self.db.close_day("2026-01-30", {}, 0)
        before = self.db.daily_report("2026-01-30")
        operations = [
            lambda: self.db.create_order("B", 1, 100),
            lambda: self.db.add_payment(order["id"], 100, "cash"),
            lambda: self.db.add_expense("F", 100),
            lambda: self.db.set_opening("2026-01-30", 100),
            lambda: self.db.close_day("2026-01-30", {}, 0),
            lambda: self.db.correct_expense(expense["id"], "F", 100),
            lambda: self.db.void_expense(expense["id"]),
        ]
        for operation in operations:
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                operation()
        self.assertTrue(self.db.set_claimed(order["id"], True)["claimed"])
        self.assertEqual(self.db.daily_report("2026-01-30"), before)
        self.change_time(2026, 1, 31)
        self.db.add_payment(order["id"], 100, "cash")
        self.assertEqual(self.db.daily_report("2026-01-30"), before)

    def test_override_float_manually(self):
        self.db.set_opening("2026-01-30", 0)
        self.db.close_day("2026-01-30", {100: 1}, 5000)
        self.db.set_opening("2026-01-31", 4000)
        self.assertEqual(self.db.daily_report("2026-01-31")["opening_source"], "manual")
        self.assertEqual(self.db.daily_report("2026-01-31")["opening_cents"], 4000)

    def test_order_and_payment_validation_and_rollback(self):
        for args in [("", 1, 100), ("A", 0, 100), ("A", 1, 0), ("A", True, 100), ("A", 1, 1.5), ("A", 1, -1)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.db.create_order(*args)
        order = self.db.create_order("A", 1, 100)
        for amount, method in [(0, "cash"), (101, "cash"), (1, "wallet"), (True, "cash"), (1.0, "cash")]:
            with self.subTest(amount=amount, method=method), self.assertRaises(ValueError):
                self.db.add_payment(order["id"], amount, method)
        self.assertEqual(self.db.list_payments(), [])
        self.assertEqual(self.db.get_order(order["id"])["balance_cents"], 100)
        with self.assertRaises(LookupError):
            self.db.add_payment(999, 1, "cash")
        self.db.add_payment(order["id"], 100, "cash")
        with self.assertRaises(ValueError):
            self.db.add_payment(order["id"], 1, "cash")

    def test_payment_cannot_predate_order(self):
        order = self.db.create_order("A", 1, 100)
        self.change_time(2026, 1, 29)
        with self.assertRaises(ValueError):
            self.db.add_payment(order["id"], 1, "cash")
        self.assertEqual(self.db.list_payments(), [])

    def test_bad_denominations_rejected_atomically(self):
        self.db.set_opening("2026-01-30", 0)
        for counts in [{2: 1}, {100: -1}, {100: 1.5}, {True: 2}, {"100": 1}, {1000: 2**63 - 1}]:
            with self.subTest(counts=counts), self.assertRaises(ValueError):
                self.db.close_day("2026-01-30", counts, 0)
            self.assertFalse(self.db.daily_report("2026-01-30")["closed"])
            self.assertIsNone(self.db.daily_report("2026-01-31")["opening_source"])
        with self.assertRaises(ValueError):
            self.db.close_day("9999-12-31", {}, 0)

    def test_closing_requires_explicit_opening_and_not_future(self):
        with self.assertRaisesRegex(ValueError, "opening"):
            self.db.close_day("2026-01-30", {}, 0)
        self.assertFalse(self.db.daily_report("2026-01-30")["closed"])
        self.db.set_opening("2026-01-31", 0)
        with self.assertRaisesRegex(ValueError, "future"):
            self.db.close_day("2026-01-31", {}, 0)
        self.assertFalse(self.db.daily_report("2026-01-31")["closed"])
        self.db.set_opening("2026-01-30", 0)
        result = self.db.close_day("2026-01-30", {}, 0)
        self.assertTrue(result["closed"])

    def test_bad_dates_and_filters(self):
        for bad in ["2026-02-29", "2026-1-01", "2026-01-1", "no", None, date_value()]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.db.daily_report(bad)
        for bad in ["2026-13", "2026-1", "0000-01", None]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.db.monthly_report(bad)
        with self.assertRaises(ValueError):
            self.db.search_orders(payment_status="invalid")
        with self.assertRaises(ValueError):
            self.db.search_orders(claimed=1)
        with self.assertRaises(ValueError):
            self.db.list_payments(method="invalid")

    def test_persistence_and_explicit_creation(self):
        order = self.db.create_order("Persistent", 3, 3210)
        self.db.add_payment(order["id"], 1000, "gcash")
        self.db.close()
        with LaundryDB(self.path) as reopened:
            self.assertEqual(reopened.get_order(order["id"])["balance_cents"], 2210)
            self.assertEqual(reopened.monthly_report("2026-01")["gcash_receipts_cents"], 1000)
        missing = Path(self.temp.name) / "missing.sqlite3"
        with self.assertRaises(sqlite3.OperationalError):
            LaundryDB(missing)
        self.assertFalse(missing.exists())

    def test_invalid_database_never_overwritten(self):
        for contents in (b"not a sqlite database", b""):
            path = Path(self.temp.name) / ("empty.db" if not contents else "corrupt.db")
            path.write_bytes(contents)
            for create in (False, True):
                with self.subTest(contents=contents, create=create), self.assertRaises(sqlite3.DatabaseError):
                    LaundryDB(path, create=create)
                self.assertEqual(path.read_bytes(), contents)

    def test_future_foreign_and_damaged_schema_rejected(self):
        self.db.close()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        before = self.path.read_bytes()
        with self.assertRaises(sqlite3.DatabaseError):
            LaundryDB(self.path, create=True)
        self.assertEqual(self.path.read_bytes(), before)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            db.execute("PRAGMA application_id = 1")
        with self.assertRaises(sqlite3.DatabaseError):
            LaundryDB(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            db.execute("DROP TABLE denomination_counts")
            db.commit()
        with self.assertRaises(sqlite3.DatabaseError):
            LaundryDB(self.path)

    def test_backup_is_consistent_and_refuses_overwrite(self):
        order = self.db.create_order("A", 1, 3000)
        self.db.add_payment(order["id"], 1000, "cash")
        backup = Path(self.temp.name) / "backup.sqlite3"
        self.db.backup(backup)
        self.db.add_payment(order["id"], 500, "gcash")
        with LaundryDB(backup) as restored:
            self.assertEqual(restored.get_order(order["id"])["balance_cents"], 2000)
            self.assertEqual(restored.monthly_report("2026-01")["cash_receipts_cents"], 1000)
            self.assertEqual(restored.monthly_report("2026-01")["gcash_receipts_cents"], 0)
        before = backup.read_bytes()
        with self.assertRaises(FileExistsError):
            self.db.backup(backup)
        self.assertEqual(backup.read_bytes(), before)
        with self.assertRaises(FileExistsError):
            self.db.backup(self.path)

    def test_exports_and_no_overwrite(self):
        order = self.db.create_order("=Danger", 1, 3000)
        self.db.add_payment(order["id"], 1000, "cash")
        expense = self.db.add_expense("@Danger", 200)
        self.db.void_expense(expense["id"])
        for kind in ("orders", "payments", "expenses", "daily", "monthly"):
            path = Path(self.temp.name) / (kind + ".csv")
            self.db.export_csv(kind, path, day="2026-01-30", month="2026-01")
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            if kind == "orders":
                self.assertEqual(rows[0]["customer_name"], "'=Danger")
            if kind == "expenses":
                self.assertEqual(rows[0]["label"], "'@Danger")
            with self.assertRaises(FileExistsError):
                self.db.export_csv(kind, path, day="2026-01-30", month="2026-01")
        with self.assertRaises(ValueError):
            self.db.export_csv("unknown", Path(self.temp.name) / "bad.csv")

    def test_clock_contract(self):
        self.db.clock = lambda: "2026-01-01"
        with self.assertRaises(ValueError):
            self.db.create_order("A", 1, 100)
        self.assertEqual(self.db.search_orders(), [])

    def test_void_mixed_method_payments_restores_balance_and_filters_reports(self):
        order = self.db.create_order("A", 1, 10000)
        cash = self.db.add_payment(order["id"], 3000, "cash")
        gcash = self.db.add_payment(order["id"], 2000, "gcash")
        self.db.set_claimed(order["id"], True)
        self.change_time(2026, 2, 1)
        later = self.db.add_payment(order["id"], 5000, "cash")
        original = self.db.get_order(order["id"])
        self.assertEqual(original["payment_status"], "paid")
        voided = self.db.void_payment(cash["id"])
        self.assertEqual((voided["amount_cents"], voided["method"], voided["received_at"]), (3000, "cash", cash["received_at"]))
        self.assertTrue(voided["voided"])
        self.assertEqual(voided["voided_at"], "2026-02-01T09:15:30")
        restored = self.db.get_order(order["id"])
        self.assertTrue(restored["claimed"])
        self.assertEqual((restored["paid_cents"], restored["balance_cents"], restored["payment_status"]), (7000, 3000, "partial"))
        self.assertEqual(self.db.daily_report("2026-01-30")["cash_receipts_cents"], 0)
        self.assertEqual(self.db.daily_report("2026-01-30")["gcash_receipts_cents"], 2000)
        self.assertEqual(self.db.monthly_report("2026-02")["previous_order_cash_cents"], 5000)
        self.assertEqual({row["id"] for row in self.db.list_payments()}, {gcash["id"], later["id"]})
        self.assertEqual(len(self.db.list_payments(day="2026-01-30", method="cash", include_voided=True)), 1)
        self.db.void_payment(gcash["id"])
        self.assertEqual(self.db.monthly_report("2026-01")["gcash_receipts_cents"], 0)
        self.assertEqual(self.db.get_order(order["id"])["balance_cents"], 5000)
        self.db.add_payment(order["id"], 5000, "gcash")
        self.assertEqual(self.db.get_order(order["id"])["payment_status"], "paid")
        with self.assertRaisesRegex(ValueError, "already voided"):
            self.db.void_payment(cash["id"])
        with self.assertRaises(LookupError):
            self.db.void_payment(9999)
        with self.assertRaises(ValueError):
            self.db.list_payments(include_voided=1)

    def test_void_closed_day_requires_reopen_and_preserves_history(self):
        order = self.db.create_order("A", 1, 10000)
        payment = self.db.add_payment(order["id"], 3000, "cash")
        expense = self.db.add_expense("Soap", 1000)
        self.db.set_opening("2026-01-30", 5000)
        self.db.close_day("2026-01-30", {50: 1, 20: 1}, 4000)
        before = self.db.daily_report("2026-01-30")
        tomorrow = self.db.daily_report("2026-01-31")
        with self.assertRaisesRegex(ValueError, "closed"):
            self.db.void_payment(payment["id"])
        with self.assertRaisesRegex(ValueError, "closed"):
            self.db.correct_expense(expense["id"], "New soap", 500)
        self.change_time(2026, 1, 31)
        opened = self.db.reopen_day("2026-01-30")
        self.assertFalse(opened["closed"])
        self.assertIsNone(opened["counted_cents"])
        self.assertIsNone(opened["next_float_cents"])
        self.assertEqual(opened["counts"], dict.fromkeys(DENOMINATIONS, 0))
        self.assertEqual(self.db.daily_report("2026-01-31"), tomorrow)
        self.db.void_payment(payment["id"])
        self.db.correct_expense(expense["id"], "New soap", 500)
        self.assertEqual(self.db.daily_report("2026-01-30")["expected_cents"], 4500)
        history = self.db.list_close_history("2026-01-30")
        self.assertEqual(len(history), 1)
        snapshot = history[0]
        for key in ("opening_cents", "opening_source", "previous_order_cash_cents", "new_order_cash_cents", "gcash_receipts_cents", "expense_cents", "expected_cents", "counted_cents", "variance_cents", "next_float_cents", "counts"):
            self.assertEqual(snapshot[key], before[key], key)
        self.assertEqual(snapshot["closed_at"], "2026-01-30T09:15:30")
        self.assertEqual(snapshot["reopened_at"], "2026-01-31T09:15:30")
        self.assertEqual(self.db.list_close_history("2026-01-31"), [])
        with self.assertRaises(ValueError):
            self.db.reopen_day("2026-01-30")
        self.db.close_day("2026-01-30", {20: 2}, 3500)
        self.assertEqual(self.db.daily_report("2026-01-31")["opening_cents"], 3500)
        self.assertEqual(self.db.list_close_history("2026-01-30"), history)
        self.db.close()
        with LaundryDB(self.path) as reopened:
            self.assertEqual(reopened.list_close_history("2026-01-30"), history)
            self.assertTrue(reopened.list_payments(include_voided=True)[0]["voided"])

    def test_reopen_preserves_manual_opening_and_reclose_checks_conflict(self):
        self.db.set_opening("2026-01-30", 1000)
        self.db.close_day("2026-01-30", {20: 1}, 1800)
        self.db.set_opening("2026-01-31", 1500)
        self.db.reopen_day("2026-01-30")
        self.assertEqual((self.db.daily_report("2026-01-31")["opening_cents"], self.db.daily_report("2026-01-31")["opening_source"]), (1500, "manual"))
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.db.close_day("2026-01-30", {10: 1}, 1200)
        self.assertFalse(self.db.daily_report("2026-01-30")["closed"])
        self.assertEqual(self.db.daily_report("2026-01-31")["opening_cents"], 1500)
        self.db.close_day("2026-01-30", {10: 1}, 1500)
        self.db.reopen_day("2026-01-30")
        snapshots = self.db.list_close_history()
        self.assertEqual(len(snapshots), 2)
        self.assertEqual([row["next_float_cents"] for row in snapshots], [1500, 1800])
        self.assertEqual([row["counts"][20] for row in snapshots], [0, 1])

    def test_reopen_rejects_any_later_closed_day_without_changes(self):
        self.db.set_opening("2026-01-30", 0)
        self.db.close_day("2026-01-30", {}, 2000)
        self.change_time(2026, 2, 2)
        self.db.set_opening("2026-02-02", 0)
        self.db.close_day("2026-02-02", {}, 500)
        first = self.db.daily_report("2026-01-30")
        second = self.db.daily_report("2026-02-02")
        tomorrow = self.db.daily_report("2026-01-31")
        with self.assertRaisesRegex(ValueError, "later"):
            self.db.reopen_day("2026-01-30")
        self.assertEqual(self.db.daily_report("2026-01-30"), first)
        self.assertEqual(self.db.daily_report("2026-01-31"), tomorrow)
        self.assertEqual(self.db.daily_report("2026-02-02"), second)
        self.assertEqual(self.db.list_close_history(), [])
        self.db.reopen_day("2026-02-02")
        self.db.reopen_day("2026-01-30")

    def test_close_audit_is_immutable_and_reopen_failure_rolls_back(self):
        self.db.set_opening("2026-01-30", 0)
        self.db.close_day("2026-01-30", {5: 2}, 500)
        original = self.db.daily_report("2026-01-30")
        self.db._connection.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON close_history_counts BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.reopen_day("2026-01-30")
        self.assertEqual(self.db.daily_report("2026-01-30"), original)
        self.assertEqual(self.db.list_close_history(), [])
        self.db._connection.execute("DROP TRIGGER fail_audit")
        self.db.reopen_day("2026-01-30")
        snapshot = self.db.list_close_history()[0]
        for statement in ("UPDATE close_history SET next_float_cents = 1", "DELETE FROM close_history", "UPDATE close_history_counts SET quantity = 0", "DELETE FROM close_history_counts"):
            with self.subTest(statement=statement), self.assertRaises(sqlite3.IntegrityError):
                self.db._connection.execute(statement)
        self.assertEqual(self.db.list_close_history()[0], snapshot)

    def test_voided_receipts_excluded_from_csv_and_gcash_csv_separate(self):
        order = self.db.create_order("A", 1, 9000)
        cash = self.db.add_payment(order["id"], 1000, "cash")
        gcash = self.db.add_payment(order["id"], 2000, "gcash")
        self.db.void_payment(cash["id"])
        for kind in ("payments", "gcash", "daily", "monthly"):
            path = Path(self.temp.name) / (kind + "-separate.csv")
            self.db.export_csv(kind, path, day="2026-01-30", month="2026-01")
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            if kind in ("daily", "monthly"):
                self.assertNotIn("gcash_receipts_cents", rows[0])
            else:
                self.assertEqual(int(rows[0]["id"]), gcash["id"])

    def test_version_one_migration_preserves_records_and_enables_corrections(self):
        path = Path(self.temp.name) / "old.sqlite3"
        make_v1_database(path)
        with LaundryDB(path, clock=lambda: self.now) as migrated:
            self.assertEqual(migrated._connection.execute("PRAGMA user_version").fetchone()[0], 2)
            order = migrated.get_order(1)
            self.assertEqual((order["balance_cents"], order["claimed"]), (5000, True))
            self.assertEqual(migrated.daily_report("2026-01-30")["cash_receipts_cents"], 3000)
            self.assertEqual(migrated.daily_report("2026-01-30")["gcash_receipts_cents"], 2000)
            self.assertEqual(migrated.daily_report("2026-01-30")["expense_cents"], 1000)
            self.assertTrue(all(not payment["voided"] and payment["voided_at"] is None for payment in migrated.list_payments()))
            migrated.reopen_day("2026-01-30")
            history = migrated.list_close_history()[0]
            self.assertEqual((history["counted_cents"], history["next_float_cents"], history["counts"][50]), (5000, 4000, 1))
            migrated.void_payment(1)
            self.assertEqual(migrated.get_order(1)["balance_cents"], 8000)
            self.assertEqual(migrated.daily_report("2026-01-30")["gcash_receipts_cents"], 2000)
            self.assertEqual(migrated.daily_report("2026-01-31")["opening_cents"], 4000)
        with LaundryDB(path) as reopened:
            self.assertEqual(reopened.list_close_history()[0], history)
            self.assertEqual(reopened.get_order(1)["balance_cents"], 8000)

    def test_failed_migration_rolls_back_schema_version_and_data(self):
        path = Path(self.temp.name) / "old-conflict.sqlite3"
        make_v1_database(path)
        with closing(sqlite3.connect(path)) as raw:
            raw.execute("CREATE TABLE close_history (untouched TEXT)")
            raw.execute("INSERT INTO close_history VALUES ('keep me')")
            raw.commit()
        with self.assertRaises(sqlite3.DatabaseError):
            LaundryDB(path)
        with closing(sqlite3.connect(path)) as raw:
            self.assertEqual(raw.execute("PRAGMA user_version").fetchone()[0], 1)
            columns = {row[1] for row in raw.execute("PRAGMA table_info(payments)")}
            self.assertNotIn("voided", columns)
            self.assertNotIn("voided_at", columns)
            self.assertEqual(raw.execute("SELECT * FROM close_history").fetchall(), [("keep me",)])
            self.assertEqual(raw.execute("SELECT SUM(amount_cents) FROM payments").fetchone()[0], 5000)
            self.assertIsNone(raw.execute("SELECT name FROM sqlite_master WHERE name = 'close_history_counts'").fetchone())


def make_v1_database(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(f"""
            PRAGMA application_id = {APPLICATION_ID};
            PRAGMA user_version = 1;
            CREATE TABLE orders (id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT NOT NULL UNIQUE, customer_name TEXT NOT NULL, loads INTEGER NOT NULL CHECK(loads > 0), total_cents INTEGER NOT NULL CHECK(total_cents > 0), created_at TEXT NOT NULL, claimed INTEGER NOT NULL DEFAULT 0 CHECK(claimed IN (0,1)));
            CREATE TABLE payments (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id), amount_cents INTEGER NOT NULL CHECK(amount_cents > 0), method TEXT NOT NULL CHECK(method IN ('cash','gcash')), received_at TEXT NOT NULL);
            CREATE TABLE expenses (id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents > 0), created_at TEXT NOT NULL, updated_at TEXT NOT NULL, voided INTEGER NOT NULL DEFAULT 0 CHECK(voided IN (0,1)));
            CREATE TABLE expense_history (id INTEGER PRIMARY KEY AUTOINCREMENT, expense_id INTEGER NOT NULL REFERENCES expenses(id), label TEXT NOT NULL, amount_cents INTEGER NOT NULL, voided INTEGER NOT NULL, changed_at TEXT NOT NULL, action TEXT NOT NULL);
            CREATE TABLE days (day TEXT PRIMARY KEY, opening_cents INTEGER NOT NULL DEFAULT 0 CHECK(opening_cents >= 0), opening_source TEXT CHECK(opening_source IN ('manual','float')), closed INTEGER NOT NULL DEFAULT 0 CHECK(closed IN (0,1)), counted_cents INTEGER, next_float_cents INTEGER, closed_at TEXT);
            CREATE TABLE denomination_counts (day TEXT NOT NULL REFERENCES days(day), denomination INTEGER NOT NULL, quantity INTEGER NOT NULL CHECK(quantity >= 0), PRIMARY KEY(day, denomination));
            CREATE INDEX payments_received_at ON payments(received_at);
            CREATE INDEX expenses_created_at ON expenses(created_at);
            INSERT INTO orders VALUES (1, 'ABC123', 'Legacy', 1, 10000, '2026-01-30T08:00:00', 1);
            INSERT INTO payments VALUES (1, 1, 3000, 'cash', '2026-01-30T09:00:00');
            INSERT INTO payments VALUES (2, 1, 2000, 'gcash', '2026-01-30T09:01:00');
            INSERT INTO expenses VALUES (1, 'Soap', 1000, '2026-01-30T09:02:00', '2026-01-30T09:02:00', 0);
            INSERT INTO days VALUES ('2026-01-30', 3000, 'manual', 1, 5000, 4000, '2026-01-30T18:00:00');
            INSERT INTO days VALUES ('2026-01-31', 4000, 'float', 0, NULL, NULL, NULL);
            INSERT INTO denomination_counts VALUES ('2026-01-30', 50, 1);
        """)


def date_value():
    return datetime(2026, 1, 1).date()


if __name__ == "__main__":
    unittest.main()
