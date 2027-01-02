"""A draft is progress, never authority to roll an open cashier session."""
import json

COUNTERS = ("room_charges_posted", "amount_posted", "no_shows_flagged",
            "late_arrivals_held", "no_show_fees_waived", "folios_opened", "exceptions")


def eligible(row, owner=None, sessions=0):
    if not row:
        return True
    if (row["status"] != "Draft" or row["docstatus"] != 0 or row["report_pack"]
            or any(row[k] for k in COUNTERS) or row["run_trigger"] != "Manual"):
        return False
    try:
        prior = json.loads(row["acknowledgements"] or "[]")
    except (TypeError, ValueError):
        return False
    if prior == []:
        # A scheduled run may reuse only an untouched wizard shell.
        return bool(owner or (row["eod_step"] == 1 and not row["auditor_notes"]
                              and row["eod_state"] in (None, "", "{}")
                              and row["log"] == "End of Day started."))
    if not owner or not isinstance(prior, list) or len(prior) != 1 or not isinstance(prior[0], dict):
        return False
    ack = prior[0]
    return bool(row["run_by"] == owner and ack.get("by") == owner and ack.get("auto") == 0
                and ack.get("key") == "open_tills" and ack.get("count") == sessions == 1
                and ack.get("at") and ack.get("note"))


def inspect_draft(day, lock, owner=None, sessions=0):
    import frappe
    from kamra.sarawat_finance_scope import PROPERTY
    row = frappe.db.get_value("Night Audit Run", dict(property=PROPERTY, business_date=day),
        ["name", "modified", "status", "docstatus", "report_pack", "acknowledgements",
         "run_trigger", "run_by", "eod_step", "auditor_notes", "eod_state", "log", *COUNTERS],
        as_dict=True, for_update=lock)
    return eligible(row, owner, sessions), (
        (row.name, str(row.modified), row.acknowledgements) if row else None)
