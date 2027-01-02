"""Transactional, local SQLite storage for the laundry shop."""

import csv
import os
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
import sqlite3
from uuid import uuid4


DENOMINATIONS = (1000, 500, 200, 100, 50, 20, 10, 5, 1)
SCHEMA_VERSION = 2
APPLICATION_ID = 0x4C41554E


def _integer(value, name, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= 2**63 - 1:
        raise ValueError(f"{name} must be an integer between {minimum} and {2**63 - 1}")
    return value


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must not be blank")
    return value.strip()


def _day(value):
    try:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError
        return value
    except ValueError:
        raise ValueError("day must be a valid YYYY-MM-DD date") from None


def _month(value):
    if not isinstance(value, str) or len(value) != 7:
        raise ValueError("month must be a valid YYYY-MM month")
    _day(value + "-01")
    return value


class LaundryDB:
    """SQLite data store. New databases require explicit ``create=True``."""

    def __init__(self, path, *, create=False, clock=None):
        self.path = Path(path).absolute()
        self.clock = clock or datetime.now
        self._connection = None
        created = False
        if create:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
                created = True
        try:
            self._connection = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)
            self._connection.row_factory = sqlite3.Row
            self._connection.execute("PRAGMA foreign_keys = ON")
            if created:
                self._initialize()
            else:
                self._check_schema()
        except Exception:
            if self._connection is not None:
                self._connection.close()
                self._connection = None
            if created:
                self.path.unlink(missing_ok=True)
            raise

    def _initialize(self):
        statements = (
            "CREATE TABLE orders (id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT NOT NULL UNIQUE, customer_name TEXT NOT NULL, loads INTEGER NOT NULL CHECK(loads > 0), total_cents INTEGER NOT NULL CHECK(total_cents > 0), created_at TEXT NOT NULL, claimed INTEGER NOT NULL DEFAULT 0 CHECK(claimed IN (0,1)))",
            "CREATE TABLE payments (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id), amount_cents INTEGER NOT NULL CHECK(amount_cents > 0), method TEXT NOT NULL CHECK(method IN ('cash','gcash')), received_at TEXT NOT NULL, voided INTEGER NOT NULL DEFAULT 0 CHECK(voided IN (0,1)), voided_at TEXT)",
            "CREATE TABLE expenses (id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents > 0), created_at TEXT NOT NULL, updated_at TEXT NOT NULL, voided INTEGER NOT NULL DEFAULT 0 CHECK(voided IN (0,1)))",
            "CREATE TABLE expense_history (id INTEGER PRIMARY KEY AUTOINCREMENT, expense_id INTEGER NOT NULL REFERENCES expenses(id), label TEXT NOT NULL, amount_cents INTEGER NOT NULL, voided INTEGER NOT NULL, changed_at TEXT NOT NULL, action TEXT NOT NULL)",
            "CREATE TABLE days (day TEXT PRIMARY KEY, opening_cents INTEGER NOT NULL DEFAULT 0 CHECK(opening_cents >= 0), opening_source TEXT CHECK(opening_source IN ('manual','float')), closed INTEGER NOT NULL DEFAULT 0 CHECK(closed IN (0,1)), counted_cents INTEGER, next_float_cents INTEGER, closed_at TEXT)",
            "CREATE TABLE denomination_counts (day TEXT NOT NULL REFERENCES days(day), denomination INTEGER NOT NULL, quantity INTEGER NOT NULL CHECK(quantity >= 0), PRIMARY KEY(day, denomination))",
            "CREATE INDEX payments_received_at ON payments(received_at)",
            "CREATE INDEX expenses_created_at ON expenses(created_at)",
        )
        with self._transaction():
            for statement in statements:
                self._connection.execute(statement)
            self._create_audit_schema()
            self._connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            self._connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _create_audit_schema(self):
        db = self._connection
        db.execute("""CREATE TABLE close_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL REFERENCES days(day),
            opening_cents INTEGER NOT NULL, opening_source TEXT,
            previous_order_cash_cents INTEGER NOT NULL, new_order_cash_cents INTEGER NOT NULL,
            gcash_receipts_cents INTEGER NOT NULL, expense_cents INTEGER NOT NULL,
            expected_cents INTEGER NOT NULL, counted_cents INTEGER NOT NULL,
            variance_cents INTEGER NOT NULL, next_float_cents INTEGER NOT NULL,
            closed_at TEXT NOT NULL, reopened_at TEXT NOT NULL)""")
        db.execute("""CREATE TABLE close_history_counts (
            history_id INTEGER NOT NULL REFERENCES close_history(id),
            denomination INTEGER NOT NULL, quantity INTEGER NOT NULL CHECK(quantity >= 0),
            PRIMARY KEY(history_id, denomination))""")
        for table in ("close_history", "close_history_counts"):
            for operation in ("UPDATE", "DELETE"):
                db.execute(f"CREATE TRIGGER {table}_no_{operation.lower()} BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT, 'close history is immutable'); END")

    def _check_schema(self):
        db = self._connection
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("database integrity check failed")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        application_id = db.execute("PRAGMA application_id").fetchone()[0]
        if application_id != APPLICATION_ID or version not in (1, SCHEMA_VERSION):
            raise sqlite3.DatabaseError(f"unsupported or unrecognized database schema (version {version})")
        if version == 1:
            with self._transaction():
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID or version not in (1, SCHEMA_VERSION):
                    raise sqlite3.DatabaseError(f"unsupported or unrecognized database schema (version {version})")
                self._validate_schema(version)
                if version == 1:
                    db.execute("ALTER TABLE payments ADD COLUMN voided INTEGER NOT NULL DEFAULT 0 CHECK(voided IN (0,1))")
                    db.execute("ALTER TABLE payments ADD COLUMN voided_at TEXT")
                    self._create_audit_schema()
                    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    self._validate_schema(SCHEMA_VERSION)
        else:
            self._validate_schema(version)

    def _validate_schema(self, version):
        db = self._connection
        required = {
            "orders": {"id", "reference", "customer_name", "loads", "total_cents", "created_at", "claimed"},
            "payments": {"id", "order_id", "amount_cents", "method", "received_at"},
            "expenses": {"id", "label", "amount_cents", "created_at", "updated_at", "voided"},
            "expense_history": {"id", "expense_id", "label", "amount_cents", "voided", "changed_at", "action"},
            "days": {"day", "opening_cents", "opening_source", "closed", "counted_cents", "next_float_cents", "closed_at"},
            "denomination_counts": {"day", "denomination", "quantity"},
        }
        if version == 2:
            required["payments"].update({"voided", "voided_at"})
            required["close_history"] = {"id", "day", "opening_cents", "opening_source", "previous_order_cash_cents", "new_order_cash_cents", "gcash_receipts_cents", "expense_cents", "expected_cents", "counted_cents", "variance_cents", "next_float_cents", "closed_at", "reopened_at"}
            required["close_history_counts"] = {"history_id", "denomination", "quantity"}
        for table, columns in required.items():
            actual = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            if not columns.issubset(actual):
                raise sqlite3.DatabaseError(f"invalid database schema: {table}")
            if version == 1 and table == "payments" and actual.intersection({"voided", "voided_at"}):
                raise sqlite3.DatabaseError("unrecognized version 1 payment schema")
        if version == 2:
            for table in ("close_history", "close_history_counts"):
                for operation in ("update", "delete"):
                    name = f"{table}_no_{operation}"
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ? AND tbl_name = ?", (name, table)).fetchone() is None:
                        raise sqlite3.DatabaseError(f"invalid database schema: missing {name}")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise sqlite3.DatabaseError("database foreign key check failed")

    @contextmanager
    def _transaction(self):
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._connection.commit()
        except BaseException:
            self._connection.rollback()
            raise

    def _now(self):
        now = self.clock()
        if not isinstance(now, datetime) or now.utcoffset() is not None:
            raise ValueError("clock must return a naive local datetime")
        return now.isoformat(timespec="seconds")

    def _require_open(self, day):
        row = self._connection.execute("SELECT closed FROM days WHERE day = ?", (day,)).fetchone()
        if row and row["closed"]:
            raise ValueError(f"business day {day} is closed")

    def close(self):
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def create_order(self, customer_name, loads, total_cents):
        customer_name = _text(customer_name, "customer name")
        _integer(loads, "loads", 1)
        _integer(total_cents, "total", 1)
        now = self._now()
        with self._transaction():
            self._require_open(now[:10])
            reference = uuid4().hex[:10].upper()
            cur = self._connection.execute(
                "INSERT INTO orders(reference, customer_name, loads, total_cents, created_at) VALUES (?, ?, ?, ?, ?)",
                (reference, customer_name, loads, total_cents, now),
            )
            order_id = cur.lastrowid
        return self.get_order(order_id)

    def _orders(self):
        return """SELECT o.*, COALESCE(SUM(p.amount_cents), 0) AS paid_cents
                  FROM orders o LEFT JOIN payments p ON p.order_id = o.id AND p.voided = 0"""

    @staticmethod
    def _order_dict(row):
        result = dict(row)
        result["claimed"] = bool(result["claimed"])
        result["balance_cents"] = result["total_cents"] - result["paid_cents"]
        result["payment_status"] = ("unpaid" if not result["paid_cents"] else
                                    "paid" if not result["balance_cents"] else "partial")
        return result

    def get_order(self, order_id):
        _integer(order_id, "order id", 1)
        row = self._connection.execute(self._orders() + " WHERE o.id = ? GROUP BY o.id", (order_id,)).fetchone()
        if row is None:
            raise LookupError("order not found")
        return self._order_dict(row)

    def set_claimed(self, order_id, claimed):
        _integer(order_id, "order id", 1)
        if not isinstance(claimed, bool):
            raise ValueError("claimed must be a boolean")
        with self._transaction():
            cur = self._connection.execute("UPDATE orders SET claimed = ? WHERE id = ?", (int(claimed), order_id))
            if not cur.rowcount:
                raise LookupError("order not found")
        return self.get_order(order_id)

    def search_orders(self, query="", payment_status=None, claimed=None):
        if not isinstance(query, str):
            raise ValueError("query must be text")
        if payment_status not in (None, "unpaid", "partial", "paid"):
            raise ValueError("invalid payment status")
        if claimed is not None and not isinstance(claimed, bool):
            raise ValueError("claimed must be a boolean or None")
        rows = self._connection.execute(self._orders() + " GROUP BY o.id ORDER BY o.id DESC")
        term = query.strip().casefold()
        result = []
        for row in rows:
            order = self._order_dict(row)
            if (term in order["customer_name"].casefold() or term in order["reference"].casefold()) and (payment_status is None or order["payment_status"] == payment_status) and (claimed is None or order["claimed"] == claimed):
                result.append(order)
        return result

    def add_payment(self, order_id, amount_cents, method):
        _integer(amount_cents, "amount", 1)
        if method not in ("cash", "gcash"):
            raise ValueError("method must be cash or gcash")
        now = self._now()
        with self._transaction():
            self._require_open(now[:10])
            order = self.get_order(order_id)
            if now[:10] < order["created_at"][:10]:
                raise ValueError("payment cannot precede its order")
            if amount_cents > order["balance_cents"]:
                raise ValueError("payment exceeds outstanding balance")
            cur = self._connection.execute("INSERT INTO payments(order_id, amount_cents, method, received_at) VALUES (?, ?, ?, ?)", (order_id, amount_cents, method, now))
            payment_id = cur.lastrowid
        return self._payment(payment_id)

    def _payment(self, payment_id):
        _integer(payment_id, "payment id", 1)
        row = self._connection.execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()
        if row is None:
            raise LookupError("payment not found")
        result = dict(row)
        result["voided"] = bool(result["voided"])
        return result

    def void_payment(self, payment_id):
        now = self._now()
        with self._transaction():
            payment = self._payment(payment_id)
            self._require_open(payment["received_at"][:10])
            if payment["voided"]:
                raise ValueError("payment is already voided")
            self._connection.execute("UPDATE payments SET voided = 1, voided_at = ? WHERE id = ?", (now, payment_id))
        return self._payment(payment_id)

    def list_payments(self, day=None, method=None, include_voided=False):
        if day is not None:
            _day(day)
        if method is not None and method not in ("cash", "gcash"):
            raise ValueError("method must be cash or gcash")
        if not isinstance(include_voided, bool):
            raise ValueError("include_voided must be a boolean")
        rows = self._connection.execute("SELECT * FROM payments ORDER BY id DESC")
        result = []
        for row in rows:
            if (day is None or row["received_at"][:10] == day) and (method is None or row["method"] == method) and (include_voided or not row["voided"]):
                payment = dict(row)
                payment["voided"] = bool(payment["voided"])
                result.append(payment)
        return result

    def _expense(self, expense_id):
        _integer(expense_id, "expense id", 1)
        row = self._connection.execute("SELECT * FROM expenses WHERE id = ?", (expense_id,)).fetchone()
        if row is None:
            raise LookupError("expense not found")
        result = dict(row)
        result["voided"] = bool(result["voided"])
        return result

    def add_expense(self, label, amount_cents):
        label = _text(label, "label")
        _integer(amount_cents, "amount", 1)
        now = self._now()
        with self._transaction():
            self._require_open(now[:10])
            cur = self._connection.execute("INSERT INTO expenses(label, amount_cents, created_at, updated_at) VALUES (?, ?, ?, ?)", (label, amount_cents, now, now))
            expense_id = cur.lastrowid
        return self._expense(expense_id)

    def correct_expense(self, expense_id, label, amount_cents):
        label = _text(label, "label")
        _integer(amount_cents, "amount", 1)
        now = self._now()
        with self._transaction():
            expense = self._expense(expense_id)
            self._require_open(expense["created_at"][:10])
            if expense["voided"]:
                raise ValueError("voided expense cannot be corrected")
            self._connection.execute("INSERT INTO expense_history(expense_id, label, amount_cents, voided, changed_at, action) VALUES (?, ?, ?, ?, ?, 'correct')", (expense_id, expense["label"], expense["amount_cents"], 0, now))
            self._connection.execute("UPDATE expenses SET label = ?, amount_cents = ?, updated_at = ? WHERE id = ?", (label, amount_cents, now, expense_id))
        return self._expense(expense_id)

    def void_expense(self, expense_id):
        now = self._now()
        with self._transaction():
            expense = self._expense(expense_id)
            self._require_open(expense["created_at"][:10])
            if expense["voided"]:
                raise ValueError("expense is already voided")
            self._connection.execute("INSERT INTO expense_history(expense_id, label, amount_cents, voided, changed_at, action) VALUES (?, ?, ?, ?, ?, 'void')", (expense_id, expense["label"], expense["amount_cents"], 0, now))
            self._connection.execute("UPDATE expenses SET voided = 1, updated_at = ? WHERE id = ?", (now, expense_id))
        return self._expense(expense_id)

    def list_expenses(self, day=None, include_voided=False):
        if day is not None:
            _day(day)
        if not isinstance(include_voided, bool):
            raise ValueError("include_voided must be a boolean")
        rows = self._connection.execute("SELECT * FROM expenses ORDER BY id DESC")
        result = []
        for row in rows:
            if (day is None or row["created_at"][:10] == day) and (include_voided or not row["voided"]):
                item = dict(row)
                item["voided"] = bool(item["voided"])
                result.append(item)
        return result

    def set_opening(self, day, amount_cents):
        _day(day)
        _integer(amount_cents, "opening", 0)
        with self._transaction():
            self._require_open(day)
            self._connection.execute("INSERT INTO days(day, opening_cents, opening_source) VALUES (?, ?, 'manual') ON CONFLICT(day) DO UPDATE SET opening_cents = excluded.opening_cents, opening_source = 'manual'", (day, amount_cents))
        return self.daily_report(day)

    def close_day(self, day, counts, next_float_cents):
        _day(day)
        _integer(next_float_cents, "next float", 0)
        if not isinstance(counts, dict) or any(isinstance(key, bool) or not isinstance(key, int) or key not in DENOMINATIONS for key in counts):
            raise ValueError("counts must map supported integer denominations to quantities")
        quantities = {denom: _integer(counts.get(denom, 0), "quantity", 0) for denom in DENOMINATIONS}
        counted = sum(denom * 100 * quantity for denom, quantity in quantities.items())
        _integer(counted, "counted total", 0)
        try:
            tomorrow = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        except OverflowError:
            raise ValueError("day has no representable next day") from None
        now = self._now()
        if day > now[:10]:
            raise ValueError("cannot close a future business day")
        with self._transaction():
            self._require_open(day)
            today = self._connection.execute("SELECT opening_source FROM days WHERE day = ?", (day,)).fetchone()
            if today is None or today["opening_source"] is None:
                raise ValueError("set the opening cash before closing the day")
            next_day = self._connection.execute("SELECT opening_cents, opening_source, closed FROM days WHERE day = ?", (tomorrow,)).fetchone()
            if next_day and next_day["closed"]:
                raise ValueError("cannot apply next float: the next business day is closed")
            if next_day and next_day["opening_source"] == "manual" and next_day["opening_cents"] != next_float_cents:
                raise ValueError("next float conflicts with the next day's manually entered opening")
            self._connection.execute("UPDATE days SET closed = 1, counted_cents = ?, next_float_cents = ?, closed_at = ? WHERE day = ?", (counted, next_float_cents, now, day))
            self._connection.executemany("INSERT INTO denomination_counts(day, denomination, quantity) VALUES (?, ?, ?)", [(day, denom, quantity) for denom, quantity in quantities.items()])
            self._connection.execute("""INSERT INTO days(day, opening_cents, opening_source) VALUES (?, ?, 'float')
                ON CONFLICT(day) DO UPDATE SET opening_cents = excluded.opening_cents, opening_source = 'float'
                WHERE days.closed = 0 AND (days.opening_source IS NULL OR days.opening_source = 'float')""", (tomorrow, next_float_cents))
        return self.daily_report(day)

    def reopen_day(self, day):
        _day(day)
        now = self._now()
        with self._transaction():
            db = self._connection
            closed = db.execute("SELECT closed, closed_at FROM days WHERE day = ?", (day,)).fetchone()
            if closed is None or not closed["closed"]:
                raise ValueError("business day is not closed")
            if db.execute("SELECT 1 FROM days WHERE day > ? AND closed = 1 LIMIT 1", (day,)).fetchone():
                raise ValueError("cannot reopen while a later business day is closed")
            report = self.daily_report(day)
            cur = db.execute("""INSERT INTO close_history
                (day, opening_cents, opening_source, previous_order_cash_cents,
                 new_order_cash_cents, gcash_receipts_cents, expense_cents,
                 expected_cents, counted_cents, variance_cents, next_float_cents,
                 closed_at, reopened_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (day, report["opening_cents"], report["opening_source"],
                 report["previous_order_cash_cents"], report["new_order_cash_cents"],
                 report["gcash_receipts_cents"], report["expense_cents"],
                 report["expected_cents"], report["counted_cents"], report["variance_cents"],
                 report["next_float_cents"], closed["closed_at"], now))
            db.executemany("INSERT INTO close_history_counts(history_id, denomination, quantity) VALUES (?, ?, ?)",
                           [(cur.lastrowid, denomination, quantity) for denomination, quantity in report["counts"].items()])
            db.execute("DELETE FROM denomination_counts WHERE day = ?", (day,))
            db.execute("UPDATE days SET closed = 0, counted_cents = NULL, next_float_cents = NULL, closed_at = NULL WHERE day = ?", (day,))
        return self.daily_report(day)

    def list_close_history(self, day=None):
        if day is not None:
            _day(day)
        rows = self._connection.execute("SELECT * FROM close_history WHERE (? IS NULL OR day = ?) ORDER BY id DESC", (day, day)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["counts"] = {count["denomination"]: count["quantity"] for count in self._connection.execute(
                "SELECT denomination, quantity FROM close_history_counts WHERE history_id = ?", (row["id"],))}
            result.append(item)
        return result

    def _totals(self, start, end):
        row = self._connection.execute("""SELECT
            COALESCE(SUM(CASE WHEN p.method = 'cash' AND substr(o.created_at, 1, 10) < substr(p.received_at, 1, 10) THEN p.amount_cents ELSE 0 END), 0) AS previous_order_cash_cents,
            COALESCE(SUM(CASE WHEN p.method = 'cash' AND substr(o.created_at, 1, 10) = substr(p.received_at, 1, 10) THEN p.amount_cents ELSE 0 END), 0) AS new_order_cash_cents,
            COALESCE(SUM(CASE WHEN p.method = 'gcash' THEN p.amount_cents ELSE 0 END), 0) AS gcash_receipts_cents
            FROM payments p JOIN orders o ON o.id = p.order_id
            WHERE p.voided = 0 AND p.received_at >= ? AND p.received_at < ?""", (start, end)).fetchone()
        result = dict(row)
        result["cash_receipts_cents"] = result["previous_order_cash_cents"] + result["new_order_cash_cents"]
        result["expense_cents"] = self._connection.execute("SELECT COALESCE(SUM(amount_cents), 0) FROM expenses WHERE created_at >= ? AND created_at < ? AND voided = 0", (start, end)).fetchone()[0]
        return result

    def daily_report(self, day):
        _day(day)
        result = {"day": day}
        row = self._connection.execute("SELECT * FROM days WHERE day = ?", (day,)).fetchone()
        result["opening_cents"] = row["opening_cents"] if row else 0
        result["opening_source"] = row["opening_source"] if row else None
        result.update(self._totals(day, day + "T\uffff"))
        result["expected_cents"] = result["opening_cents"] + result["cash_receipts_cents"] - result["expense_cents"]
        result["closed"] = bool(row["closed"]) if row else False
        result["counted_cents"] = row["counted_cents"] if row else None
        result["next_float_cents"] = row["next_float_cents"] if row else None
        result["variance_cents"] = (result["counted_cents"] - result["expected_cents"]) if result["counted_cents"] is not None else None
        result["drawer_movement_cents"] = (result["next_float_cents"] - result["counted_cents"]) if result["next_float_cents"] is not None else None
        result["counts"] = {denom: 0 for denom in DENOMINATIONS}
        for count in self._connection.execute("SELECT denomination, quantity FROM denomination_counts WHERE day = ?", (day,)):
            result["counts"][count["denomination"]] = count["quantity"]
        return result

    def monthly_report(self, month):
        _month(month)
        result = {"month": month}
        result.update(self._totals(month + "-01", month + "-99"))
        result["net_cash_cents"] = result["cash_receipts_cents"] - result["expense_cents"]
        return result

    def backup(self, destination):
        destination = Path(destination).absolute()
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            target = sqlite3.connect(destination)
            try:
                self._connection.backup(target)
            finally:
                target.close()
        except BaseException:
            destination.unlink(missing_ok=True)
            raise

    def export_csv(self, kind, destination, *, day=None, month=None):
        if kind == "orders":
            rows = self.search_orders()
            fields = ["id", "reference", "customer_name", "loads", "total_cents", "created_at", "claimed", "paid_cents", "balance_cents", "payment_status"]
        elif kind == "payments":
            rows = self.list_payments(day=day)
            fields = ["id", "order_id", "amount_cents", "method", "received_at"]
        elif kind == "gcash":
            rows = self.list_payments(day=day, method="gcash")
            fields = ["id", "order_id", "amount_cents", "method", "received_at"]
        elif kind == "expenses":
            rows = self.list_expenses(day=day, include_voided=True)
            fields = ["id", "label", "amount_cents", "created_at", "updated_at", "voided"]
        elif kind == "daily":
            rows = [self.daily_report(day)]
            fields = [key for key in rows[0] if key not in ("counts", "gcash_receipts_cents")]
        elif kind == "monthly":
            rows = [self.monthly_report(month)]
            fields = [key for key in rows[0] if key != "gcash_receipts_cents"]
        else:
            raise ValueError("unknown export kind")
        with open(destination, "x", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                safe = {key: ("'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value) for key, value in row.items()}
                writer.writerow(safe)
