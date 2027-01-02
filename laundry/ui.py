"""Offline Qt interface for orders, cash reconciliation, and reports."""

import sqlite3
from decimal import Decimal, InvalidOperation
from pathlib import Path

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtCore import QRegularExpression
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton, QScrollArea,
    QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from laundry.style import STYLESHEET


DENOMINATIONS = (1000, 500, 200, 100, 50, 20, 10, 5, 1)


def money(cents):
    if cents is None:
        return "Not recorded"
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}PHP {cents // 100:,}.{cents % 100:02d}"


def parse_money(text, *, positive=False):
    try:
        value = Decimal(text.strip())
        if not value.is_finite() or value < 0 or value.as_tuple().exponent < -2:
            raise ValueError
        cents = int(value * 100)
        if positive and cents <= 0:
            raise ValueError
        if cents > 2**63 - 1:
            raise ValueError
        return cents
    except (InvalidOperation, ValueError, OverflowError):
        raise ValueError("Enter a valid amount with at most two decimal places" + (" greater than zero." if positive else ".")) from None


def money_input(value=""):
    field = QLineEdit(value)
    field.setPlaceholderText("0.00")
    field.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,14}(\.\d{0,2})?"), field))
    field.setAccessibleName("Amount in pesos")
    return field


def label(text, name=None, wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def button(text, callback, name=None):
    widget = QPushButton(text)
    if name:
        widget.setObjectName(name)
    widget.clicked.connect(callback)
    return widget


def card():
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(10)
    return frame, layout


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setAlternatingRowColors(True)
    widget.verticalHeader().setVisible(False)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    widget.horizontalHeader().setToolTip("Drag column edges to resize. Scroll horizontally to see more columns.")
    widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    widget.resizeColumnsToContents()
    widget.setProperty("columnsSized", False)
    widget.setMinimumHeight(220)
    return widget


def fill_table(widget, rows):
    widget.setRowCount(len(rows))
    for row_number, (record_id, values) in enumerate(rows):
        for col, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setData(Qt.ItemDataRole.UserRole, record_id)
            widget.setItem(row_number, col, item)
    if rows and not widget.property("columnsSized"):
        widget.resizeColumnsToContents()
        widget.setProperty("columnsSized", True)


def selected_id(widget):
    row = widget.currentRow()
    return widget.item(row, 0).data(Qt.ItemDataRole.UserRole) if row >= 0 and widget.item(row, 0) else None


class MainWindow(QMainWindow):
    def __init__(self, db, path):
        super().__init__()
        self.db = db
        self.database_path = Path(path)
        self.setWindowTitle("Rag's Laundry")
        self.setMinimumSize(680, 480)
        self.resize(1250, 800)
        self.setStyleSheet(STYLESHEET)
        self.today_actions = []
        self.day_actions = []
        self._float_edited = False
        self._building_close = False
        self._build()
        self.refresh()

    def _build(self):
        root = QWidget()
        root.setObjectName("main")
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.setCentralWidget(root)
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(182)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 24, 16, 18)
        side.setSpacing(6)
        side.addWidget(label("Rag's Laundry", "brand"))
        side.addSpacing(30)
        self.stack = QStackedWidget()
        self.nav = []
        for title, builder in (("Dashboard", self._dashboard), ("Orders", self._orders),
                               ("Expenses", self._expenses), ("Cash close", self._close),
                               ("GCash", self._gcash), ("Reports & data", self._reports)):
            index = self.stack.count()
            nav = QPushButton(title)
            nav.setObjectName("nav")
            nav.setCheckable(True)
            nav.clicked.connect(lambda checked=False, i=index: self.navigate(i))
            self.nav.append(nav)
            side.addWidget(nav)
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(28, 24, 28, 28)
            layout.setSpacing(18)
            builder(layout)
            layout.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)
        side.addStretch(1)
        side.addWidget(label("Your records stay on this device.", "brandSub", True))
        outer.addWidget(sidebar)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        header.setContentsMargins(28, 16, 28, 10)
        header.addWidget(label("BUSINESS DATE", "metricLabel"))
        self.day = QDateEdit(QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("dd MMM yyyy")
        self.day.setAccessibleName("Selected business date")
        self.day.dateChanged.connect(self.refresh)
        header.addWidget(self.day)
        header.addWidget(button("Today", lambda: self.day.setDate(QDate.currentDate())))
        header.addStretch(1)
        self.date_notice = label("", "muted")
        header.addWidget(self.date_notice)
        right.addLayout(header)
        right.addWidget(self.stack, 1)
        outer.addLayout(right, 1)
        self.navigate(0)

    def navigate(self, index):
        self.stack.setCurrentIndex(index)
        for i, nav in enumerate(self.nav):
            nav.setChecked(i == index)

    def heading(self, layout, title, subtitle):
        layout.addWidget(label(title, "pageTitle"))
        layout.addWidget(label(subtitle, "muted", True))

    def action(self, text, callback, name=None, *, selected_day=False):
        result = button(text, callback, name)
        (self.day_actions if selected_day else self.today_actions).append(result)
        return result

    def _dashboard(self, layout):
        self.heading(layout, "Daily overview", "Cash movement for the selected business date. GCash is reported separately.")
        self.dashboard_notice = label("", "notice", True)
        layout.addWidget(self.dashboard_notice)
        grid = QGridLayout()
        grid.setSpacing(12)
        self.metrics = {}
        names = [
            ("opening_cents", "OPENING CASH"), ("previous_order_cash_cents", "PREVIOUS-ORDER CASH"),
            ("new_order_cash_cents", "NEW-ORDER CASH"), ("expense_cents", "CASH EXPENSES"),
            ("expected_cents", "EXPECTED CASH CLOSE"), ("counted_cents", "COUNTED CASH"),
            ("variance_cents", "CASH VARIANCE"), ("cash_receipts_cents", "TOTAL CASH RECEIPTS"),
        ]
        for i, (key, title) in enumerate(names):
            box, box_layout = card()
            box_layout.addWidget(label(title, "metricLabel"))
            value = label("--", "metricValue")
            value.setWordWrap(True)
            self.metrics[key] = value
            box_layout.addWidget(value)
            grid.addWidget(box, i // 2, i % 2)
        layout.addLayout(grid)
        actions = QHBoxLayout()
        self.opening_button = self.action("Set opening cash", self.set_opening, "primary", selected_day=True)
        actions.addWidget(self.opening_button)
        actions.addWidget(button("Go to cash close", lambda: self.navigate(3)))
        actions.addStretch(1)
        layout.addLayout(actions)

    def _orders(self, layout):
        self.heading(layout, "Orders", "Find an order by customer or reference. Payments are recorded on the actual receipt date.")
        controls = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search customer or reference")
        self.search.setAccessibleName("Search orders")
        self.search.textChanged.connect(self.refresh_orders)
        controls.addWidget(self.search, 2)
        self.payment_filter = QComboBox()
        for title, value in (("All payments", None), ("Unpaid", "unpaid"), ("Partial", "partial"), ("Paid", "paid")):
            self.payment_filter.addItem(title, value)
        self.payment_filter.setAccessibleName("Filter by payment status")
        self.payment_filter.currentIndexChanged.connect(self.refresh_orders)
        controls.addWidget(self.payment_filter)
        self.claim_filter = QComboBox()
        for title, value in (("All claims", None), ("Unclaimed", False), ("Claimed", True)):
            self.claim_filter.addItem(title, value)
        self.claim_filter.setAccessibleName("Filter by claimed status")
        self.claim_filter.currentIndexChanged.connect(self.refresh_orders)
        controls.addWidget(self.claim_filter)
        layout.addLayout(controls)
        self.orders_table = table(["Reference", "Customer", "Created", "Loads", "Total", "Paid", "Balance", "Payment", "Claim"])
        layout.addWidget(self.orders_table)
        actions = QHBoxLayout()
        actions.addWidget(self.action("New order", self.create_order, "primary"))
        actions.addWidget(self.action("Cash payment", lambda: self.record_payment("cash")))
        actions.addWidget(self.action("GCash payment", lambda: self.record_payment("gcash")))
        actions.addWidget(self.action("Change claimed status", self.change_claim))
        actions.addWidget(button("View receipts", self.view_receipts))
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addWidget(label("Order and payment actions use the current local date and time, not a historical date.", "muted", True))

    def _expenses(self, layout):
        self.heading(layout, "Cash expenses", "Expenses are cash-only. Voided entries remain visible for your records.")
        self.expenses_table = table(["Date and time", "Description", "Amount", "Status", "Updated"])
        layout.addWidget(self.expenses_table)
        actions = QHBoxLayout()
        actions.addWidget(self.action("Add expense", self.add_expense, "primary"))
        actions.addWidget(self.action("Correct expense", self.correct_expense, selected_day=True))
        actions.addWidget(self.action("Void expense", self.void_expense, "danger", selected_day=True))
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addWidget(label("Expenses on an open selected day can be corrected or voided only after confirmation. New expenses always use today.", "muted", True))

    def _close(self, layout):
        self.heading(layout, "Cash close", "Count physical cash, reconcile the drawer, then choose the next day's opening float.")
        self.close_status = label("", "notice", True)
        layout.addWidget(self.close_status)
        box, content = card()
        content.addWidget(label("Denomination counter", "sectionTitle"))
        content.addWidget(label("Enter the number of notes or coins, not their value. The smallest supported denomination is PHP 1; centavo amounts may leave a variance.", "muted", True))
        grid = QGridLayout()
        self.counts = {}
        self.count_totals = {}
        for i, denomination in enumerate(DENOMINATIONS):
            grid.addWidget(label(f"PHP {denomination:,}"), i, 0)
            count = QSpinBox()
            count.setRange(0, 1000000)
            count.setAccessibleName(f"Number of {denomination} peso notes or coins")
            count.valueChanged.connect(self.update_count)
            self.counts[denomination] = count
            grid.addWidget(count, i, 1)
            total = label(money(0))
            self.count_totals[denomination] = total
            grid.addWidget(total, i, 2)
        content.addLayout(grid)
        self.counted_label = label(money(0), "metricValue")
        content.addWidget(label("TOTAL COUNTED", "metricLabel"))
        content.addWidget(self.counted_label)
        layout.addWidget(box)
        box, content = card()
        self.close_expected = label("")
        self.close_variance = label("")
        self.close_movement = label("", "muted", True)
        content.addWidget(self.close_expected)
        content.addWidget(self.close_variance)
        form = QFormLayout()
        self.next_float = money_input("0.00")
        self.next_float.setAccessibleName("Next day opening float in pesos")
        self.next_float.textEdited.connect(self.float_edited)
        self.next_float.textChanged.connect(self.update_movement)
        form.addRow("Next-day opening float (PHP)", self.next_float)
        content.addLayout(form)
        content.addWidget(self.close_movement)
        self.close_button = self.action("Save cash close", self.save_close, "primary", selected_day=True)
        content.addWidget(self.close_button)
        self.reopen_button = button("Reopen cash day", self.reopen_day)
        content.addWidget(self.reopen_button)
        content.addWidget(button("View previous closes", self.view_close_history))
        layout.addWidget(box)

    def _gcash(self, layout):
        self.heading(layout, "GCash receipts", "A separate record of GCash payments. These amounts never enter the cash drawer or cash totals.")
        box, content = card()
        content.addWidget(label("SELECTED DAY", "metricLabel"))
        self.gcash_day = label("--", "metricValue")
        content.addWidget(self.gcash_day)
        content.addWidget(label("SELECTED REPORT MONTH", "metricLabel"))
        self.gcash_month = label("--", "metricValue")
        content.addWidget(self.gcash_month)
        content.addWidget(label("Change the report month in Reports & data.", "muted", True))
        layout.addWidget(box)
        layout.addWidget(label("Receipts on the selected day", "sectionTitle"))
        self.gcash_table = table(["Received", "Order ID", "Amount"])
        layout.addWidget(self.gcash_table)
        layout.addWidget(label("To record a GCash receipt, select an order and use GCash payment on the Orders page.", "muted", True))

    def _reports(self, layout):
        self.heading(layout, "Reports & data", "Cash totals follow receipt and expense dates. GCash is never included in cash totals.")
        box, content = card()
        content.addWidget(label("Daily report", "sectionTitle"))
        self.daily_report_label = label("", wrap=True)
        self.daily_report_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        content.addWidget(self.daily_report_label)
        layout.addWidget(box)
        box, content = card()
        content.addWidget(label("Monthly report", "sectionTitle"))
        month_row = QHBoxLayout()
        month_row.addWidget(label("Month"))
        self.month = QDateEdit(QDate.currentDate())
        self.month.setDisplayFormat("MMM yyyy")
        self.month.setCalendarPopup(True)
        self.month.setAccessibleName("Report month")
        self.month.dateChanged.connect(self.refresh_month)
        month_row.addWidget(self.month)
        month_row.addStretch(1)
        content.addLayout(month_row)
        self.monthly_report_label = label("", wrap=True)
        self.monthly_report_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        content.addWidget(self.monthly_report_label)
        layout.addWidget(box)
        box, content = card()
        content.addWidget(label("Backup & export", "sectionTitle"))
        content.addWidget(label("Backups contain all records. CSV exports use the selected day or month where applicable. Choose a new file for each export.", "muted", True))
        data_row = QHBoxLayout()
        data_row.addWidget(button("Back up database", self.backup, "primary"))
        self.export_kind = QComboBox()
        for title, value in (("Orders", "orders"), ("Payments for selected day", "payments"), ("GCash receipts for selected day", "gcash"), ("Expenses for selected day", "expenses"), ("Daily cash report", "daily"), ("Monthly cash report", "monthly")):
            self.export_kind.addItem(title, value)
        self.export_kind.setAccessibleName("Export data type")
        data_row.addWidget(self.export_kind)
        data_row.addWidget(button("Export CSV", self.export_csv))
        content.addLayout(data_row)
        content.addWidget(label(f"Database: {self.database_path}", "muted", True))
        layout.addWidget(box)

    def current_day(self):
        return self.day.date().toString("yyyy-MM-dd")

    def current_month(self):
        return self.month.date().toString("yyyy-MM")

    def require_today(self):
        if self.day.date() != QDate.currentDate():
            raise ValueError("Select today to create an order, payment, or expense; new transactions use the current local date.")

    def require_open_day(self):
        if self.day.date() > QDate.currentDate():
            raise ValueError("A future business day cannot be changed.")
        if self.db.daily_report(self.current_day())["closed"]:
            raise ValueError("This business day is closed and cannot be changed here.")

    def error(self, error):
        QMessageBox.warning(self, "Unable to complete action", str(error))

    def run(self, operation):
        try:
            return operation()
        except (ValueError, LookupError, sqlite3.Error, OSError, OverflowError) as error:
            self.error(error)
            return None

    def confirm(self, title, message):
        return QMessageBox.question(
            self, title, message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes

    def form(self, title, fields, submit, description="", *, selected_day=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(380)
        layout = QVBoxLayout(dialog)
        if description:
            layout.addWidget(label(description, "muted", True))
        form = QFormLayout()
        for text, widget in fields:
            form.addRow(text, widget)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(dialog.reject)

        def save():
            try:
                self.require_open_day() if selected_day else self.require_today()
                if submit() is not False:
                    dialog.accept()
            except (ValueError, LookupError, sqlite3.Error, OSError, OverflowError) as error:
                self.error(error)

        buttons.accepted.connect(save)
        layout.addWidget(buttons)
        if fields:
            fields[0][1].setFocus()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def refresh(self, *args):
        def load():
            report = self.db.daily_report(self.current_day())
            self._daily = report
            today = self.day.date() == QDate.currentDate()
            editable_day = self.day.date() <= QDate.currentDate() and not report["closed"]
            for action in self.today_actions:
                action.setEnabled(today)
            for action in self.day_actions:
                action.setEnabled(editable_day)
            self.date_notice.setText("Today" if today else "Future date: view only" if not editable_day and self.day.date() > QDate.currentDate() else "Past date: review before changes")
            self.dashboard_notice.setText(
                ("Day closed. The recorded cash close is shown below." if report["closed"] else
                 "Day open. Opening cash has not been set; set it explicitly, even if zero." if report["opening_source"] is None else
                 "Day open. Opening cash is set; review today's transactions before closing.")
                + (" Changes to an open past day require confirmation; new transactions use today." if not today else "")
            )
            self.opening_button.setEnabled(editable_day)
            self.close_button.setEnabled(editable_day and report["opening_source"] is not None)
            self.reopen_button.setEnabled(self.day.date() <= QDate.currentDate() and report["closed"])
            for key, widget in self.metrics.items():
                widget.setText("Not set" if key == "opening_cents" and report["opening_source"] is None else money(report[key]))
            self.daily_report_label.setText("\n".join((
                f"Date: {report['day']}",
                f"Opening cash: {money(report['opening_cents'])} ({report['opening_source'] or 'not set; using zero'})",
                f"Cash from previous orders: {money(report['previous_order_cash_cents'])}",
                f"Cash from new orders: {money(report['new_order_cash_cents'])}",
                f"Total cash receipts: {money(report['cash_receipts_cents'])}",
                f"Cash expenses: {money(report['expense_cents'])}",
                f"Expected cash close: {money(report['expected_cents'])}",
                f"Counted cash: {money(report['counted_cents'])}",
                f"Variance: {money(report['variance_cents'])}",
                f"Next-day float: {money(report['next_float_cents'])}",
                f"Non-operating drawer movement: {money(report['drawer_movement_cents'])}",
            )))
            self.gcash_day.setText(money(report["gcash_receipts_cents"]))
            receipts = self.db.list_payments(day=self.current_day(), method="gcash")
            fill_table(self.gcash_table, [(p["id"], (p["received_at"], p["order_id"], money(p["amount_cents"]))) for p in receipts])
            self.close_status.setText("This day is closed; the recorded count and next float are read-only." if report["closed"] else
                                      "Set opening cash explicitly before closing, even if the opening amount is zero." if report["opening_source"] is None else
                                      ("Enter the cash count for the selected date. Reopening a saved close requires explicit confirmation." if editable_day else "Future dates are read-only."))
            self._building_close = True
            self._float_edited = bool(report["closed"])
            counts = report["counts"] or {}
            for denomination, spin in self.counts.items():
                spin.setEnabled(editable_day)
                spin.setValue(counts.get(denomination, 0))
            self.next_float.setEnabled(editable_day)
            next_value = report["next_float_cents"]
            self.next_float.setText(f"{next_value // 100}.{next_value % 100:02d}" if next_value is not None else "0.00")
            self._building_close = False
            self.update_count()
            self._load_orders()
            self._load_expenses()
            self._load_month()
        self.run(load)

    def refresh_orders(self, *args):
        self.run(self._load_orders)

    def _load_orders(self):
        rows = self.db.search_orders(self.search.text().strip(), self.payment_filter.currentData(), self.claim_filter.currentData())
        fill_table(self.orders_table, [(o["id"], (
            o["reference"], o["customer_name"], o["created_at"], o["loads"], money(o["total_cents"]),
            money(o["paid_cents"]), money(o["balance_cents"]), o["payment_status"].capitalize(),
            "Claimed" if o["claimed"] else "Unclaimed",
        )) for o in rows])

    def _load_expenses(self):
        rows = self.db.list_expenses(day=self.current_day(), include_voided=True)
        fill_table(self.expenses_table, [(e["id"], (e["created_at"], e["label"], money(e["amount_cents"]),
                                                       "Voided" if e["voided"] else "Active", e["updated_at"])) for e in rows])

    def refresh_month(self, *args):
        self.run(self._load_month)

    def _load_month(self):
        report = self.db.monthly_report(self.current_month())
        self.monthly_report_label.setText("\n".join((
            f"Month: {report['month']}",
            f"Cash from previous orders: {money(report['previous_order_cash_cents'])}",
            f"Cash from new orders: {money(report['new_order_cash_cents'])}",
            f"Total cash receipts: {money(report['cash_receipts_cents'])}",
            f"Cash expenses: {money(report['expense_cents'])}",
            f"Net cash (receipts less expenses): {money(report['net_cash_cents'])}",
        )))
        self.gcash_month.setText(money(report["gcash_receipts_cents"]))

    def update_count(self, *args):
        if self._building_close:
            return
        total = sum(denomination * spin.value() * 100 for denomination, spin in self.counts.items())
        for denomination, spin in self.counts.items():
            self.count_totals[denomination].setText(money(denomination * spin.value() * 100))
        self.counted_label.setText(money(total))
        self.close_expected.setText(f"Expected cash: {money(self._daily['expected_cents'])}")
        self.close_variance.setText(f"Counted minus expected: {money(total - self._daily['expected_cents'])}")
        if not self._float_edited:
            self.next_float.setText(f"{total // 100}.{total % 100:02d}")
        self.update_movement()

    def float_edited(self, *args):
        self._float_edited = True

    def update_movement(self, *args):
        try:
            next_float = parse_money(self.next_float.text())
        except ValueError:
            self.close_movement.setText("Enter a valid next-day float to calculate the drawer movement.")
            return
        total = sum(denomination * spin.value() * 100 for denomination, spin in self.counts.items())
        movement = next_float - total
        if movement < 0:
            text = f"{money(-movement)} removed from the drawer"
        elif movement > 0:
            text = f"{money(movement)} added to the drawer"
        else:
            text = "No cash removed or added"
        self.close_movement.setText(text + " (non-operating movement, not an expense).")

    def set_opening(self):
        current = self._daily["opening_cents"]
        amount = money_input(f"{current // 100}.{current % 100:02d}")

        def save():
            cents = parse_money(amount.text())
            if not self.confirm("Confirm opening cash", f"Set opening cash for {self.current_day()} to {money(cents)}? This changes that day's expected cash close."):
                return False
            self.db.set_opening(self.current_day(), cents)

        self.form("Set opening cash", [("Opening cash (PHP)", amount)], save,
                  f"Physical cash in the drawer at the start of {self.current_day()}.", selected_day=True)

    def create_order(self):
        customer = QLineEdit()
        customer.setPlaceholderText("Customer name")
        loads = QSpinBox()
        loads.setRange(1, 1000000)
        total = money_input()
        created = []

        def save():
            name = customer.text().strip()
            if not name:
                raise ValueError("Enter a customer name.")
            order = self.db.create_order(name, loads.value(), parse_money(total.text(), positive=True))
            created.append(order)
            QMessageBox.information(self, "Order created", f"Order {order['reference']} was created for {order['customer_name']}.")

        self.form("New order", [("Customer", customer), ("Loads", loads), ("Total payable (PHP)", total)], save,
                  "An order reference and the current local date and time are assigned automatically.")
        if created and self.confirm("Initial payment", "The order has been created unpaid. Record an initial payment now? Choosing No leaves the order unpaid."):
            method, accepted = QInputDialog.getItem(self, "Initial payment", "Payment method", ["Cash", "GCash"], 0, False)
            if accepted:
                self.record_payment(method.lower(), created[0])

    def selected_order(self):
        order_id = selected_id(self.orders_table)
        if order_id is None:
            raise ValueError("Select an order first.")
        return self.db.get_order(order_id)

    def record_payment(self, method, initial_order=None):
        def open_dialog():
            self.require_today()
            order = self.db.get_order(initial_order["id"]) if initial_order else self.selected_order()
            if order["balance_cents"] <= 0:
                raise ValueError("This order has no remaining balance.")
            amount = money_input()
            title = "Cash" if method == "cash" else "GCash"

            def save():
                cents = parse_money(amount.text(), positive=True)
                if cents > order["balance_cents"]:
                    raise ValueError("Payment cannot exceed the remaining balance.")
                if not self.confirm(f"Confirm {title} receipt", f"Record {money(cents)} as {title} for order {order['reference']}? The receipt uses the current local date and time."):
                    return False
                self.db.add_payment(order["id"], cents, method)

            self.form(f"Record {title} payment", [("Amount received (PHP)", amount)], save,
                      f"{order['reference']} / {order['customer_name']}\nRemaining balance: {money(order['balance_cents'])}")

        self.run(open_dialog)

    def change_claim(self):
        def change():
            self.require_today()
            order = self.selected_order()
            claimed = not bool(order["claimed"])
            message = f"Mark order {order['reference']} as {'claimed' if claimed else 'unclaimed'}?"
            if claimed and order["balance_cents"] > 0:
                message += f"\n\nThis order still has an unpaid balance of {money(order['balance_cents'])}. Claiming does not record payment."
            if self.confirm("Confirm claim status", message):
                self.db.set_claimed(order["id"], claimed)
                self.refresh()
        self.run(change)

    def view_receipts(self):
        def show():
            order = self.selected_order()
            dialog = QDialog(self)
            dialog.setWindowTitle(f"Receipts / {order['reference']}")
            dialog.resize(700, 400)
            layout = QVBoxLayout(dialog)
            summary = label("", "sectionTitle")
            layout.addWidget(summary)
            layout.addWidget(label("Voiding a receipt changes its original day's totals and restores the order balance. A closed receipt day must first be reopened.", "muted", True))
            records = table(["Received", "Method", "Amount", "Status", "Voided at"])
            layout.addWidget(records)

            def load():
                current = self.db.get_order(order["id"])
                summary.setText(f"{current['customer_name']}  |  Balance: {money(current['balance_cents'])}")
                payments = [p for p in self.db.list_payments(include_voided=True) if p["order_id"] == order["id"]]
                fill_table(records, [(p["id"], (p["received_at"], p["method"].upper(), money(p["amount_cents"]),
                                                   "Voided" if p["voided"] else "Active", p["voided_at"] or "")) for p in payments])

            def void():
                def change():
                    payment_id = selected_id(records)
                    if payment_id is None:
                        raise ValueError("Select a receipt first.")
                    payment = next((p for p in self.db.list_payments(include_voided=True) if p["id"] == payment_id), None)
                    if payment is None:
                        raise LookupError("The selected receipt no longer exists.")
                    if payment["voided"]:
                        raise ValueError("This receipt is already voided.")
                    receipt_day = payment["received_at"][:10]
                    if receipt_day > QDate.currentDate().toString("yyyy-MM-dd"):
                        raise ValueError("A future receipt cannot be voided here.")
                    if self.confirm("Void receipt", f"Void the {payment['method'].upper()} receipt for {money(payment['amount_cents'])} on {receipt_day} for order {order['reference']}?\n\nThe original day's report will change and the order balance will increase. The original receipt remains in the audit record. Closed days must first be reopened."):
                        self.db.void_payment(payment_id)
                        load()
                        self.refresh()
                self.run(change)

            layout.addWidget(button("Void selected receipt", void, "danger"))
            close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            close.rejected.connect(dialog.reject)
            layout.addWidget(close)
            load()
            dialog.exec()
        self.run(show)

    def add_expense(self):
        description = QLineEdit()
        amount = money_input()

        def save():
            name = description.text().strip()
            if not name:
                raise ValueError("Enter an expense description.")
            cents = parse_money(amount.text(), positive=True)
            if not self.confirm("Confirm cash expense", f"Add the cash expense '{name}' for {money(cents)} today?"):
                return False
            self.db.add_expense(name, cents)

        self.form("Add cash expense", [("Description", description), ("Amount (PHP)", amount)], save)

    def selected_expense(self):
        expense_id = selected_id(self.expenses_table)
        if expense_id is None:
            raise ValueError("Select an expense first.")
        expenses = self.db.list_expenses(day=self.current_day(), include_voided=True)
        expense = next((item for item in expenses if item["id"] == expense_id), None)
        if expense is None:
            raise LookupError("The selected expense no longer exists.")
        if expense["voided"]:
            raise ValueError("This expense has already been voided.")
        return expense

    def correct_expense(self):
        def open_dialog():
            self.require_open_day()
            expense = self.selected_expense()
            description = QLineEdit(expense["label"])
            cents = expense["amount_cents"]
            amount = money_input(f"{cents // 100}.{cents % 100:02d}")

            def save():
                name = description.text().strip()
                if not name:
                    raise ValueError("Enter an expense description.")
                new_cents = parse_money(amount.text(), positive=True)
                if not self.confirm("Confirm correction", f"Change expense on {self.current_day()} from '{expense['label']}' ({money(cents)}) to '{name}' ({money(new_cents)})? That day's cash totals will be recalculated."):
                    return False
                self.db.correct_expense(expense["id"], name, new_cents)

            self.form("Correct cash expense", [("Description", description), ("Amount (PHP)", amount)], save,
                      f"Correcting an expense recorded on {self.current_day()}.", selected_day=True)
        self.run(open_dialog)

    def void_expense(self):
        def change():
            self.require_open_day()
            expense = self.selected_expense()
            if self.confirm("Void cash expense", f"Void '{expense['label']}' for {money(expense['amount_cents'])} on {self.current_day()}? This changes that day's cash totals; the voided record remains visible."):
                self.db.void_expense(expense["id"])
                self.refresh()
        self.run(change)

    def save_close(self):
        def save():
            self.require_open_day()
            counts = {denomination: spin.value() for denomination, spin in self.counts.items()}
            total = sum(denomination * count * 100 for denomination, count in counts.items())
            next_float = parse_money(self.next_float.text())
            expected = self._daily["expected_cents"]
            movement = next_float - total
            if self.confirm("Confirm cash close", f"Close {self.current_day()}?\n\nExpected: {money(expected)}\nCounted: {money(total)}\nVariance: {money(total - expected)}\nNext-day float: {money(next_float)}\nDrawer movement (added / removed): {money(movement)}\n\nReopening requires confirmation and is blocked if any later day is closed."):
                self.db.close_day(self.current_day(), counts, next_float)
                self.refresh()
        self.run(save)

    def reopen_day(self):
        def reopen():
            if self.day.date() > QDate.currentDate():
                raise ValueError("A future business day cannot be reopened.")
            day = self.current_day()
            if self.confirm("Reopen cash day", f"Reopen the cash close for {day}? The previous close and count remain in the audit history, but that day's totals can change.\n\nThe next day's opening remains unchanged until you close this day again. Reopening is not permitted if any later day is closed."):
                self.db.reopen_day(day)
                self.refresh()
        self.run(reopen)

    def view_close_history(self):
        def show():
            history = self.db.list_close_history(self.current_day())
            dialog = QDialog(self)
            dialog.setWindowTitle(f"Previous closes / {self.current_day()}")
            dialog.resize(850, 380)
            layout = QVBoxLayout(dialog)
            layout.addWidget(label("Reopened closes retain their original reconciliation and denomination counts.", "muted", True))
            records = table(["Closed at", "Reopened at", "Opening", "Expected", "Counted", "Variance", "Next float", "Counts (denomination x quantity)"])
            fill_table(records, [(entry["id"], (
                entry["closed_at"], entry["reopened_at"], money(entry["opening_cents"]), money(entry["expected_cents"]),
                money(entry["counted_cents"]), money(entry["variance_cents"]), money(entry["next_float_cents"]),
                ", ".join(f"{denomination} x {quantity}" for denomination, quantity in entry["counts"].items() if quantity) or "None",
            )) for entry in history])
            layout.addWidget(records)
            close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            close.rejected.connect(dialog.reject)
            layout.addWidget(close)
            dialog.exec()
        self.run(show)

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Back up database to a new file", "laundry-backup.sqlite3", "SQLite database (*.sqlite3);;All files (*)")
        if not path:
            return
        def save():
            if Path(path).exists():
                raise ValueError("Choose a new backup file. Existing files are never overwritten.")
            self.db.backup(path)
            QMessageBox.information(self, "Backup complete", f"Backup saved to:\n{path}")
        self.run(save)

    def export_csv(self):
        kind = self.export_kind.currentData()
        suffix = self.current_month() if kind == "monthly" else self.current_day()
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV to a new file", f"laundry-{kind}-{suffix}.csv", "CSV files (*.csv);;All files (*)")
        if not path:
            return
        def save():
            if Path(path).exists():
                raise ValueError("Choose a new export file. Existing files are never overwritten.")
            self.db.export_csv(kind, path, day=self.current_day() if kind in ("payments", "gcash", "expenses", "daily") else None,
                               month=self.current_month() if kind == "monthly" else None)
            QMessageBox.information(self, "Export complete", f"CSV saved to:\n{path}")
        self.run(save)
