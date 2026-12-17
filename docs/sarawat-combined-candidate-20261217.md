# Sarawat finance combined candidate — not deployable yet

Official clean destination: sarawatpark-official.nvi.frappe.cloud. Owner approved the destination, not live operation. This branch consolidates the previous official candidate 8f9f7e5be7eb7abb56ba9d85f35cd6404267ecfd and the recovered UAT source 9ec4198e70f5f27851b2a355974002dd6ae87399; it preserves both histories. No site update or billing action performed.

Local checks: Python syntax for six merged modules; isolated interim release gate checks. Not full Frappe/ERPNext tests. Frontend source is changed but bundled assets have not been rebuilt. Closed-folio correction, production imprest, payment-provider reconciliation and live UAT close remain release gates. No fixture configuration or transaction migration to official. Do not deploy or start operations until gates pass and owner approves.
