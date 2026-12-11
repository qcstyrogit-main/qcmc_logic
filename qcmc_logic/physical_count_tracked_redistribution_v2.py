"""Rollback-only tracked location redistribution; no persistent close or API."""
from contextvars import ContextVar
from collections import defaultdict
from decimal import Decimal
from uuid import uuid4
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope,_balances
from qcmc_logic.physical_count_tracked_redistribution_plan_v2 import split
from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.physical_count_tracked_native_movement_v2 import serial_list
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.api.warehouse_workflow import active_employee

_ctx=ContextVar("pcv2_redistribution",default=None)

def authorization(doc,method,touches):
    c=_ctx.get()
    if not c or c["doc"] is not doc:return False
    m=c["move"];wh=c["warehouse"];item=c["item"];q=quantity(m["qty"])
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled() or method!=c["method"]:
        raise ValueError("Tracked redistribution authorization mismatch")
    if doc.doctype=="Stock Entry":
        if doc.purpose!="Material Transfer" or doc.stock_entry_type!="Material Transfer" or len(doc.items)!=1:raise ValueError("Redistribution native footprint mismatch")
        r=doc.items[0]
        if (r.item_code,r.s_warehouse,r.t_warehouse,r.location,r.to_location,quantity(r.transfer_qty))!=(item,wh,wh,m["source"],m["target"],q) or (r.batch_no or "")!=m["batch"] or serial_list(r.serial_no)!=([m["serial"]] if m["serial"] else []) or touches!={(wh,item,None)}:
            raise ValueError("Redistribution exact native identity mismatch")
    elif doc.doctype=="Location Transfer":
        if (doc.item_code,doc.warehouse,doc.source_location,doc.target_location,quantity(doc.quantity),doc.stock_entry)!=(item,wh,m["source"],m["target"],q,c["entry"]) or (doc.batch_no or "")!=m["batch"] or serial_list(doc.serial_nos)!=([m["serial"]] if m["serial"] else []) or touches!={(wh,item,m["source"]),(wh,item,m["target"])}:
            raise ValueError("Redistribution exact location identity mismatch")
    else:raise ValueError("Unsupported redistribution document")
    from qcmc_logic.physical_count_movement_guard_v2 import check_touches
    expected=set() if c.get("persistent_cancel") and method=="before_cancel" else {"Tracked:"+c["session"]}
    if {r["reconciliation"] for r in check_touches(touches)}!=expected:raise ValueError("Matching exclusive tracked reservation required")
    return True

def _operate(d,method,ctx):
    token=_ctx.set({**ctx,"doc":d,"method":method})
    try:
        if method=="before_submit":d.submit()
        else:d.cancel()
    finally:_ctx.reset(token)

def _value_equal(a,b):
    if a["quantity"]!=b["quantity"] or a["stock_value"]!=b["stock_value"] or a["identities"]!=b["identities"]:
        raise ValueError("Redistribution changed warehouse identity valuation")

def rehearse(session_id,warehouse,expected_digest,*,fail_after_transfer=False):
    return _execute(session_id,warehouse,expected_digest,fail_after_transfer=fail_after_transfer)

