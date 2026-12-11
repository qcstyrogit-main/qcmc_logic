"""Rollback-only tracked shortage close, tied to a sealed reviewed reservation.

No whitelisted posting endpoint, no commits. Only single-direction shortages
with a single exact source location per identity; no excess or redistribution.
"""
from contextvars import ContextVar
from collections import defaultdict
from decimal import Decimal
from uuid import uuid4
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect,shortage_contract,verify_issue
from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
from qcmc_logic.physical_count_tracked_native_movement_v2 import serial_list

_ctx=ContextVar("pcv2_tracked_shortage_rehearsal",default=None)

def authorization(doc,method,touches):
    ctx=_ctx.get()
    if not ctx or doc is not ctx["doc"]:return False
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled() or method!=ctx["method"]:
        raise ValueError("Tracked close authorization mismatch")
    if doc.doctype!="Stock Entry" or doc.purpose!="Material Issue" or doc.stock_entry_type!="Material Issue" or len(doc.items)!=1:
        raise ValueError("Tracked close document footprint mismatch")
    row=doc.items[0]
    if (row.item_code!=ctx["item"] or row.s_warehouse!=ctx["warehouse"] or row.t_warehouse
        or row.location!=ctx["location"] or quantity(row.transfer_qty)!=ctx["qty"]
        or (row.batch_no or "")!=ctx["batch"] or serial_list(row.serial_no)!=([ctx["serial"]] if ctx["serial"] else [])
        or doc.pick_list!=ctx["pick"] or touches!={(ctx["warehouse"],ctx["item"],None)}):
        raise ValueError("Tracked close exact identity or location mismatch")
    from qcmc_logic.physical_count_movement_guard_v2 import check_touches
    expected=set() if ctx.get("persistent_cancel") and method=="before_cancel" else {"Tracked:"+ctx["session"]}
    if {r["reconciliation"] for r in check_touches(touches)}!=expected:
        raise ValueError("Matching exclusive tracked reservation required")
    return True

def _scope(s):
    matches=[r for r in reserved.active(s.warehouse) if r.capture_session==s.name]
    if len(matches)!=1 or matches[0].item!=s.item or matches[0].baseline_sha256!=s.baseline_sha256:
        raise ValueError("Matching active tracked reservation required")
    if registry.movement_conflicts(s.warehouse,s.item)!=["Tracked:"+s.name]:
        raise ValueError("Another reservation blocks tracked closing")

def _verify_gl(doc,delta):
    def totals(rows):
        result=defaultdict(Decimal)
        for r in rows:
            result[(r.get("account"),r.get("cost_center") or "")]+=quantity(r.get("debit") or 0)-quantity(r.get("credit") or 0)
        return result
    rows=frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":doc.name,"is_cancelled":0},fields=["account","cost_center","debit","credit"])
    if abs(delta)>Decimal("0.01") and not rows:raise ValueError("Missing tracked adjustment GL")
    if abs(sum((quantity(r.debit)-quantity(r.credit) for r in rows),Decimal(0)))>Decimal("0.01") or abs(sum((quantity(r.debit) for r in rows),Decimal(0))-abs(delta))>Decimal("0.01"):
        raise ValueError("Tracked adjustment GL totals mismatch")
    actual,expected=totals(rows),totals(doc.get_gl_entries(doc.get_inventory_account_map()))
    if any(abs(actual[k]-expected[k])>Decimal("0.01") for k in set(actual)|set(expected)):
        raise ValueError("Tracked adjustment GL account or cost center mismatch")

def _balances(state):
    return {(r["batch"],r["serial"],r["location"]):quantity(r["quantity"]) for r in state["identity_balances"]}

def rehearse(session_id,warehouse,expected_digest,expense_account,cost_center,*,fail_after_post=False,after_publication=None,after_restore=None,fail_after_publication=False):
    """Actually submit and reverse verified shortages; always rollback."""
    return _execute(session_id,warehouse,expected_digest,expense_account,cost_center,fail_after_post=fail_after_post,after_publication=after_publication,after_restore=after_restore,fail_after_publication=fail_after_publication)

