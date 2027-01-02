"""Explicit POST-only, opt-in POS staff surface. Defaults to disabled."""
import frappe
from kamra.sarawat_posnext_room_release_policy import (
    CONFIG_KEY, COMPANY, PROPERTY, FINAL, OFFICIAL, ScopeError, need, TICKET,
)
from kamra.sarawat_posnext_room_release_scope import _resolve_profile, lookup_exact_room
from kamra.sarawat_posnext_room_release_cart import _preview
from kamra.sarawat_posnext_room_release_intent import (
    DOCTYPE, _pending, prepare, post_confirmed, pending_for_operator, acknowledge,
)
from kamra.sarawat_posnext_room_release_correction import (
    _config, DOCTYPE as CORRECTION, request_unpaid, request_paid_cash, approve_unpaid,
    approve_paid_cash, execute_unpaid, execute_paid_cash,
)
from kamra.sarawat_posnext_room_release_recovery import inspect, recover

def _versions():
    try:
        from kamra_erpnext_integration.native_cash import (
            POSNEXT_ROOM_CART_RELEASE_VERSION, POSNEXT_ROOM_CART_CORRECTION_VERSION,
            POSNEXT_ROOM_CART_PAID_CASH_VERSION,
        )
        from pos_next.coexistence import POSNEXT_ROOM_INTENT_GUARD_VERSION
    except ImportError:
        return False
    return (POSNEXT_ROOM_CART_RELEASE_VERSION==2 and POSNEXT_ROOM_CART_CORRECTION_VERSION==2
            and POSNEXT_ROOM_CART_PAID_CASH_VERSION==1 and POSNEXT_ROOM_INTENT_GUARD_VERSION==2
            and bool(frappe.db.exists("DocType",DOCTYPE)) and bool(frappe.db.exists("DocType",CORRECTION)))

def _staff(profile,shift):
    need(_versions())
    s,_,_,_,_=_resolve_profile(profile,shift,"POSNEXT-ROOM-CAPABILITY")
    cfg=_config()
    from kamra.authz import restricted_properties
    need(any(u!=s.user and frappe.db.get_value("User",u,"enabled")==1
             and "System Manager" in frappe.get_roles(u) and restricted_properties(u)=={PROPERTY}
             and len(frappe.get_all("User Permission",filters={"user":u,"allow":"Property",
                  "for_value":PROPERTY,"apply_to_all_doctypes":1},pluck="name",limit_page_length=2))==1
             for u in cfg["reviewers"]))
    settings=frappe.db.get_value("POS Next Settings",{"pos_profile":profile,"enabled":1},
        ["allow_credit_sale","allow_partial_payment","allow_customer_credit_payment"],as_dict=True)
    need(settings and all(settings.get(k)==0 for k in
        ("allow_credit_sale","allow_partial_payment","allow_customer_credit_payment")))
    # Use the native retail role and profile/shift permissions, not the
    # older POS Integrator permission. That permission exposes a separate
    # caller-priced generic room-charge API and guest-name lookup. An
    # operator of this canonical cart must never be granted either route.
    roles=set(frappe.get_roles(s.user))
    need("POSNext Cashier" in roles and not roles.intersection(
        {"System Manager","Hotel Admin","Kamra Agent","POS Integrator","Accounts Manager"}))
    need(frappe.has_permission("POS Profile","read",ignore_share_permissions=True,print_logs=False)
         and frappe.has_permission("POS Opening Shift","read",ignore_share_permissions=True,print_logs=False)
         and not any(frappe.has_permission("Folio",perm,ignore_share_permissions=True,print_logs=False)
                     for perm in ("read","write","post_from_pos")))
    return cfg

def _checked(fn,*args,**kwargs):
    try:
        return fn(*args,**kwargs)
    except ScopeError:
        frappe.throw("تعذر التحقق من صلاحية العملية أو مطابقة المرجع. لا تسجل البيع مرة أخرى؛ راجع المدير.",frappe.PermissionError)

def _staff_call(fn,profile,shift,*args):
    def run():
        _staff(profile,shift)
        return fn(profile,shift,*args)
    return _checked(run)

def _own_intent(ticket=None):
    """Even with release paused, a named user can see their blocking status."""
    user=frappe.session.user
    if (frappe.local.site not in (FINAL,OFFICIAL) or user in (None,"Guest","Administrator")
            or not frappe.db.exists("DocType",DOCTYPE)):
        return None
    from kamra.authz import restricted_properties, assert_property_access
    need(frappe.db.get_value("User",user,"enabled")==1 and restricted_properties(user)=={PROPERTY})
    need(len(frappe.get_all("User Permission",filters={"user":user,"allow":"Property","for_value":PROPERTY,
         "apply_to_all_doctypes":1},pluck="name",limit_page_length=2))==1)
    assert_property_access(PROPERTY)
    if ticket is None:
        names=_pending(user,PROPERTY);need(len(names)<=1)
        if not names:return None
        ticket=names[0]
    else:
        need(isinstance(ticket,str) and TICKET.fullmatch(ticket))
        if not frappe.db.exists(DOCTYPE,ticket):return None
    row=frappe.get_doc(DOCTYPE,ticket)
    need(row.site==frappe.local.site and row.company==COMPANY and row.property==PROPERTY
         and row.operator==user and row.name==row.ticket==ticket)
    return dict(ticket=ticket,status=row.status,fingerprint=row.fingerprint,invoice=row.invoice)