def _execute(session_id,warehouse,expected_digest,*,persistent=False,fail_after_transfer=False,fail_after_release=False):
    if persistent:
        from qcmc_logic.physical_count_tracked_persistent_v2 import enabled
        if not enabled():raise frappe.PermissionError("Persistent tracked close disabled")
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled():raise frappe.PermissionError("Local redistribution rehearsal only")
    actor,s,original,corrections,decisions,rows,plan,current,digest=review._context(session_id,warehouse)
    _scope(s)
    if not current or digest!=expected_digest or not decisions or decisions[-1]["decision"]!="Reviewed" or decisions[-1]["plan_digest"]!=digest:
        raise ValueError("Current independently reviewed tracked plan required")
    p=split(plan)
    if p["shortages"] or p["excesses"] or not p["transfers"] or len(p["transfers"])>100:raise ValueError("Only pure tracked redistribution supported")
    from qcmc_logic.physical_count_tracked_operational_v2 import covered,predecessor
    link=predecessor(s.item,warehouse) if persistent else None
    if not persistent and covered(warehouse,s.item):raise ValueError("Published redistribution requires persistent generation")
    before=valuation(s.item,warehouse)
    if plan["valuation_preview"].get("evidence_sha256")!=before["evidence_sha256"]:raise ValueError("Verified valuation required")
    before_loc=ownership(s.item,warehouse,include_evidence=True)
    loc_before=_balances(before_loc)
    desired={(r["batch"],r["serial"],r["location"]):quantity(r["effective"]) for r in rows if quantity(r["effective"])}
    company=frappe.db.get_value("Warehouse",warehouse,"company")
    sku=frappe.get_doc("Item",s.item)
    if sku.valuation_method!="FIFO":raise ValueError("Verified tracked FIFO required")
    employee=active_employee(actor)
    sp="pcv2_redistribution_"+uuid4().hex
    frappe.db.savepoint(sp)
    refs=[];posted=[];success=False
    try:
        for m in p["transfers"]:
            from qcmc_logic.physical_count_tracked_native_legs_v2 import transfer
            d,t,ctx=transfer(s,warehouse,sku,company,employee,actor,m,before)
            posted.append((d,t,ctx));refs.append({"stock_entry":d.name,"location_transfer":t.name,**m})
        if _balances(ownership(s.item,warehouse))!=desired:raise ValueError("Redistribution final ownership mismatch")
        if fail_after_transfer:raise RuntimeError("Injected tracked redistribution failure")
        from qcmc_logic import physical_count_tracked_redistribution_publication_v2 as publication
        from qcmc_logic import physical_count_tracked_publication_v2 as pub
        sha=publication.publish(s,actor,digest,decisions[-1]["record_id"],posted,before_loc,before,persistent=persistent,predecessor=link)
        if pub.read(s.name)["publication_sha256"]!=sha:raise ValueError("Redistribution checkpoint mismatch")
        if persistent:
            from qcmc_logic.physical_count_tracked_persistent_v2 import release_closed
            release_closed(s,actor,sha)
            if fail_after_release:raise RuntimeError("Injected redistribution release failure")
            success=True
            return {"session_id":s.name,"publication_sha256":sha,"native_transfers":refs,"rollback_only":False}
        for d,t,ctx in reversed(posted):
            t.reload();_operate(t,"before_cancel",ctx)
            d.reload();_operate(d,"before_cancel",ctx)
            if frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0}):raise ValueError("Cancelled redistribution retains active ledger")
            if frappe.db.get_value("Location Transfer",t.name,"docstatus")!=2 or frappe.db.get_value("Stock Entry",d.name,"docstatus")!=2:
                raise ValueError("Redistribution cancellation incomplete")
            totals=defaultdict(Decimal)
            for g in frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},fields=["account","cost_center","debit","credit"]):
                totals[(g.account,g.cost_center or "")]+=quantity(g.debit)-quantity(g.credit)
            if any(abs(v)>Decimal("0.01") for v in totals.values()):raise ValueError("Redistribution cancellation GL mismatch")
        _value_equal(before,valuation(s.item,warehouse))
        publication.restore(s,actor)
        if pub.read(s.name)["state"]!="Restored" or _balances(ownership(s.item,warehouse))!=loc_before:raise ValueError("Redistribution restoration mismatch")
        result={"session_id":s.name,"native_transfers":refs,"warehouse_qty":before["quantity"],"stock_value":before["stock_value"],
            "native_cancellation_verified":True,"rollback_only":True,"posting_authorized":False}
    finally:
        if not success:frappe.db.rollback(save_point=sp)
    if _balances(ownership(s.item,warehouse))!=loc_before:raise ValueError("Redistribution rollback ownership mismatch")
    return result
