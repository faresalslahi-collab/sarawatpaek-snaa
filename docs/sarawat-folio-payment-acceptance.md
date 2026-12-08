# Sarawat folio and payment requirements

- Internal folio: list base room price, reception discount, approved manager discount, additional service charges, net total, paid by method and remaining due or guest credit.
- Pending manager requests must be distinguished from approved discounts and must not reduce totals before approval.
- Hide separate advance display on the guest bill; count genuine applied advances once in paid totals. Preserve advance ledger, original receipts and booking deposit workflows.
- Show Cash, Kuraimi, One Cash and Jib in quick booking, booking and additional payment screens. Verify existing configured payment modes and ERP account mappings; do not invent account identifiers.
- Electronic payments require a verified transaction reference, prevent duplicate posting and route to the mapped bank/wallet account, never physical till cash. Show collection by method in cashier and owner reports.
- Keep existing guest print design unless needed to simplify totals and remove redundant advance/security display. Test mixed payments, pending/approved allowances, refunds and shift closure on isolated site before deployment.
- These are acceptance requirements, not implemented or verified behavior.

## Owner-confirmed immediate payment posting

Reception records each confirmed receipt once in Kamra; immediately post to its configured ERPNext cash/bank/wallet account. Cash goes to the employee till; Kuraimi, One Cash and Jib go to their respective verified mappings. Preserve employee, shift, business date, booking, receipt and electronic reference. Mixed tenders must retain individual allocations. Daily and shift reports show gross receipts, refunds and net by method and employee, separately from physical cash count and recognized revenue. Failed postings must be visible and safely retryable without duplication. Verify against actual ERPNext ledger in staging before release.
