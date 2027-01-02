# Rag's Laundry

A single-computer Windows desktop app for laundry orders, payments, cash expenses, and cash-drawer reconciliation. It uses PySide6 and a local SQLite database; it does not need an account, cloud service, or internet connection for day-to-day use. It is not designed for sharing a database between computers.

## Setup From Source

Use 64-bit Windows and Python 3.12. The commands below are for PowerShell, run in the project directory. The first dependency installation needs internet access unless the required packages are already available in a local wheelhouse (see below).

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

The virtual environment does not need to be activated. For an offline installation, first download the packages on an internet-connected Windows computer with the same Python version and architecture, then transfer the resulting `wheelhouse` folder:

```powershell
py -3.12 -m pip download --only-binary=:all: --dest wheelhouse -r requirements-build.txt
```

On the offline computer, after creating the virtual environment, install from the transferred folder:

```powershell
.\.venv\Scripts\python.exe -m pip install --no-index --find-links=wheelhouse -r requirements-build.txt
```

This includes both runtime and build dependencies. Building or running the app does not itself require internet access once dependencies are installed.

## Windows Executable

Build on Windows with the same architecture as the target computer. If the build dependencies were not already installed from the offline wheelhouse, install them into the virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
```

Then run PyInstaller from the project directory:

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean LaundryCashFlow.spec
```

Run `dist\RagsLaundry\RagsLaundry.exe`. This is a windowed, one-directory build: distribute the entire `dist\RagsLaundry` folder, not the `.exe` alone. The target computer does not need Python or PySide6 installed. The generated application is unsigned, so Windows security prompts may appear. Build and smoke-test the packaged app on Windows before distributing it. `build\` and `dist\` are generated files and may be removed or rebuilt without deleting the database.

## Daily Operation

1. Set the opening cash for the first business day, including an explicit zero if the drawer is empty. For subsequent days, use the float selected at the previous close.
2. Create an order with the customer's name, load count, and total payable. Use its reference to distinguish customers with the same name. Record each partial or full payment using the actual method, cash or GCash. Claiming an order and paying it are separate actions; review any unpaid-claim warning.
3. Record cash expenses with a label and amount. Use the correction or void controls when necessary rather than silently changing history.
4. Review the selected day: cash receipts are grouped by whether the order was created before or on that day. Payments count on their receipt date, not the order or claim date. Unpaid balances are not cash received. GCash receipts are shown separately and are not cash in the drawer or part of cash totals. Expenses in this workflow are cash only.
5. At closing, count the physical cash by denomination and enter the counts. Expected cash is opening cash plus cash receipts minus cash expenses; variance is counted cash minus expected cash. Choose the next day's opening float. The difference between counted cash and the float is cash removed from or added to the drawer, not a business expense. Monthly reports use actual transaction dates.

Check payment amounts and methods before recording them. An incorrect receipt can be voided with confirmation; the original receipt remains in the audit history, the order balance is restored, and reports are recalculated. The receipt day must be open before its payment can be voided.

Review entries before closing. To correct a closed day, confirm the reopen action; reopening is allowed only if no later day is closed. The previous close is retained in the audit history, and the next day's opening stays unchanged until the reopened day is closed again. Review downstream reports and the next opening when reclosing. If the next day's opening was already set to a conflicting amount, resolve the conflict before closing; it will not be silently overwritten.

The denomination counter covers whole-peso denominations from PHP 1 to PHP 1,000, not centavo coins; amounts with centavos may therefore leave a variance that the counter cannot represent.

The app uses the computer's local date and time for new transactions. Check that the Windows clock and time zone are correct. Viewing a past day or month does not backdate a new transaction.

## Database, Backup, And Restore

The app is branded Rag's Laundry. Its internal storage identity remains `Laundry Cashflow` so upgrades keep using the existing database. The database is stored per Windows user in Qt's application-local data location, normally:

```text
%LOCALAPPDATA%\Laundry Cashflow\Laundry Cashflow\laundry.sqlite3
```

Paste `%LOCALAPPDATA%\Laundry Cashflow\Laundry Cashflow` into File Explorer's address bar to open the folder. The location is independent of the source directory and executable, so replacing the program does not itself back up or remove the database. Store backups somewhere separate from the computer and protect them: they contain customer and financial information.

On first launch, confirm creation of a new database. If you expected existing records but are asked to create one, cancel and locate the original data or a backup instead.

Use **Reports & data > Back up database** to write a new backup file; choose a new filename because an existing destination is not overwritten. Make backups regularly and before upgrades or restoring data. Do not copy the database file while the app is running: SQLite may have additional active journal files. CSV exports are useful for reports or spreadsheets but are not complete database backups and cannot restore the application. Exports also require a new destination filename. Daily and monthly cash report CSVs exclude GCash; export GCash receipts separately for the selected day.

To restore a backup:

1. Close all instances of the app. Restoring replaces current data with the backup, so transactions made since that backup will not be present.
2. Locate the data folder above. Move the innermost `Laundry Cashflow` application data folder to a safe location as a precaution; this keeps the original database and any SQLite journal files together. Do not delete it until the restore has been verified.
3. Re-create the original application data folder and copy the backup file into it as `laundry.sqlite3`. Do not copy old `-wal`, `-shm`, or journal files into the restored folder.
4. Start the app and check that the expected orders, payments, and reports are present. If a database error appears or data is missing, stop and preserve both the original folder and backup for investigation rather than creating a new database over them.

## Tests And Checks

Run the automated tests from the project directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

On Windows, also smoke-test both the source app and packaged executable: create an order, enter partial cash and GCash payments, add and correct an expense, close and reopen a day with a chosen next opening float, void a receipt on an open day, review daily and monthly totals, export cash and GCash CSVs separately, and verify a backup and restore. Check that controls remain usable at a smaller window size. Use disposable test data or a separate Windows user so that the exercise does not alter real shop records.
