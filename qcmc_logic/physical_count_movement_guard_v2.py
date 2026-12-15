"""Feature-gated inventory movement guards for Physical Count V2.

Warehouse mutexes are acquired in deterministic order before checking active
reservations. Ledger-only transactions with unproven location attribution are
conservative: they may affect any location of the relevant item. Never treat
accounting dimensions, suggested locations or unverified picks as physical fact.
No bypass for a reconciliation's own posting until atomic V2 close is implemented.
"""
from collections import defaultdict

import frappe
from frappe.utils import cint

from qcmc_logic import physical_count_reservation_v2 as registry

HOOK = "qcmc_logic.physical_count_movement_guard_v2.guard_document"
EVENTS = {
    "Stock Entry": ("before_submit", "before_cancel"),
    "Delivery Note": ("before_submit", "before_cancel"),
    "Purchase Receipt": ("before_submit", "before_cancel"),
    "Sales Invoice": ("before_submit", "before_cancel"),
    "Purchase Invoice": ("before_submit", "before_cancel"),
    "POS Invoice": ("before_submit", "before_cancel"),
    "Subcontracting Receipt": ("before_submit", "before_cancel"),
    "Warehouse Transfer": ("before_submit", "before_cancel", "before_update_after_submit"),
    "Storage Allocation": ("before_submit", "before_cancel", "before_update_after_submit"),
    "Location Transfer": ("before_submit", "before_cancel", "before_update_after_submit"),
    "Stock Reconciliation": ("before_submit", "before_cancel"),
}


def document_touches(doc, method):
    """Return warehouse/item/location triples. Unknown attribution is None."""
    kind = doc.get("doctype")
    if kind in {"Sales Invoice", "Purchase Invoice"} and not cint(doc.get("update_stock")):
        return set()
    touches = set()

    def add(warehouse, item=None, location=None):
        if warehouse:
            touches.add((warehouse, item or None, location or None))

    if kind == "Location Transfer":
        for key in ("source_location", "target_location"):
            add(doc.get("warehouse"), doc.get("item_code"), doc.get(key))
    elif kind == "Warehouse Transfer":
        for row in doc.get("transfer_items") or []:
            # Source submission, receiving transitions, and cancellation can
            # post different legs; check both conservatively on later events.
            if method != "before_update_after_submit" or doc.get("transfer_status") == "Received":
                add(doc.get("source_warehouse"), row.get("item_code"))
            if method in {"before_cancel", "before_update_after_submit"}:
                add(doc.get("target_warehouse"), row.get("item_code"))
    elif kind == "Storage Allocation":
        rows = doc.get("locations") or []
        for row in rows:
            add(doc.get("warehouse"), row.get("item_code"),
                row.get("actual_location") if row.get("status") == "VERIFIED" else None)
        if not rows:
            for row in doc.get("items") or []:
                add(doc.get("warehouse"), row.get("item_code"))
    elif kind == "Stock Entry":
        for row in doc.get("items") or []:
            add(row.get("s_warehouse"), row.get("item_code"))
            add(row.get("t_warehouse"), row.get("item_code"))
    else:
        for table in ("items", "packed_items", "supplied_items"):
            for row in doc.get(table) or []:
                item = row.get("item_code") or row.get("rm_item_code")
                add(row.get("warehouse") or row.get("s_warehouse")
                    or doc.get("set_warehouse"), item)
                add(row.get("rejected_warehouse") or doc.get("rejected_warehouse"), item)
                add(row.get("supplier_warehouse"), item)
        if kind == "Subcontracting Receipt":
            add(doc.get("supplier_warehouse"))
        if kind == "Stock Reconciliation" and doc.get("custom_physical_count"):
            for row in doc.get("custom_physical_count_results") or []:
                add(row.get("warehouse") or doc.get("set_warehouse"), row.get("item_code"))
    return touches


