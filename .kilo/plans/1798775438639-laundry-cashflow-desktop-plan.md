# Laundry Cash-Flow Desktop App Plan

## Goal and Constraints

Build a beginner-friendly, offline desktop application for a laundry shop. The repository currently contains no application source or setup files, so implementation starts from an empty project. Target a Windows desktop app using Python, PySide6 for a responsive modern UI, and a local SQLite database. No cloud account, internet connection, or multi-device synchronization is required. Package the finished app as a Windows executable.

## Confirmed Behavior

- Creating an order captures customer name, load count, total payable amount, and the machine-local date/time automatically. Give each order a short unique reference so same-name customers are distinguishable.
- Search orders by customer name/reference. Show order date, loads, total, amount paid, remaining balance, and claimed status. Payment and claim status are independent; warn if an unpaid order is marked claimed rather than silently changing its payment status.
- Support partial payments. Record each receipt with its actual date/time and method. An order is paid when its remaining balance reaches zero.
- Cash reporting is based on cash received that day, not service or claim date. Classify cash received for orders created before that business day as previous-order receipts; cash received for orders created that day as new-order receipts. A payment on an old order is counted on its receipt date.
- GCash receipts have a dedicated flow and are excluded from cash daily/monthly totals, cash drawer opening/closing amounts, and denomination counting. GCash has no expenses in this workflow.
- Expenses are cash-only, with a label and amount.
- The owner controls the next day's opening cash float. At close, count physical cash by denomination, compare actual counted cash with expected cash, then enter the amount to leave for the next opening. Prefill from the counted amount for convenience, allow editing, and use the owner's selected amount as the next opening. Show any amount removed/retained as a non-operating cash movement, not as a business expense.
- Denomination counter options: 1000, 500, 200, 100, 50, 20, 10, 5, and 1.
- Use the machine-local calendar date for automatic order/payment/expense timestamps; allow prior days and months to be viewed without changing historical transaction dates.

## Implementation Tasks

1. Establish the Python desktop project structure, dependency/setup instructions, and Windows packaging configuration. Keep the UI, business rules, and database access separated enough to test cash calculations without launching the UI.
2. Create a versioned local SQLite schema for orders, payment receipts, cash expenses, daily opening/closing records, denomination counts, and owner-selected next-day opening floats. Store money as integer cents to avoid floating-point rounding. Use database transactions for coupled updates and validate positive loads, amounts, and payments that do not exceed the outstanding balance.
3. Implement the core workflows:
   - Dashboard for the selected day with opening cash, previous-order cash receipts, new-order cash receipts, cash expenses, expected closing cash, counted closing cash, and variance.
   - Fast order entry and searchable order lookup with unpaid/partial/paid and claimed/unclaimed filters.
   - Record cash or GCash payments against an order; update remaining balance and the corresponding cash or separate GCash receipt flow.
   - Add, correct, or void a cash expense with confirmation; keep totals consistent after corrections.
   - Close-day denomination counter with automatic total and reconciliation; save the owner's chosen next-day opening float.
   - Daily and monthly reports based on transaction/payment dates. Keep GCash receipts in a separate report/flow and never add them to cash totals.
4. Build a clear, low-friction responsive desktop interface: persistent navigation for Dashboard, Orders, Expenses, and Reports; prominent primary actions; readable status labels; large form controls; keyboard-friendly search/entry; confirmation for voiding financial records; and layouts that remain usable when resized to smaller desktop resolutions.
5. Add local database backup and CSV export for order, payment, expense, and report data. Handle first launch, missing/corrupt database errors, and database upgrades without silently discarding user data.

## Calculation Rules

- `expected_cash_close = opening_cash + cash_receipts_today - cash_expenses_today`.
- `cash_receipts_today` includes only cash payments actually received on the selected day, split by whether the order was created before or on that day. GCash receipts are excluded.
- `cash_variance = counted_cash_close - expected_cash_close`.
- The next day's `opening_cash` is the owner's selected float, not automatically the prior expected close or counted close. Any difference from counted cash is shown as a non-operating amount taken out of or added to the drawer.
- Monthly cash totals aggregate cash receipts and expenses by their actual dates. Unpaid order value is not income. Claiming an order does not affect cash flow.

## Validation

- Unit-test calculations for prior-order and same-day cash payments, partial and later payments, unpaid orders, expenses, denomination totals, cash variance, and owner-selected next opening floats.
- Verify GCash payments update the dedicated GCash flow but never affect cash opening, cash receipts, expenses, closing cash, or monthly cash totals.
- Verify claim changes do not alter payment balances or cash reports; same-name orders remain individually identifiable.
- Test daily-to-monthly date boundaries, viewing past dates, database persistence after restart, backup/export, and correction/void recalculation.
- Run the application on Windows and manually smoke-test key flows at a typical desktop size and a smaller resized window. Validate that controls remain reachable and totals legible.

## Explicitly Out of Scope

Cloud services or synchronization, multi-computer/shared-database operation, inventory, payroll, taxes/invoicing, and GCash expenses or wallet-balance reconciliation.
