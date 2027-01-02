"""Pure room-cart contract for the isolated Sarawat POSNext acceptance.

Only authenticated server code supplies price/UOM/stock data. A client sends
item and quantity, never account, rate, tax, stock location or payment. The
quote binds the intended property, cashier, original shift, stay and business
date to exact server pricing; the same ticket must not be silently changed.
The deployed single-laundry-ticket prototype is deliberately untouched.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re

OUTLETS = {"4116-01": ("SP-05", "Food & Beverage", "2000"),
           "4115-01": ("SP-04", "Food & Beverage", "2000"),
           "4117-01": ("SP-07", "Laundry", "3000")}
CENT = Decimal("0.01")
QTY = Decimal("0.001")
MAX_LINES = 30
MAX_QTY = Decimal("1000")
MAX_TOTAL = Decimal("1000000")
TICKET = re.compile(r"POSNEXT-FINAL-ROOM-[A-Z0-9-]{8,72}\Z")


def exact(value, step):
    if isinstance(value, bool):
        raise ValueError("Boolean is not a numeric value")
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result != result.quantize(step):
            raise ValueError("Invalid numeric precision")
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Invalid number") from exc
    return result


def clean_request(items):
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_LINES:
        raise ValueError("Invalid cart size")
    parsed = {}
    for row in items:
        if not isinstance(row, dict) or set(row) != {"item_code", "uom", "qty"}:
            raise ValueError("Only item code, unit and quantity are accepted")
        code, unit = row["item_code"], row["uom"]
        if not all(isinstance(v, str) and v.strip() == v and 1 <= len(v) <= 140 for v in (code, unit)):
            raise ValueError("Invalid item or unit")
        qty = exact(row["qty"], QTY)
        if qty <= 0 or qty > MAX_QTY or (code, unit) in parsed:
            raise ValueError("Invalid or duplicate cart line")
        parsed[(code, unit)] = qty
    return [{"item_code": code, "uom": unit, "qty": str(qty.normalize())}
            for (code, unit), qty in sorted(parsed.items())]


def quote_cart(items, resolve, outlet_account, cost_center, warehouse, context):
    """Return canonical integer/decimal strings, not client-supplied amounts.

    ``resolve(code, uom)`` returns the server-observed active unique price,
    conversion factor, item stock flag and stock UOM; caller enforces membership,
    dates, scope, sellability and all source rows' integrity before resolving.
    """
    if outlet_account not in OUTLETS or OUTLETS[outlet_account][0] != cost_center:
        raise ValueError("Outlet ledger mapping mismatch")
    required = {"site", "property", "company", "user", "profile", "shift", "reservation", "folio", "business_date", "ticket"}
    if set(context) != required or any(not isinstance(v, str) or not v for v in context.values()):
        raise ValueError("Incomplete quote scope")
    if context["site"] != "sarawatpark-final.frappe.cloud" or not TICKET.fullmatch(context["ticket"]):
        raise ValueError("Only isolated Final room tickets are supported")
    return _price_cart(items, resolve, outlet_account, cost_center, warehouse, context)


def quote_release_cart(items, resolve, scope, context):
    """New namespace requires a trusted, already-authorized release scope.

    This is internal server code, not a client-selectable override. Keep the
    existing Final-only quote entry point unchanged for prior witnesses.
    """
    from kamra.sarawat_posnext_room_release_policy import FINAL, OFFICIAL, ProfileScope, TICKET as RELEASE_TICKET
    required = {"site", "property", "company", "user", "profile", "shift", "reservation", "folio", "business_date", "ticket"}
    if (not isinstance(scope, ProfileScope) or set(context) != required
            or any(not isinstance(v,str) or not v for v in context.values())
            or any(context[k] != getattr(scope,k) for k in ("site","property","company","user","profile"))
            or not RELEASE_TICKET.fullmatch(context["ticket"])
            or not ((scope.site==FINAL and scope.mode=="synthetic" and context["reservation"] in scope.test_reservations)
                    or (scope.site==OFFICIAL and scope.mode=="live" and not scope.test_reservations))
            or OUTLETS.get(scope.income_code, (None,))[0] != scope.center_code):
        raise ValueError("Unauthorized release quote scope")
    return _price_cart(items,resolve,scope.income_code,scope.center_code,scope.warehouse,context)


def _price_cart(items, resolve, outlet_account, cost_center, warehouse, context):
    clean = clean_request(items)
    priced = []
    total = Decimal(0)
    stock = defaultdict(Decimal)
    for row in clean:
        info = resolve(row["item_code"], row["uom"])
        rate = exact(info["rate"], CENT)
        factor = exact(info["conversion_factor"], QTY)
        if rate <= 0 or factor <= 0 or not isinstance(info["stock"], bool):
            raise ValueError("Invalid item price, conversion or stock flag")
        qty = exact(row["qty"], QTY)
        base_qty = exact(qty * factor, QTY)
        net = exact(rate * qty, CENT)
        if net <= 0 or base_qty <= 0:
            raise ValueError("Invalid extended amount or base quantity")
        if info["stock"]:
            if not warehouse or not info["stock_uom"]:
                raise ValueError("Stock item requires exact warehouse and stock unit")
            # Explicitly prohibit selling staff/kitchen consumables via shisha
            # room billing; actual service item carries no automatic recipe.
            if outlet_account != "4116-01":
                raise ValueError("Only grocery stock may be issued with this trial")
            stock[(row["item_code"], warehouse)] += base_qty
        elif factor != 1:
            raise ValueError("Service conversion must be one-to-one")
        priced.append({**row, "rate": str(rate.quantize(CENT)), "amount": str(net.quantize(CENT)),
                       "conversion_factor": str(factor.normalize()), "stock": info["stock"],
                       "stock_qty": str(base_qty.normalize()) if info["stock"] else "0",
                       "stock_uom": info["stock_uom"], "warehouse": warehouse if info["stock"] else None})
        total += net
    if total > MAX_TOTAL:
        raise ValueError("Cart exceeds isolated room-charge limit")
    result = {"context": dict(context), "account_code": outlet_account, "center_code": cost_center,
              "charge_type": OUTLETS[outlet_account][1], "transaction_code": OUTLETS[outlet_account][2],
              "items": priced, "amount": str(total.quantize(CENT)), "currency": "YER", "tax": "0.00",
              "stock": [{"item_code": code, "warehouse": wh, "qty": str(qty.normalize())}
                        for (code, wh), qty in sorted(stock.items())]}
    result["fingerprint"] = sha256(json.dumps(result, ensure_ascii=False, sort_keys=True,
                                               separators=(",", ":")).encode()).hexdigest()
    return result
