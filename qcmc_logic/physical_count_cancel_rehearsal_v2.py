"""Controlled cancellation of a published close, rollback-only acceptance.

No whitelisted endpoint. The close rehearsal owns the enclosing rollback.
Cancelling any other document or changing history is not authorized here.
"""
from contextvars import ContextVar
from uuid import uuid4
import json
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_close_v2 as close
from qcmc_logic import physical_count_published_balance_v2 as published
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_checkpoint_v2 as checkpoint
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.inventory_balance_v2 import quantity,integrity,EPSILON
from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE as AUDIT
from qcmc_logic.patches.add_physical_count_v2_balance_restoration import DOCTYPE
from qcmc_logic.utils import check_warehouse_access

_allowed=ContextVar("pcv2_cancel_rehearsal",default=None)

def guard_cancel(doc):
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled():
        return
    protected=(doc.doctype=="Stock Reconciliation" and
        (frappe.db.exists(AUDIT,{"reconciliation":doc.name}) or frappe.db.exists(AUDIT,{"native_voucher":doc.name})))
    from qcmc_logic.patches.add_physical_count_v2_native_voucher import DOCTYPE as VOUCHERS
    if frappe.db.exists("DocType",VOUCHERS):
        protected=protected or frappe.db.exists(VOUCHERS,{"voucher_type":doc.doctype,"voucher_name":doc.name})
    if protected and (doc.doctype,doc.name) not in (_allowed.get() or ()):
        raise ValueError("V2 closing documents require controlled cancellation")

def previous_distribution(row):
    if "previous_location_quantities" not in row:
        raise ValueError("Close audit predates exact restoration evidence")
    old={l:quantity(q) for l,q in row["previous_location_quantities"].items()}
    if not integrity(row["current_qty"],old)["balanced"]:
        raise ValueError("Previous distribution is inconsistent")
    reconstructed={**old}
    for loc,delta in row["location_deltas"].items():
        reconstructed[loc]=old.get(loc,quantity(0))+quantity(delta)
    if reconstructed!={l:quantity(q) for l,q in row["location_quantities"].items()}:
        raise ValueError("Previous distribution does not match close deltas")
    return old

def dependencies(audit,plan):
    """Check exact evidence, not just net movements or timestamps."""
    wh=audit.warehouse
    from qcmc_logic.physical_count_movement_guard_v2 import check_touches
    reservations=check_touches({(wh,r["item_code"],None) for r in plan["main_items"]})
    records={}
    for row in plan["main_items"]:
        item=row["item_code"]
        rows=published._rows(wh,item)
        if not rows or rows[0].reconciliation!=audit.reconciliation:
            raise ValueError("A newer publication or missing checkpoint prevents cancellation")
        p=published._decode(rows[0])
        published._check_parent(p)
        previous_distribution(row)
        if checkpoint.freeze(item,wh)!=p["movement_checkpoint"]:
            raise ValueError("Subsequent inventory movements or historical changes prevent cancellation")
        records[item]=p
    # Only the exact audited source pick of our own issue can be reversed.
    # Every other outstanding pick remains a blocking dependency.
    own=[]
    for ref in close.voucher_references(audit,plan):
        if not ref["pick_list"]: continue
        pick=frappe.get_doc("Pick List",ref["pick_list"])
        entry=frappe.get_doc(ref["voucher_type"],ref["voucher_name"])
        if (pick.docstatus!=1 or pick.purpose!="Material Issue" or entry.docstatus!=1
            or entry.purpose!="Material Issue" or entry.pick_list!=pick.name
            or frappe.db.exists("Stock Entry",{"pick_list":pick.name,"name":["!=",entry.name],"docstatus":["!=",2]})):
            raise ValueError("Native issue pick dependency changed")
        own.append(pick.name)
    items=tuple(records)
    query="select p.name from "+published._table("Pick List")+" p join "+published._table("Pick List Item")+" i on i.parent=p.name where p.docstatus in (0,1)"+" and i.warehouse=%s and i.item_code in %s and coalesce(i.picked_qty,0)>coalesce(i.delivered_qty,0)"
    args=[wh,items]
    if own:
        query+=" and p.name not in %s"
        args.append(tuple(own))
    picks=frappe.db.sql(query+" limit 1 for update",args)
    close.assert_cancel_safe(audit.closed_at,picks,reservations)
    return records

