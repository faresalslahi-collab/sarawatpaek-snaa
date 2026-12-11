# Sarawat UAT: receive cash drops to the main safe

Isolated UAT candidate. No migration creates or assigns a role, and the
feature is hard-disabled outside sarawatpark-test.nvi.frappe.cloud.
It does not provide general cashier, accounts, booking or selling access.

For hosted UAT, an administrator must:
1. Identify the exact enabled Cash Office terminal for the synthetic
   Sarawat Park UAT property. Do not reuse a production tenant or account.
2. Create the role **Sarawat Main Cash Receiver** with Desk Access unchecked and no DocType grants; assign it only to the dedicated synthetic login. Ensure that the account
   has no Front Desk, Finance, agent or other broad roles. Do not grant the general cashier PIN permission.
   For users with a previously enrolled PIN, keep it unchanged.
3. Add these three site-only configuration values:
   - sarawat_cash_receiver_uat_property: Sarawat Park UAT
   - sarawat_cash_receiver_uat_terminal: exact Cashier Terminal document name
   - sarawat_cash_receiver_uat_user: exact synthetic Frappe user ID
4. Open /sarawat_main_cash as the dedicated receiver. The page enrolls a
   personal PIN on first use or after administrator reset. Otherwise it lists only pending
   cash drops sent by another user to the configured safe. Input only cash
   actually counted and the receiver's PIN in that screen.
5. Verify wrong destination, identity, PIN and amount fail closed, successful
   receipt records one cash transfer and shifts its pending status to
   Received, and parallel/duplicate receipt cannot add it twice. Confirm
   safe and source reconciliation and confirm no duplicate ERPNext entries.
   No separate accounting document or generic receipt is created by this code.

The isolated unit tests do not replace a hosted two-request lock check,
checking accounting reconciliation or a browser acceptance test.