def check_touches(touches, *, tracked_only=False):
    """Return conflict details while holding mutexes for caller transaction."""
    grouped = defaultdict(set)
    for warehouse, item, location in touches:
        if warehouse:
            grouped[warehouse].add((item, location))
    for warehouse in sorted(grouped):
        registry._lock_warehouse(warehouse)
    conflicts = []
    for warehouse in sorted(grouped):
        from qcmc_logic.physical_count_tracked_reservation_v2 import active as tracked_rows
        affected=grouped[warehouse]
        for ref in sorted({"Tracked:"+r.capture_session for r in tracked_rows(warehouse)
            if any(not item or item==r.item for item,location in affected)}):
            conflicts.append({"warehouse":warehouse,"reconciliation":ref})
        for row in ([] if tracked_only else registry._active_rows(warehouse)):
            scope = registry._read_scope(row)
            if any(scope.may_touch_movement(warehouse, item, location)
                   for item, location in grouped[warehouse]):
                conflicts.append({"warehouse": warehouse, "reconciliation": row.reconciliation})
    return conflicts


def enforce_touches(touches):
    active=registry._enabled()
    if not active:
        from qcmc_logic.physical_count_tracked_reservation_v2 import available_schema
        if not available_schema():return
    conflicts = check_touches(touches,tracked_only=not active)
    if conflicts:
        labels = ", ".join(f"{r['reconciliation']} ({r['warehouse']})" for r in conflicts)
        frappe.throw("Inventory is reserved by Physical Count: " + labels,
                     exc=frappe.ValidationError)


NATIVE_VOUCHERS={"Stock Entry","Delivery Note","Purchase Receipt","Sales Invoice","Purchase Invoice","POS Invoice","Subcontracting Receipt","Stock Reconciliation"}

def _publication_cutoffs(touches):
    # Resolve unknown item scope conservatively; use deterministic warehouse
    # lock ordering already acquired by enforce_touches.
    from frappe.utils import get_datetime
    from qcmc_logic import physical_count_tracked_operational_v2 as op
    scopes=set()
    for warehouse,item,_ in sorted(touches,key=lambda x:(x[0] or "",x[1] or "",x[2] or "")):
        if not warehouse:continue
        if item:scopes.add((warehouse,item))
        else:scopes.update((warehouse,r.item) for r in op.covered(warehouse))
    for warehouse,item in sorted(scopes):
        chain=op.generation_chain(item,warehouse)
        if not chain:continue
        p,_,restoration,_=chain[-1]
        history=p["before_history"] if restoration else p["after_history"]
        checkpoint=restoration["checkpoint_at"] if restoration else p["checkpoint_at"]
        yield warehouse,item,max(get_datetime(x) for x in (history["cutoff"],checkpoint) if x)

def _check_cutoff(touches, timestamp):
    from frappe.utils import get_datetime
    for warehouse,item,cutoff in _publication_cutoffs(touches):
        if not timestamp:
            frappe.throw("Explicit movement timestamp required for published tracked inventory",exc=frappe.ValidationError)
        if get_datetime(timestamp)<=cutoff:
            frappe.throw("Backdated inventory movement would invalidate published tracked history: "+item+" ("+warehouse+")",exc=frappe.ValidationError)

def _posting_timestamp(row):
    if not row.get("posting_date") or row.get("posting_time") is None:return None
    return str(row.get("posting_date"))+" "+str(row.get("posting_time"))

def _guard_document_cutoff(doc,method,touches,previous=None,ledger_rows=()):
    kind=doc.get("doctype")
    if kind in NATIVE_VOUCHERS and method in ("before_submit","before_cancel"):
        _check_cutoff(touches,_posting_timestamp(doc))
    elif kind in ("Storage Allocation","Location Transfer"):
        # Physical evidence uses completed_at / transferred_at, not accounting
        # posting date. Protect previous evidence as well as the new footprint.
        for candidate in (doc,previous):
            if candidate is None:continue
            if kind=="Storage Allocation" and candidate.get("status")!="Completed":continue
            field="completed_at" if kind=="Storage Allocation" else "transferred_at"
            _check_cutoff(document_touches(candidate,method),candidate.get(field))
    elif kind=="Warehouse Transfer" and method=="before_cancel":
        # Header and actual routed scopes were locked together before this.
        for row in ledger_rows:
            _check_cutoff({(row.warehouse,row.item_code,None)},_posting_timestamp(row))

