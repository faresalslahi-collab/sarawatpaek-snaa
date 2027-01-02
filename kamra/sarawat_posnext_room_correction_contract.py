"""Pure zero-tax item return arithmetic for immutable POSNext cart invoices.

No financial writes. Partial paid return remains a planning/proof contract
until a linked credit-note, folio adjustment and receipt-specific refund
coordinator has passed real isolated acceptance.
"""
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json

from kamra.sarawat_posnext_room_contract import CENT, QTY, exact
from kamra.sarawat_posnext_room_release_policy import need


def canonical_digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def return_plan(lines, requested, prior_returns, outstanding, receipt_sources):
    """Compute exact units, original price, stock units and cash/AR disposition.

    All lines and prior returns are server-observed immutable invoice item
    rows. Receipt sources are already matched to their original allocations;
    the caller must pass the remaining refundable amounts in native order.
    """
    need(isinstance(lines,list) and 0<len(lines)<=30 and isinstance(requested,list)
         and 0<len(requested)<=30 and isinstance(prior_returns,list) and isinstance(receipt_sources,list))
    original={}
    for row in lines:
        need(isinstance(row,dict) and set(row)=={"line","item_code","uom","qty","rate","amount","stock","conversion_factor","warehouse"})
        key=row["line"]
        need(isinstance(key,str) and bool(key) and key not in original)
        qty=exact(row["qty"],QTY);rate=exact(row["rate"],CENT);factor=exact(row["conversion_factor"],QTY)
        need(qty>0 and rate>0 and factor>0 and exact(qty*rate,CENT)==exact(row["amount"],CENT)
             and isinstance(row["stock"],bool)
             and ((row["stock"] and isinstance(row["warehouse"],str) and bool(row["warehouse"]))
                  or (not row["stock"] and factor==1 and row["warehouse"] is None)))
        original[key]=(row,qty,rate,factor)
    returned=Counter()
    for prior in prior_returns:
        need(isinstance(prior,dict) and set(prior)=={"line","qty"} and prior["line"] in original)
        qty=exact(prior["qty"],QTY);need(qty>0)
        returned[prior["line"]]+=qty
    need(all(v<=original[k][1] for k,v in returned.items()))
    remaining_total=sum(exact((qty-returned[key])*rate,CENT) for key,(_,qty,rate,_) in original.items())
    unpaid=exact(outstanding,CENT)
    need(0<=unpaid<=remaining_total)
    out=[];stock=Counter();seen=set();total=Decimal(0)
    for request in requested:
        need(isinstance(request,dict) and set(request)=={"line","qty"} and request["line"] in original
             and request["line"] not in seen)
        key=request["line"];seen.add(key);row,max_qty,rate,factor=original[key]
        qty=exact(request["qty"],QTY)
        need(0<qty<=max_qty-returned[key])
        amount=exact(qty*rate,CENT);need(amount>0)
        out.append(dict(line=key,item_code=row["item_code"],uom=row["uom"],qty=str(qty.normalize()),
                        rate=str(rate.quantize(CENT)),amount=str(amount.quantize(CENT))))
        total+=amount
        if row["stock"]:
            stock[(row["item_code"],row["warehouse"])]+=exact(qty*factor,QTY)
    need(0<total<=remaining_total)
    offset=min(total,unpaid);refund=total-offset
    source_total=Decimal(0);left=refund;alloc=[];ids=set()
    for source in receipt_sources:
        need(isinstance(source,dict) and set(source)=={"receipt","account","mode","remaining"}
             and source["receipt"] not in ids and source["mode"] in ("Cash","Bank Transfer")
             and isinstance(source["receipt"],str) and bool(source["receipt"])
             and isinstance(source["account"],str) and bool(source["account"]))
        ids.add(source["receipt"])
        available=exact(source["remaining"],CENT);need(available>=0)
        source_total+=available
        value=min(left,available);left-=value
        if value:
            alloc.append(dict(receipt=source["receipt"],account=source["account"],mode=source["mode"],
                              amount=str(value.quantize(CENT))))
    need(source_total==remaining_total-unpaid and left==0)
    plan=dict(items=sorted(out,key=lambda r:r["line"]),
              stock=[dict(item_code=k[0],warehouse=k[1],qty=str(v.normalize())) for k,v in sorted(stock.items())],
              total=str(total.quantize(CENT)),unpaid_offset=str(offset.quantize(CENT)),
              refund=str(refund.quantize(CENT)),refunds=alloc,
              remaining_invoice=str((remaining_total-total).quantize(CENT)))
    plan["digest"]=canonical_digest(plan)
    return plan
