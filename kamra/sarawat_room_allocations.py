"""Read-only split of original receipts. Never infer arrears from rent minus cash."""
from collections import Counter, defaultdict
from decimal import Decimal


def money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def split(day, payments, refs):
    # Match the full set per folio and tender. Equal amounts in different
    # stays never identify a receipt. Do not count advance settlements again.
    prior = today = advances = review = Decimal(0)
    groups = defaultdict(list)
    for p in payments:
        if p.payment_kind == "Advance":
            advances += money(p.amount)
        else:
            groups[p.folio, p.mode].append(money(p.amount))
    for group, amounts in groups.items():
        transactions = defaultdict(list)
        for line in refs.get(group, ()):
            transactions[line.tx].append(line)
        if Counter(amounts) != Counter(money(lines[0].amount) for lines in transactions.values()):
            review += sum(amounts)
            continue
        for lines in transactions.values():
            value = money(lines[0].amount)
            if (not all(x.invoice_day and str(x.invoice_day) <= str(day)
                        and money(x.applied) > 0 and x.unique_payment for x in lines)
                    or sum(money(x.applied) for x in lines) != value):
                review += value
                continue
            earlier = sum(money(x.applied) for x in lines if str(x.invoice_day) < str(day))
            prior += earlier
            today += value - earlier
    return dict(prior=prior, sameDay=today, advances=advances, review=review)


def load_refs(prop, company, day, payments):
    import frappe
    from kamra_erpnext_integration.pos_posting_review import source_key
    from kamra_erpnext_integration.receipt_correction import posted

    refs = defaultdict(list)
    folios = {p.folio for group in payments.values() for p in group
              if p.activity == "rooms" and p.payment_kind == "Payment"}
    if not folios:
        return refs
    args = dict(prop=prop, company=company, day=day, folios=tuple(folios))
    excluded = {p["tx"] for p in posted(str(day), str(day))}
    txns = frappe.db.sql("""
        SELECT name AS tx, folio, mode, amount FROM `tabCashier Transaction`
        WHERE property=%(prop)s AND business_date=%(day)s AND kind='Payment'
          AND amount>0 AND folio IN %(folios)s
    """, args, as_dict=True)
    by_key = {source_key(company, prop, "folio-receipt:" + t.tx): t
              for t in txns if t.tx not in excluded}
    if not by_key:
        return refs
    lines = frappe.db.sql("""
        SELECT p.source_key, e.name AS voucher, e.received_amount,
               si.posting_date AS invoice_day, r.allocated_amount AS applied
        FROM `tabKamra Posting Record` p
        JOIN `tabPayment Entry` e ON e.name=p.payment_entry AND e.docstatus=1
          AND e.company=p.company AND e.posting_date=p.posting_date AND e.payment_type='Receive'
          AND e.paid_to_account_currency='YER' AND e.paid_from_account_currency='YER'
        LEFT JOIN `tabPayment Entry Reference` r ON r.parent=e.name AND r.parenttype='Payment Entry'
        LEFT JOIN `tabSales Invoice` si ON r.reference_doctype='Sales Invoice'
          AND si.name=r.reference_name AND si.company=e.company AND si.docstatus=1
          AND si.currency='YER' AND si.is_return=0
        WHERE p.company=%(company)s AND p.source_property=%(prop)s AND p.status='Posted'
          AND p.posting_date=%(day)s AND p.source_key IN %(keys)s
    """, dict(args, keys=tuple(by_key)), as_dict=True)
    vouchers, sources = defaultdict(set), defaultdict(set)
    for line in lines:
        vouchers[line.source_key].add(line.voucher)
        sources[line.voucher].add(line.source_key)
    for line in lines:
        tx = by_key[line.source_key]
        line.unique_payment = (len(vouchers[line.source_key]) == len(sources[line.voucher]) == 1
                               and money(line.received_amount) == money(tx.amount))
        line.tx, line.amount = tx.tx, tx.amount
        refs[tx.folio, tx.mode].append(line)
    return refs