def _execute(session_id,warehouse,expected_digest,expense_account,cost_center,*,persistent=False,fail_after_post=False,after_publication=None,after_restore=None,fail_after_publication=False,fail_after_release=False):
    if persistent:
        from qcmc_logic.physical_count_tracked_persistent_v2 import enabled
        if not enabled():raise frappe.PermissionError("Persistent tracked close disabled")
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled():
        raise frappe.PermissionError("Local tracked rehearsal only")
    actor,s,original,corrections,decisions,rows,plan,current,digest=review._context(session_id,warehouse)
    _scope(s)
    from qcmc_logic.physical_count_tracked_operational_v2 import covered,predecessor
    link=predecessor(s.item,warehouse) if persistent else None
    if not persistent and covered(warehouse,s.item):raise ValueError("Existing tracked publication requires persistent generation")
    if not current or digest!=expected_digest or not decisions or decisions[-1]["decision"]!="Reviewed" or decisions[-1]["plan_digest"]!=digest:
        raise ValueError("Current independently reviewed tracked plan required")
    if quantity(plan["excess_qty"]) or quantity(plan["redistribution_qty"]) or not quantity(plan["shortage_qty"]):
        raise ValueError("Only exact tracked shortage plans are supported")
    before=inspect(s.item,warehouse);before_loc=ownership(s.item,warehouse,include_evidence=True)
    if plan["valuation_preview"].get("evidence_sha256")!=before["evidence_sha256"]:
        raise ValueError("Verified tracked valuation preview required")
    meta=frappe.db.get_value("Item",s.item,["stock_uom","valuation_method"],as_dict=True)
    if meta.valuation_method!="FIFO":raise ValueError("Only verified native tracked FIFO is supported")
    company=frappe.db.get_value("Warehouse",warehouse,"company")
    if not frappe.db.exists("Account",{"name":expense_account,"company":company,"is_group":0,"root_type":"Expense"}) or not frappe.db.exists("Cost Center",{"name":cost_center,"company":company,"is_group":0}):
        raise ValueError("Valid expense account and cost center required")
    adjustments=[]
    for r in plan["identities"]:
        if not quantity(r["shortage_qty"]):continue
        changes=r["location_changes"]
        if len(changes)!=1 or quantity(changes[0]["delta"])!=-quantity(r["shortage_qty"]):
            raise ValueError("One exact shortage location per identity required")
        adjustments.append((r["batch"],r["serial"],changes[0]["location"],quantity(r["shortage_qty"])))
    if len(adjustments)>100:raise ValueError("Tracked rehearsal voucher limit exceeded")
    desired={(r["batch"],r["serial"],r["location"]):quantity(r["effective"]) for r in rows if quantity(r["effective"])}
    sp="pcv2_tracked_close_"+uuid4().hex
    frappe.db.savepoint(sp)
    posted=[];value=before;refs=[];success=False
    try:
        for b,serial,loc,q in adjustments:
            from qcmc_logic.physical_count_tracked_native_legs_v2 import issue
            d,pick,ctx,contract,after=issue(s,warehouse,meta,company,b,serial,loc,q,expense_account,cost_center,value)
            posted.append((d,pick,ctx));refs.append({"voucher":d.name,"pick_list":pick.name,"contract":contract})
            value=after
        if _balances(ownership(s.item,warehouse))!=desired:raise ValueError("Tracked closing location distribution mismatch")
        if fail_after_post:raise RuntimeError("Injected tracked post failure")
        from qcmc_logic import physical_count_tracked_shortage_publication_v2 as publication
        from qcmc_logic import physical_count_tracked_publication_v2 as pub
        sha=publication.publish(s,actor,digest,decisions[-1]["record_id"],posted,refs,before_loc,before,persistent=persistent,predecessor=link)
        assert pub.read(s.name)["publication_sha256"]==sha
        if after_publication:after_publication(s.name)
        if fail_after_publication:raise RuntimeError("Injected tracked shortage publication failure")
        if persistent:
            from qcmc_logic.physical_count_tracked_persistent_v2 import release_closed
            release_closed(s,actor,sha)
            if fail_after_release:raise RuntimeError("Injected tracked release failure")
            success=True
            return {"session_id":s.name,"state":"Closed","publication_sha256":sha,"native_vouchers":refs,
                "rollback_only":False,"reservation_released":True,"replayed":False}
        # Reversal while scope is still held; no external movement can interleave.
        for d,pick,ctx in reversed(posted):
            token=_ctx.set({**ctx,"method":"before_cancel"})
            try:d.cancel()
            finally:_ctx.reset(token)
            pick.reload()
            token=_ctx.set({**ctx,"doc":pick,"method":"before_cancel"})
            try:pick.cancel()
            finally:_ctx.reset(token)
            gl=frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},
                fields=["account","cost_center","debit","credit"])
            totals=defaultdict(Decimal)
            for g in gl:totals[(g.account,g.cost_center or "")]+=quantity(g.debit)-quantity(g.credit)
            if any(abs(v)>Decimal("0.01") for v in totals.values()):
                raise ValueError("Tracked cancellation GL account totals not restored")
        restored=inspect(s.item,warehouse)
        if restored["identities"]!=before["identities"] or restored["stock_value"]!=before["stock_value"] or _balances(ownership(s.item,warehouse))!=_balances(before_loc):
            raise ValueError("Tracked cancellation failed to restore identity ownership or values")
        publication.restore(s,actor)
        if pub.read(s.name)["state"]!="Restored":raise ValueError("Tracked shortage restoration failed")
        if after_restore:after_restore(s.name)
        return {"publication_verified":True,"restoration_verified":True,"session_id":s.name,"review_digest":digest,"native_vouchers":refs,"original_value":before["stock_value"],
            "adjusted_value":value["stock_value"],"restored_value":restored["stock_value"],"rollback_only":True,
            "reservation_released":False,"posting_authorized":False}
    finally:
        if not success:frappe.db.rollback(save_point=sp)
