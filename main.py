"""Launch Rag's Laundry, an offline laundry shop desktop application."""

import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QStandardPaths
from PySide6.QtWidgets import QApplication, QMessageBox

from laundry.db import LaundryDB
from laundry.style import STYLESHEET
from laundry.ui import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLESHEET)
    QCoreApplication.setOrganizationName("Laundry Cashflow")
    QCoreApplication.setApplicationName("Laundry Cashflow")
    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    if not location:
        QMessageBox.critical(None, "Storage unavailable", "The application could not locate a user data directory. No database was created.")
        return 1
    path = Path(location) / "laundry.sqlite3"
    create = not path.exists()
    if create:
        answer = QMessageBox.question(
            None,
            "Create a local database?",
            f"No database was found at:\n\n{path}\n\nCreate a new, empty database here? "
            "If you expected existing records, choose No and locate your database or backup first.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return 0
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = LaundryDB(path, create=create)
    except Exception as error:
        QMessageBox.critical(None, "Database unavailable", f"Could not open the database at:\n{path}\n\n{error}\n\nNo existing database was replaced.")
        return 1
    window = MainWindow(db, path)
    window.show()
    try:
        return app.exec()
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