@frappe.whitelist(methods=["POST"])
def capability(profile,shift):
    # No guest lookup or room data when disabled or mismatched.
    enabled=False
    try:
        if frappe.conf.get(CONFIG_KEY):
            _staff(profile,shift);enabled=True
    except (ScopeError,frappe.PermissionError):
        pass
    try:
        own=_own_intent()
    except (ScopeError,frappe.PermissionError):
        own=None
    return dict(enabled=enabled,unresolved=own)

@frappe.whitelist(methods=["POST"])
def lookup(profile,shift,room_number,ticket):
    return _staff_call(lookup_exact_room,profile,shift,room_number,ticket)

@frappe.whitelist(methods=["POST"])
def preview(profile,shift,reservation,room,ticket,items):
    return _staff_call(_preview,profile,shift,reservation,room,ticket,items)

@frappe.whitelist(methods=["POST"])
def prepare_cart(profile,shift,reservation,room,ticket,items,confirmed_fingerprint):
    return _staff_call(prepare,profile,shift,reservation,room,ticket,items,confirmed_fingerprint)

@frappe.whitelist(methods=["POST"])
def post_cart(profile,shift,reservation,room,ticket,items,confirmed_fingerprint):
    return _staff_call(post_confirmed,profile,shift,reservation,room,ticket,items,confirmed_fingerprint)

@frappe.whitelist(methods=["POST"])
def pending(profile,shift):
    return _staff_call(pending_for_operator,profile,shift)

@frappe.whitelist(methods=["POST"])
def own_status(ticket):
    return _checked(_own_intent,ticket)

@frappe.whitelist(methods=["POST"])
def acknowledge_cart(profile,shift,reservation,room,ticket,items,confirmed_fingerprint):
    return _staff_call(acknowledge,profile,shift,reservation,room,ticket,items,confirmed_fingerprint)

@frappe.whitelist(methods=["POST"])
def inspect_recovery(ticket):
    return _checked(inspect,ticket)

@frappe.whitelist(methods=["POST"])
def recover_cart(ticket,reason,action):
    return _checked(recover,ticket,reason,action)

@frappe.whitelist(methods=["POST"])
def request_correction(profile,shift,reservation,room,ticket,reason,operation):
    need(operation in ("unpaid","paid"))
    return _staff_call(request_unpaid if operation=="unpaid" else request_paid_cash,
                       profile,shift,reservation,room,ticket,reason)

@frappe.whitelist(methods=["POST"])
def approve_correction(request_id,digest,operation):
    need(operation in ("unpaid","paid"))
    return _checked(approve_unpaid if operation=="unpaid" else approve_paid_cash,request_id,digest)

@frappe.whitelist(methods=["POST"])
def execute_correction(request_id,digest,operation,pin=None,cash_handed_back=None):
    need(operation in ("unpaid","paid"))
    # RPC JSON accepts only explicit int 1; string or arbitrary truthy input is refused.
    if operation=="paid":
        return _checked(execute_paid_cash,request_id,digest,pin,cash_handed_back)
    return _checked(execute_unpaid,request_id,digest,pin)

@frappe.whitelist(methods=["POST"])
def request_correction_by_ticket(profile,shift,ticket,reason,operation):
    """Operator enters their exact completed reference, not guest details."""
    def run(p,s):
        status=_own_intent(ticket)
        need(status and status["status"]=="Acknowledged")
        row=frappe.get_doc(DOCTYPE,ticket)
        need(row.profile==p and row.shift==s and operation in ("unpaid","paid"))
        action=request_unpaid if operation=="unpaid" else request_paid_cash
        return action(p,s,row.reservation,row.room,ticket,reason)
    return _staff_call(run,profile,shift)

@frappe.whitelist(methods=["POST"])
def inspect_correction(ticket):
    """Read a manager's exact request and re-verify it before approval."""
    def run():
        from kamra.sarawat_posnext_room_release_correction import (
            _manager,_key,_request_id,_snapshot,_match,_posted_replay,_posted_paid_replay,
        )
        actor=_manager()
        req=frappe.get_doc(CORRECTION,_request_id(_key(ticket)))
        need(req.ticket==ticket and req.site==frappe.local.site and req.property==PROPERTY
             and req.company==COMPANY and req.requested_by!=actor
             and req.operation in ("unpaid","paid") and req.status in ("Pending","Approved","Posted"))
        if req.status=="Posted":
            (_posted_replay if req.operation=="unpaid" else _posted_paid_replay)(req)
        else:
            _match(req,_snapshot(ticket,operation=req.operation))
        return dict(ticket=ticket,request_id=req.name,digest=req.request_digest,status=req.status,
            invoice=req.original_invoice,amount=str(req.amount),operation=req.operation,
            reason=req.reason,requested_by=req.requested_by,approved_by=req.approved_by,
            can_approve=req.status=="Pending",can_execute=req.status=="Approved" and req.approved_by==actor)
    return _checked(run)

@frappe.whitelist(methods=["POST"])
def unresolved_for_manager():
    def run():
        from kamra.sarawat_posnext_room_release_correction import _manager
        _manager()
        rows=frappe.get_all(DOCTYPE,filters={"site":frappe.local.site,"company":COMPANY,"property":PROPERTY,
                            "status":["in",["Pending","Posted"]]},
            fields=["ticket","operator","profile","shift","status","amount","business_date"],
            order_by="creation asc",limit_page_length=51)
        # No guest identity, reservation, or broad folio enumeration.
        return dict(rows=rows[:50],more=len(rows)>50)
    return _checked(run)