def _restore(audit,plan,records,reason):
    from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance
    for row in plan["main_items"]:
        item,wh=row["item_code"],row["warehouse"]
        old=previous_distribution(row)
        ledger=_warehouse_ledger_balance(item,wh)
        if abs(quantity(ledger.qty_after_transaction)-quantity(row["current_qty"]))>EPSILON:
            raise ValueError("Native reversal did not restore warehouse quantity")
        contract=row.get("fifo_contract")
        if contract:
            from qcmc_logic.physical_count_fifo_adjustment_v2 import adjustment,verify
            from qcmc_logic.physical_count_fifo_v2 import inspect_fifo
            verify(adjustment(contract["before"],0),inspect_fifo(item,wh),0)
        p=records[item]
        stamp=now_datetime()
        payload={"publication":p["publication_id"],"reconciliation":audit.reconciliation,
            "warehouse":wh,"item":item,"audit_sha256":audit.plan_sha256,
            "restored_at":str(stamp),"restored_by":frappe.session.user,"reason":reason,
            "warehouse_qty":row["current_qty"],"locations":old,
            "movement_checkpoint":checkpoint.freeze(item,wh)}
        encoded=_serialize(payload)
        frappe.get_doc({"doctype":DOCTYPE,"publication":p["publication_id"],
            "reconciliation":audit.reconciliation,"warehouse":wh,"item":item,"payload_json":encoded,
            "payload_sha256":_digest(encoded),"restored_at":stamp,"restored_by":frappe.session.user}).insert(ignore_permissions=True)

def restored_checkpoint(p):
    """Verify the immutable restoration instead of falling back to stale history."""
    r=frappe.get_doc(DOCTYPE,p["publication_id"])
    if _digest(r.payload_json)!=r.payload_sha256:
        raise ValueError("Restoration checksum mismatch")
    body=json.loads(r.payload_json)
    if any(body.get(k)!=r.get(k) for k in ("publication","reconciliation","warehouse","item","restored_by")) or body["restored_at"]!=str(r.restored_at):
        raise ValueError("Restoration identity mismatch")
    if any(body[k]!=p[k] for k in ("reconciliation","warehouse","item","audit_sha256")):
        raise ValueError("Restoration publication mismatch")
    audit,plan=close.load_audit(p["reconciliation"])
    if (audit.close_state!="Cancelled" or audit.plan_sha256!=p["audit_sha256"]
        or audit.cancelled_by!=r.restored_by or audit.cancel_reason!=body["reason"]
        or frappe.db.get_value("Stock Reconciliation",audit.reconciliation,"docstatus")!=2
        or (audit.native_voucher and frappe.db.get_value("Stock Reconciliation",audit.native_voucher,"docstatus")!=2)):
        raise ValueError("Restoration requires fully cancelled close")
    for ref in close.voucher_references(audit,plan):
        if frappe.db.get_value(ref["voucher_type"],ref["voucher_name"],"docstatus")!=2:
            raise ValueError("Restoration requires every native voucher cancelled")
        if ref["pick_list"] and frappe.db.get_value("Pick List",ref["pick_list"],"docstatus")!=2:
            raise ValueError("Restoration requires native pick cancelled")
    row=next((x for x in plan["main_items"] if x["item_code"]==p["item"] and x["warehouse"]==p["warehouse"]),None)
    if not row or quantity(body["warehouse_qty"])!=quantity(row["current_qty"]) or {l:quantity(q) for l,q in body["locations"].items()}!=previous_distribution(row):
        raise ValueError("Restoration does not match pre-close distribution")
    return {**p,**body,"published_at":body["restored_at"],"restored":True}

