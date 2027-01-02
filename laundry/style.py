"""Application-wide visual styling for the desktop interface."""

STYLESHEET = """
QWidget { color: #172b3a; font-family: 'Segoe UI', sans-serif; font-size: 14px; }
QMainWindow, QWidget#main { background: #f2f6f7; }
QDialog, QMessageBox, QMenu { background-color: #f2f6f7; color: #172b3a; }
QMessageBox QLabel { color: #172b3a; }
QWidget#sidebar { background: #153e48; }
QLabel#brand { color: #ffffff; font-size: 21px; font-weight: 700; }
QLabel#brandSub { color: #b7d3d4; font-size: 12px; }
QPushButton#nav { background: transparent; color: #d8e9e9; border: 0; border-radius: 8px; padding: 12px 14px; text-align: left; font-weight: 600; }
QPushButton#nav:hover { background: #245560; }
QPushButton#nav:checked { background: #ffffff; color: #153e48; }
QLabel#pageTitle { font-size: 26px; font-weight: 700; color: #153e48; }
QLabel#sectionTitle { font-size: 17px; font-weight: 700; color: #183f48; }
QLabel#muted { color: #607783; }
QLabel#notice { background: #fff4d6; color: #734d0a; border-radius: 7px; padding: 9px; }
QFrame#card { background: #ffffff; border: 1px solid #dce7e8; border-radius: 10px; }
QLabel#metricLabel { color: #5a727a; font-size: 12px; font-weight: 600; }
QLabel#metricValue { color: #153e48; font-size: 22px; font-weight: 700; }
QPushButton { background: #ffffff; color: #214852; border: 1px solid #b8cccf; border-radius: 7px; padding: 8px 13px; font-weight: 600; min-height: 20px; }
QPushButton:hover { background: #ebf5f3; border-color: #5c9c96; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus, QTableWidget:focus { border: 2px solid #268b80; }
QPushButton:disabled { color: #91a1a3; background: #e9eeee; border-color: #dce5e5; }
QPushButton#primary { background: #087f73; border-color: #087f73; color: white; }
QPushButton#primary:hover { background: #066b62; }
QPushButton#primary:disabled { background: #b8cccc; border-color: #b8cccc; color: #f3f7f7; }
QPushButton#danger { color: #9b3838; border-color: #dbbaba; }
QLineEdit, QComboBox, QDateEdit, QSpinBox { background: white; border: 1px solid #bbced1; border-radius: 6px; padding: 7px; min-height: 20px; selection-background-color: #087f73; }
QComboBox QAbstractItemView { background-color: #ffffff; color: #172b3a; selection-background-color: #d6efea; selection-color: #123b40; }
QCalendarWidget QWidget { background-color: #ffffff; color: #172b3a; }
QCalendarWidget QWidget#qt_calendar_navigationbar { background-color: #edf4f3; }
QCalendarWidget QToolButton { background-color: transparent; color: #172b3a; }
QTableWidget { background: white; border: 1px solid #dce7e8; border-radius: 7px; gridline-color: #edf2f2; alternate-background-color: #f7faf9; selection-background-color: #d6efea; selection-color: #123b40; }
QHeaderView::section { background: #edf4f3; color: #45616a; border: 0; border-bottom: 1px solid #dce7e8; padding: 9px; font-weight: 600; }
QScrollArea { border: 0; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QToolTip { background: #153e48; color: white; border: none; padding: 5px; }
"""
