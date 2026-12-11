# Sarawat main cash receipt rollout

- Production is opt-in on the exact final site and property. Configure a single
  enabled Cash Office terminal and one named user with only the Sarawat Main
  Cash Receiver role. Do not grant general finance, reception or till permissions.
- The final-site JSON key is `sarawat_main_cash_receiver` with `enabled: 1`,
  `property` set to the property document name, `terminal` set to the Cashier
  Terminal document name, and `user` set to the verified receiver user ID.
- Create the role with no Desk or DocType grants. Use a disabled terminal until
  setup is ready. No cash deposit, opening balance or accounting entry is part
  of configuration or smoke testing. For rollback, remove/disable the flag
  and hide the terminal from new drops after reconciling any cash in transit.
- Reception sends a named drop. The receiver opens `/sarawat_main_cash`, sets a
  private PIN if needed, and compares the transfer reference, source drawer and
  actual counted cash before receipt. The sender's drawer is not debited again.
- This records physical custody in Kamra. It does not create new revenue, an
  ERPNext payment voucher or an ERPNext account-to-account transfer.