def guard_document(doc, method=None):
    if method=="before_cancel" and doc.get("doctype") in ("Stock Entry","Storage Allocation","Location Transfer"):
        from qcmc_logic.physical_count_tracked_publication_v2 import guard_native_cancel
        guard_native_cancel(doc,method)
    active=registry._enabled()
    if not active:
        from qcmc_logic.physical_count_tracked_reservation_v2 import available_schema
        if not available_schema():return
    if active and doc.get("doctype") in ("Stock Reconciliation","Stock Entry") and method=="before_cancel":
        from qcmc_logic.physical_count_cancel_rehearsal_v2 import guard_cancel
        guard_cancel(doc)
    touches = document_touches(doc, method)
    previous = None
    ledger_rows=[]
    if doc.get("doctype")=="Warehouse Transfer" and method=="before_cancel":
        from qcmc_logic.physical_count_session_v2 import _table
        # Resolve actual routed warehouses before sorted mutex acquisition.
        ledger_rows=frappe.db.sql("select warehouse,item_code,posting_date,posting_time from "+_table("Stock Ledger Entry")+" where voucher_type=%s and voucher_no=%s and is_cancelled=0",("Warehouse Transfer",doc.name),as_dict=True)
        touches.update((r.warehouse,r.item_code,None) for r in ledger_rows)
    # For edits to a submitted movement, include the prior physical footprint.
    if method == "before_update_after_submit":
        previous = doc.get_doc_before_save()
        if previous:
            touches |= document_touches(previous, method)
    if active and doc.get("doctype") in ("Stock Entry","Location Transfer") and method in ("before_submit","before_cancel"):
        from qcmc_logic.physical_count_tracked_redistribution_v2 import authorization as redistribution_authorization
        if redistribution_authorization(doc,method,touches):return
    if active and doc.get("doctype") in ("Stock Entry","Storage Allocation") and method in ("before_submit","before_cancel"):
        from qcmc_logic.physical_count_tracked_receipt_rehearsal_v2 import authorization as receipt_authorization
        if receipt_authorization(doc,method,touches):return
    if active and doc.get("doctype")=="Stock Entry" and method in ("before_submit","before_cancel"):
        from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import authorization
        if authorization(doc,method,touches):return
    if active and doc.get("doctype") in ("Stock Reconciliation","Stock Entry") and method=="before_submit":
        from qcmc_logic.physical_count_close_rehearsal_v2 import authorize_movement
        if authorize_movement(doc,method,touches):
            return
    enforce_touches(touches)
    _guard_document_cutoff(doc,method,touches,previous,ledger_rows)
    if doc.get("doctype")=="Warehouse Transfer" and method=="before_cancel":
        guard_warehouse_transfer_identity(touches)


WT_IDENTITY_BLOCKER="Warehouse Transfer requires verified batch/serial source and receiving evidence for published tracked inventory"

def guard_warehouse_transfer_identity(touches):
    """Legacy WT direct SLE posting does not carry verified identities.

    Apply only to actual published/restored item scopes, not all tracked
    item masters. This is containment until the native WT lifecycle can
    prove exact source, transit, receiving and reversal identities.
    """
    from qcmc_logic.physical_count_tracked_operational_v2 import covered
    for warehouse,item,_ in sorted(touches,key=lambda x:(x[0] or "",x[1] or "",x[2] or "")):
        if warehouse and covered(warehouse,item):
            frappe.throw(WT_IDENTITY_BLOCKER,exc=frappe.ValidationError)


def guard_ledger_rows(rows):
    """Backstop for direct custom Warehouse Transfer SLE posting/rerouting."""
    rows=list(rows)
    enforce_touches({(r.get("warehouse"),r.get("item_code"),None) for r in rows})
    for r in rows:
        _check_cutoff({(r.get("warehouse"),r.get("item_code"),None)},_posting_timestamp(r))


def register_hooks(doc_events):
    for doctype, events in EVENTS.items():
        for event in events:
            handlers = doc_events.setdefault(doctype, {}).get(event, [])
            if isinstance(handlers, str):
                handlers = [handlers]
            if HOOK not in handlers:
                doc_events[doctype][event] = [HOOK, *handlers]