def cancel_local(reconciliation,reason):
    """Internal opt-in local cancellation. The caller owns commit/rollback."""
    from qcmc_logic.physical_count_close_rehearsal_v2 import persistence_enabled
    if not persistence_enabled():
        raise frappe.PermissionError("Persistent V2 cancellation is disabled")
    return _cancel(frappe.get_doc("Stock Reconciliation",reconciliation),reason,persistent=True)

def rehearse_cancel(parent,reason,*,fail_after_restore=False):
    return _cancel(parent,reason,fail_after_restore=fail_after_restore)

def _cancel(parent,reason,*,persistent=False,fail_after_restore=False):
    from qcmc_logic.physical_count_close_rehearsal_v2 import authorized,persistence_enabled
    if not published.enabled() or (not persistent and not authorized(parent,"before_submit")) or (persistent and (not persistence_enabled() or fail_after_restore)):
        raise frappe.PermissionError("Cancellation requires authorized local closing mode")
    actor=frappe.session.user
    if "Stock Manager" not in frappe.get_roles(actor) or not check_warehouse_access(actor,parent.set_warehouse,require_transact=True):
        raise frappe.PermissionError("Stock Manager warehouse access required")
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:
        raise ValueError("Documented cancellation reason required")
    reason=reason.strip()
    registry._lock_warehouse(parent.set_warehouse)
    parent.reload()
    parent.check_permission("cancel")
    audit,plan=close.load_audit(parent.name)
    if persistent and plan.get("native_voucher_mode")=="multi":
        from qcmc_logic.physical_count_close_rehearsal_v2 import multi_persistence_enabled
        if not multi_persistence_enabled():
            raise ValueError("Multi-voucher operational cancellation is not enabled")
    if persistent and parent.docstatus==2 and audit.close_state=="Cancelled":
        if audit.cancel_reason!=reason:
            raise ValueError("Already cancelled with a different reason")
        for row in plan["main_items"]:
            pid=_digest(_serialize([parent.name,audit.warehouse,row["item_code"]]))
            p=next((published._decode(r) for r in published._rows(audit.warehouse,row["item_code"]) if r.name==pid),None)
            if not p:
                raise ValueError("Cancelled publication missing")
            restored_checkpoint(p)
        return {"reconciliation":parent.name,"cancelled":True,"replayed":True}
    records=dependencies(audit,plan)
    sp="pcv2_cancel_rehearse_"+uuid4().hex
    frappe.db.savepoint(sp)
    refs=close.voucher_references(audit,plan)
    token=_allowed.set({("Stock Reconciliation",parent.name)}|{(r["voucher_type"],r["voucher_name"]) for r in refs})
    success=False
    try:
        def restore(a,p):
            cancel_parent=frappe.get_doc("Stock Reconciliation",parent.name)
            cancel_parent.workflow_state="Cancelled"
            cancel_parent.cancel()
            _restore(a,p,records,reason)
            if fail_after_restore:
                raise RuntimeError("Injected cancellation failure after restoration")
        def verify(a,p):
            if frappe.db.get_value("Stock Reconciliation",parent.name,"docstatus")!=2:
                raise ValueError("Parent not cancelled")
        close.cancel_audit(parent.name,reason,lambda a,p:([],[]),restore,verify)
        result={item:published.read(item,audit.warehouse) for item in records}
        for row in plan["main_items"]:
            state=result[row["item_code"]]
            if state["locations"]!=previous_distribution(row):
                raise ValueError("Restored reader quantity mismatch")
        success=True
        return result
    finally:
        _allowed.reset(token)
        if not persistent or not success:
            frappe.db.rollback(save_point=sp)
