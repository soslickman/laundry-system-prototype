"""Offscreen smoke tests using real widgets and a disposable SQLite database."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
)

from laundry.db import LaundryDB
from laundry.ui import MainWindow, fill_table, table


class UISmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.path = Path(self.tempdir.name) / "test.sqlite3"
        self.db = LaundryDB(self.path, create=True)
        self.addCleanup(self.db.close)

        self.questions = self._patch_message("question", QMessageBox.StandardButton.Yes)
        self.confirm_answer = QMessageBox.StandardButton.Yes
        self.questions.side_effect = lambda parent, title, *args: (
            QMessageBox.StandardButton.No if title == "Initial payment" else self.confirm_answer
        )
        self.information = self._patch_message("information", QMessageBox.StandardButton.Ok)
        self.warnings = self._patch_message("warning", QMessageBox.StandardButton.Ok)
        self.critical = self._patch_message("critical", QMessageBox.StandardButton.Ok)
        input_patch = patch.object(QInputDialog, "getItem", return_value=("", False))
        self.input_dialog = input_patch.start()
        self.addCleanup(input_patch.stop)
        file_patch = patch.object(QFileDialog, "getSaveFileName", return_value=("", ""))
        self.file_dialog = file_patch.start()
        self.addCleanup(file_patch.stop)
        self.dialog_calls = []
        self.dialog_handler = None

        def intercept_dialog(dialog):
            self.dialog_calls.append(dialog.windowTitle())
            if self.dialog_handler is not None:
                return self.dialog_handler(dialog)
            return QDialog.DialogCode.Rejected

        dialog_patch = patch.object(QDialog, "exec", new=intercept_dialog)
        dialog_patch.start()
        self.addCleanup(dialog_patch.stop)

        self.window = MainWindow(self.db, self.path)
        self.addCleanup(self.close_window)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.warnings.assert_not_called()
        self.critical.assert_not_called()
        self.input_dialog.assert_not_called()
        self.file_dialog.assert_not_called()

    def _patch_message(self, name, result):
        patcher = patch.object(QMessageBox, name, return_value=result)
        mocked = patcher.start()
        self.addCleanup(patcher.stop)
        return mocked

    def close_window(self):
        self.window.close()
        self.app.processEvents()

    def click(self, text):
        buttons = [button for button in self.window.findChildren(QPushButton) if button.text() == text]
        self.assertEqual(len(buttons), 1, f"Expected one button named {text!r}")
        self.assertTrue(buttons[0].isEnabled(), f"Button {text!r} is disabled")
        buttons[0].click()
        self.app.processEvents()

    def submit_form(self, button_text, title, values):
        errors = []
        submitted = []

        def fill_and_save(dialog):
            try:
                self.assertEqual(dialog.windowTitle(), title)
                form = dialog.findChild(QFormLayout)
                self.assertIsNotNone(form)
                fields = {
                    form.itemAt(row, QFormLayout.ItemRole.LabelRole).widget().text():
                    form.itemAt(row, QFormLayout.ItemRole.FieldRole).widget()
                    for row in range(form.rowCount())
                }
                for name, value in values.items():
                    field = fields[name]
                    if isinstance(field, QLineEdit):
                        field.setText(value)
                    elif isinstance(field, QSpinBox):
                        field.setValue(value)
                    else:
                        self.fail(f"Unexpected form field type for {name}: {type(field)}")
                buttons = dialog.findChild(QDialogButtonBox)
                self.assertIsNotNone(buttons)
                buttons.button(QDialogButtonBox.StandardButton.Save).click()
                submitted.append(dialog.result())
                return dialog.result()
            except Exception as error:
                errors.append(error)
                return QDialog.DialogCode.Rejected

        self.dialog_calls.clear()
        self.dialog_handler = fill_and_save
        try:
            self.click(button_text)
        finally:
            self.dialog_handler = None
        if errors:
            raise errors[0]
        self.assertEqual(self.dialog_calls, [title])
        self.assertEqual(submitted, [QDialog.DialogCode.Accepted])

    def test_window_navigation_and_resize(self):
        self.assertTrue(self.window.isVisible())
        self.assertEqual(self.window.windowTitle(), "Rag's Laundry")
        self.assertEqual(self.window.findChild(QLabel, "brand").text(), "Rag's Laundry")
        for width, height in ((1250, 800), (680, 480)):
            self.window.resize(width, height)
            self.app.processEvents()
            self.assertEqual((self.window.width(), self.window.height()), (width, height))
            for index, name in enumerate(("Dashboard", "Orders", "Expenses", "Cash close", "GCash", "Reports & data")):
                with self.subTest(size=(width, height), page=name):
                    self.click(name)
                    self.assertEqual(self.window.stack.currentIndex(), index)
                    self.assertTrue(self.window.stack.currentWidget().isVisible())
                    self.assertTrue(self.window.stack.currentWidget().widgetResizable())
        self.assertEqual(self.dialog_calls, [])

    def test_table_columns_are_draggable_and_survive_refresh(self):
        grid = table(["Customer", "Amount"])
        self.addCleanup(grid.close)
        grid.resize(240, 240)
        fill_table(grid, [(1, ("Customer", "PHP 1,000,000.00"))])
        grid.show()
        self.app.processEvents()
        header = grid.horizontalHeader()
        self.assertEqual(header.sectionResizeMode(0), QHeaderView.ResizeMode.Interactive)
        before = header.sectionSize(0)
        edge = QPoint(header.sectionViewportPosition(0) + before - 1, header.height() // 2)
        QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=edge)
        QTest.mouseMove(header.viewport(), edge + QPoint(50, 0))
        QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=edge + QPoint(50, 0))
        self.app.processEvents()
        resized = header.sectionSize(0)
        self.assertGreater(resized, before)
        fill_table(grid, [(1, ("Customer", "PHP 1,000,000.00"))])
        self.assertEqual(header.sectionSize(0), resized)
        self.assertGreater(grid.horizontalScrollBar().maximum(), 0)

    def test_dialog_and_dropdown_contrast_with_dark_system_palette(self):
        original = self.app.palette()
        dark = QPalette(original)
        for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Base):
            dark.setColor(role, QColor("#121212"))
        for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text):
            dark.setColor(role, QColor("#ffffff"))
        self.app.setPalette(dark)
        try:
            dialog = QDialog(self.window)
            caption = QLabel("Payment amount", dialog)
            choice = QComboBox(dialog)
            choice.addItems(["Cash", "GCash"])
            message = QMessageBox(self.window)
            message.setText("Confirm payment")
            dialog.show()
            message.show()
            choice.showPopup()
            self.app.processEvents()
            self.assertEqual(dialog.palette().color(QPalette.ColorRole.Window).name(), "#f2f6f7")
            self.assertEqual(caption.palette().color(QPalette.ColorRole.WindowText).name(), "#172b3a")
            self.assertEqual(message.palette().color(QPalette.ColorRole.Window).name(), "#f2f6f7")
            self.assertEqual(choice.view().palette().color(QPalette.ColorRole.Base).name(), "#ffffff")
            self.assertEqual(choice.view().palette().color(QPalette.ColorRole.Text).name(), "#172b3a")
        finally:
            choice.hidePopup()
            dialog.close()
            message.close()
            self.app.setPalette(original)

    def test_order_payments_expense_and_cash_close(self):
        self.submit_form("Set opening cash", "Set opening cash", {"Opening cash (PHP)": "100.00"})
        self.click("Orders")
        self.submit_form("New order", "New order", {
            "Customer": "Smoke Test Customer", "Loads": 2, "Total payable (PHP)": "1000.00",
        })
        self.assertEqual(self.window.orders_table.rowCount(), 1)
        self.window.search.setText("Smoke Test")
        self.app.processEvents()
        self.assertEqual(self.window.orders_table.rowCount(), 1)
        self.assertEqual(self.window.orders_table.item(0, 1).text(), "Smoke Test Customer")
        self.window.orders_table.selectRow(0)
        self.submit_form("Cash payment", "Record Cash payment", {"Amount received (PHP)": "300.00"})
        self.window.orders_table.selectRow(0)
        self.submit_form("GCash payment", "Record GCash payment", {"Amount received (PHP)": "200.00"})

        orders = self.db.search_orders("Smoke Test Customer")
        self.assertEqual(len(orders), 1)
        self.assertEqual((orders[0]["paid_cents"], orders[0]["balance_cents"]), (50000, 50000))
        self.assertEqual(orders[0]["payment_status"], "partial")
        self.click("Expenses")
        self.submit_form("Add expense", "Add cash expense", {"Description": "Detergent", "Amount (PHP)": "50.00"})
        self.assertEqual(self.window.expenses_table.rowCount(), 1)

        self.click("GCash")
        self.assertEqual(self.window.gcash_table.rowCount(), 1)
        self.assertEqual(self.window.gcash_day.text(), "PHP 200.00")
        self.click("Dashboard")
        self.assertEqual(self.window.metrics["cash_receipts_cents"].text(), "PHP 300.00")
        self.assertEqual(self.window.metrics["expected_cents"].text(), "PHP 350.00")

        self.click("Cash close")
        self.window.counts[100].setValue(3)
        self.window.counts[50].setValue(1)
        self.assertEqual(self.window.counted_label.text(), "PHP 350.00")
        self.assertEqual(self.window.next_float.text(), "350.00")
        self.window.next_float.setText("200.00")
        today = QDate.currentDate().toString("yyyy-MM-dd")
        tomorrow = QDate.currentDate().addDays(1).toString("yyyy-MM-dd")
        self.confirm_answer = QMessageBox.StandardButton.No
        self.click("Save cash close")
        self.assertFalse(self.db.daily_report(today)["closed"])
        self.assertIsNone(self.db.daily_report(tomorrow)["opening_source"])
        self.confirm_answer = QMessageBox.StandardButton.Yes
        self.click("Save cash close")
        report = self.db.daily_report(today)
        self.assertTrue(report["closed"])
        self.assertEqual((report["counted_cents"], report["variance_cents"]), (35000, 0))
        self.assertEqual(self.db.daily_report(tomorrow)["opening_cents"], 20000)
        self.assertFalse(self.window.close_button.isEnabled())
        self.assertGreaterEqual(self.questions.call_count, 5)

        self.confirm_answer = QMessageBox.StandardButton.No
        self.click("Reopen cash day")
        self.assertTrue(self.db.daily_report(today)["closed"])
        self.confirm_answer = QMessageBox.StandardButton.Yes
        self.click("Reopen cash day")
        self.assertFalse(self.db.daily_report(today)["closed"])
        self.assertEqual(self.db.daily_report(tomorrow)["opening_cents"], 20000)
        self.assertEqual(len(self.db.list_close_history(today)), 1)

        self.click("Orders")
        self.window.orders_table.selectRow(0)
        errors = []

        def void_gcash(dialog):
            try:
                records = dialog.findChild(QTableWidget)
                self.assertIsNotNone(records)
                rows = [row for row in range(records.rowCount()) if records.item(row, 1).text() == "GCASH"]
                self.assertEqual(len(rows), 1)
                records.selectRow(rows[0])
                buttons = [button for button in dialog.findChildren(QPushButton) if button.text() == "Void selected receipt"]
                self.assertEqual(len(buttons), 1)
                buttons[0].click()
                dialog.reject()
                return dialog.result()
            except Exception as error:
                errors.append(error)
                return QDialog.DialogCode.Rejected

        self.dialog_calls.clear()
        self.dialog_handler = void_gcash
        try:
            self.click("View receipts")
        finally:
            self.dialog_handler = None
        if errors:
            raise errors[0]
        self.assertEqual(self.dialog_calls, [f"Receipts / {orders[0]['reference']}"])
        order = self.db.get_order(orders[0]["id"])
        self.assertEqual((order["paid_cents"], order["balance_cents"]), (30000, 70000))
        self.assertEqual(self.db.daily_report(today)["gcash_receipts_cents"], 0)
        self.assertEqual(self.db.daily_report(today)["cash_receipts_cents"], 30000)
        self.assertEqual(len([p for p in self.db.list_payments(include_voided=True) if p["voided"]]), 1)

    def test_selected_date_permissions(self):
        self.window.day.setDate(QDate.currentDate().addDays(-1))
        self.app.processEvents()
        self.assertTrue(all(not action.isEnabled() for action in self.window.today_actions))
        self.assertTrue(self.window.opening_button.isEnabled())
        self.assertTrue(self.window.next_float.isEnabled())
        self.window.day.setDate(QDate.currentDate().addDays(1))
        self.app.processEvents()
        self.assertTrue(all(not action.isEnabled() for action in self.window.today_actions))
        self.assertFalse(self.window.opening_button.isEnabled())
        self.assertFalse(self.window.next_float.isEnabled())
        self.assertTrue(all(not count.isEnabled() for count in self.window.counts.values()))
        self.assertEqual(self.dialog_calls, [])

    def test_new_order_optional_initial_payment(self):
        self.click("Orders")
        today = QDate.currentDate().toString("yyyy-MM-dd")
        cash_total = gcash_total = 0
        cases = (
            ("Cash Customer", "Cash", "175.25", "pay"),
            ("GCash Customer", "GCash", "125.75", "pay"),
            ("Declined Customer", None, None, "decline"),
            ("Canceled Method", None, None, "cancel_method"),
            ("Canceled Amount", "Cash", None, "cancel_amount"),
        )

        for customer, method, amount, action in cases:
            with self.subTest(action=action, method=method):
                errors = []

                def answer_question(parent, title, *args):
                    if title == "Initial payment" and action == "decline":
                        return QMessageBox.StandardButton.No
                    return QMessageBox.StandardButton.Yes

                def handle_dialog(dialog):
                    try:
                        title = dialog.windowTitle()
                        form = dialog.findChild(QFormLayout)
                        self.assertIsNotNone(form)
                        fields = {
                            form.itemAt(row, QFormLayout.ItemRole.LabelRole).widget().text():
                            form.itemAt(row, QFormLayout.ItemRole.FieldRole).widget()
                            for row in range(form.rowCount())
                        }
                        if title == "New order":
                            fields["Customer"].setText(customer)
                            fields["Loads"].setValue(1)
                            fields["Total payable (PHP)"].setText("500.00")
                        else:
                            self.assertEqual(title, f"Record {method} payment")
                            if action == "cancel_amount":
                                dialog.reject()
                                return dialog.result()
                            fields["Amount received (PHP)"].setText(amount)
                        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
                        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
                        return dialog.result()
                    except Exception as error:
                        errors.append(error)
                        return QDialog.DialogCode.Rejected

                self.questions.reset_mock()
                self.questions.side_effect = answer_question
                self.input_dialog.return_value = (method or "", action != "cancel_method")
                self.dialog_calls.clear()
                self.dialog_handler = handle_dialog
                try:
                    self.click("New order")
                    if errors:
                        raise errors[0]
                    expected_dialogs = ["New order"]
                    if action in ("pay", "cancel_amount"):
                        expected_dialogs.append(f"Record {method} payment")
                    self.assertEqual(self.dialog_calls, expected_dialogs)
                    if action == "decline":
                        self.input_dialog.assert_not_called()
                    else:
                        self.input_dialog.assert_called_once()
                        self.assertEqual(self.input_dialog.call_args.args[3], ["Cash", "GCash"])
                    initial_prompt = [call for call in self.questions.call_args_list if call.args[1] == "Initial payment"]
                    self.assertEqual(len(initial_prompt), 1)
                    self.assertIn("unpaid", initial_prompt[0].args[2].lower())

                    orders = self.db.search_orders(customer)
                    self.assertEqual(len(orders), 1)
                    order = orders[0]
                    paid = {"Cash": 17525, "GCash": 12575}.get(method, 0) if action == "pay" else 0
                    self.assertEqual((order["paid_cents"], order["balance_cents"]), (paid, 50000 - paid))
                    self.assertEqual(order["payment_status"], "partial" if paid else "unpaid")
                    receipts = [payment for payment in self.db.list_payments(day=today) if payment["order_id"] == order["id"]]
                    if paid:
                        self.assertEqual([(p["method"], p["amount_cents"]) for p in receipts], [(method.lower(), paid)])
                    else:
                        self.assertEqual(receipts, [])
                    rows = [row for row in range(self.window.orders_table.rowCount())
                            if self.window.orders_table.item(row, 1).text() == customer]
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(self.window.orders_table.item(rows[0], 7).text(), "Partial" if paid else "Unpaid")
                    if method == "Cash":
                        cash_total += paid
                    elif method == "GCash":
                        gcash_total += paid
                    report = self.db.daily_report(today)
                    self.assertEqual(report["cash_receipts_cents"], cash_total)
                    self.assertEqual(report["new_order_cash_cents"], cash_total)
                    self.assertEqual(report["gcash_receipts_cents"], gcash_total)
                    self.assertEqual(report["expected_cents"], cash_total)
                finally:
                    self.dialog_handler = None
                    self.input_dialog.reset_mock()


if __name__ == "__main__":
    unittest.main()
