"""Actual approved known-batch receipt and allocation rehearsal, always rollback."""
from contextvars import ContextVar
from collections import defaultdict
from decimal import Decimal
from uuid import uuid4
import frappe
from frappe.utils import nowdate,nowtime,now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic.physical_count_tracked_excess_v2 import approved
from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _verify_gl,_balances
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect,verify_receipt
from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
from qcmc_logic.inventory_balance_v2 import quantity

_ctx=ContextVar("pcv2_tracked_excess",default=None)

def authorization(doc,method,touches):
    ctx=_ctx.get()
    if not ctx or doc is not ctx["doc"]:return False
    p=ctx["approval"];q=quantity(p["qty"])
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled() or method!=ctx["method"]:
        raise ValueError("Tracked receipt authorization mismatch")
    if doc.doctype=="Stock Entry":
        if doc.purpose!="Material Receipt" or doc.stock_entry_type!="Material Receipt" or len(doc.items)!=1:
            raise ValueError("Tracked receipt footprint mismatch")
        r=doc.items[0]
        if r.item_code!=p["item"] or r.s_warehouse or r.t_warehouse!=p["warehouse"] or quantity(r.transfer_qty)!=q or (r.batch_no or "")!=p["batch"] or (r.serial_no or "").strip()!=p.get("serial","") or quantity(r.basic_rate)!=quantity(p["rate"]) or r.expense_account!=p["expense_account"] or r.cost_center!=p["cost_center"] or touches!={(p["warehouse"],p["item"],None)}:
            raise ValueError("Tracked receipt exact identity or valuation mismatch")
    elif doc.doctype=="Storage Allocation":
        if doc.warehouse!=p["warehouse"] or len(doc.locations)!=1 or len(doc.items)!=1 or doc.status!="Completed":
            raise ValueError("Tracked receipt allocation footprint mismatch")
        r=doc.locations[0];i=doc.items[0]
        if r.item_code!=p["item"] or i.item_code!=p["item"] or r.actual_location!=p["location"] or quantity(r.actual_qty)!=q or quantity(i.qty)!=q or r.source_doctype!="Stock Entry" or r.source_document!=ctx["receipt"] or r.source_row!=ctx["source_row"] or r.status!="VERIFIED" or touches!={(p["warehouse"],p["item"],p["location"])}:
            raise ValueError("Tracked receipt allocation identity mismatch")
    else:raise ValueError("Unsupported tracked receipt document")
    from qcmc_logic.physical_count_movement_guard_v2 import check_touches
    expected=set() if ctx.get("persistent_cancel") and method=="before_cancel" else {"Tracked:"+p["session_id"]}
    if {r["reconciliation"] for r in check_touches(touches)}!=expected:
        raise ValueError("Matching exclusive tracked reservation required")
    return True

def _operate(doc,method,p,**refs):
    token=_ctx.set({"doc":doc,"method":method,"approval":p,**refs})
    try:
        if method=="before_submit":doc.submit()
        else:doc.cancel()
    finally:_ctx.reset(token)

def rehearse(session_id,warehouse,approval_id,expected_digest,*,fail_after_receipt=False,fail_after_allocation=False,fail_after_publication=False,after_restore=None,after_publication=None):
    return _execute(session_id,warehouse,approval_id,expected_digest,fail_after_receipt=fail_after_receipt,fail_after_allocation=fail_after_allocation,fail_after_publication=fail_after_publication,after_restore=after_restore,after_publication=after_publication)

def _execute(session_id,warehouse,approval_id,expected_digest,*,persistent=False,fail_after_receipt=False,fail_after_allocation=False,fail_after_publication=False,after_restore=None,after_publication=None,fail_after_release=False):
    if persistent:
        from qcmc_logic.physical_count_tracked_persistent_v2 import enabled
        if not enabled():raise frappe.PermissionError("Persistent tracked close disabled")
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled():raise frappe.PermissionError("Local tracked rehearsal only")
    actor,s,rows,before,contract,p=approved(session_id,warehouse,approval_id,expected_digest)
    from qcmc_logic import physical_count_tracked_publication_v2 as publication
    from qcmc_logic.physical_count_tracked_operational_v2 import covered,predecessor
    link=predecessor(s.item,warehouse) if persistent else None
    if not persistent and covered(warehouse,s.item):raise ValueError("Existing tracked publication requires persistent generation")
    before_loc=ownership(s.item,warehouse,include_evidence=True)
    previous=_balances(before_loc)
    desired={(r["batch"],r["serial"],r["location"]):quantity(r["effective"]) for r in rows if quantity(r["effective"])}
    uom=frappe.db.get_value("Item",s.item,"stock_uom")
    company=frappe.db.get_value("Warehouse",warehouse,"company")
    q=float(contract["quantity"])
    sp="pcv2_tracked_excess_"+uuid4().hex
    frappe.db.savepoint(sp)
    success=False
    try:
        from qcmc_logic.physical_count_tracked_native_legs_v2 import receipt
        d,a,after=receipt(s,warehouse,uom,company,before,contract,p,fail_after_receipt=fail_after_receipt)
        if _balances(ownership(s.item,warehouse))!=desired:raise ValueError("Tracked receipt final location mismatch")
        if fail_after_allocation:raise RuntimeError("Injected tracked allocation failure")
        sha=publication.publish_receipt(s,p,actor,d,a,before_loc,before,persistent=persistent,predecessor=link)
        checkpoint=publication.read(s.name)
        if checkpoint["state"]!="Published" or checkpoint["publication_sha256"]!=sha:
            raise ValueError("Tracked publication read failed")
        if after_publication:after_publication(s.name)
        if fail_after_publication:raise RuntimeError("Injected tracked publication failure")
        if persistent:
            from qcmc_logic.physical_count_tracked_persistent_v2 import release_closed
            release_closed(s,actor,sha)
            if fail_after_release:raise RuntimeError("Injected tracked receipt release failure")
            success=True
            return {"session_id":s.name,"publication_sha256":sha,"voucher":d.name,"allocation":a.name,"rollback_only":False}
        # Native reversal with exact cancelled receipt/allocation audit.
        a.reload();_operate(a,"before_cancel",p,receipt=d.name,source_row=d.items[0].name)
        d.reload();_operate(d,"before_cancel",p)
        restored=inspect(s.item,warehouse)
        if restored["identities"]!=before["identities"] or restored["stock_value"]!=before["stock_value"] or restored["quantity"]!=before["quantity"]:
            raise ValueError("Tracked receipt reversal did not restore native balances")
        gl=frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},fields=["account","cost_center","debit","credit"])
        totals=defaultdict(Decimal)
        for g in gl:totals[(g.account,g.cost_center or "")]+=quantity(g.debit)-quantity(g.credit)
        if any(abs(v)>Decimal("0.01") for v in totals.values()):raise ValueError("Tracked receipt reversal GL mismatch")
        publication.restore_receipt(s,actor)
        checkpoint=publication.read(s.name)
        if checkpoint["state"]!="Restored" or _balances(ownership(s.item,warehouse))!=previous:
            raise ValueError("Tracked cancellation location restoration failed")
        if after_restore:after_restore(s.name)
        result={"publication_verified":True,"restoration_verified":True,"voucher":d.name,"allocation":a.name,"original_value":before["stock_value"],"adjusted_value":after["stock_value"],
            "restored_value":restored["stock_value"],"rollback_only":True,"posting_authorized":False}
    finally:
        if not success:frappe.db.rollback(save_point=sp)
    if _balances(ownership(s.item,warehouse))!=previous:raise ValueError("Rollback did not restore tracked location ownership")
    return result
