"""Atomic mixed tracked rehearsal. Explicit approval binds every native leg.
No posting endpoint, publication, release or commit. Always rolls back.
"""
from collections import defaultdict
from decimal import Decimal
from uuid import uuid4
import frappe
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_tracked_native_legs_v2 as legs
from qcmc_logic import physical_count_tracked_redistribution_v2 as relocation
from qcmc_logic import physical_count_tracked_close_rehearsal_v2 as issue_service
from qcmc_logic import physical_count_tracked_receipt_rehearsal_v2 as receipt_service
from qcmc_logic.physical_count_tracked_operational_v2 import covered
from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect,receipt_contract,shortage_contract
from qcmc_logic.physical_count_tracked_redistribution_plan_v2 import split
from qcmc_logic.physical_count_tracked_review_plan_v2 import fmt
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.patches.add_physical_count_v2_tracked_excess import DOCTYPE

def candidate(session_id,warehouse,expected_digest,expense_account,cost_center,rates,reason):
    actor,s,original,corrections,decisions,rows,plan,current,digest=review._context(session_id,warehouse)
    issue_service._scope(s)
    if not current or digest!=expected_digest or not decisions or decisions[-1]["decision"]!="Reviewed" or decisions[-1]["plan_digest"]!=digest:raise ValueError("Current independently reviewed tracked plan required")
    p=split(plan)
    if sum(bool(p[k]) for k in ("transfers","shortages","excesses"))<2 or sum(len(p[k]) for k in ("transfers","shortages","excesses"))>100:raise ValueError("Mixed adjustment requires multiple leg types, at most 100 legs")
    if covered(warehouse,s.item):
        from qcmc_logic.physical_count_tracked_operational_v2 import predecessor
        predecessor(s.item,warehouse)
    sku=frappe.get_doc("Item",s.item)
    if sku.valuation_method!="FIFO":raise ValueError("Verified tracked FIFO required")
    company=frappe.db.get_value("Warehouse",warehouse,"company")
    if not frappe.db.exists("Account",{"name":expense_account,"company":company,"is_group":0,"root_type":"Expense","disabled":0}) or not frappe.db.exists("Cost Center",{"name":cost_center,"company":company,"is_group":0,"disabled":0}):raise ValueError("Valid adjustment account and cost center required")
    before=inspect(s.item,warehouse)
    if before["evidence_sha256"]!=plan["valuation_preview"].get("evidence_sha256"):raise ValueError("Verified valuation required")
    reason=review._reason(reason)
    if not isinstance(rates,dict) or set(rates)!={r["batch"] for r in p["excesses"]}:raise ValueError("Exact excess batch rates required")
    if any(r["serial"] or not r["batch"] for r in p["excesses"]):raise ValueError("Unknown serial investigation required")
    contracts=[]
    for r in p["excesses"]:
        contract=receipt_contract(before,r["batch"],"",r["qty"],rates[r["batch"]],reason)
        contracts.append({**r,"rate":fmt(contract["rate"]),"value_delta":fmt(contract["value_delta"])})
    shortage_values=[fmt(shortage_contract(before,r["batch"],r["serial"],r["qty"])["value_delta"]) for r in p["shortages"]]
    payload={"kind":"mixed","session_id":s.name,"item":s.item,"warehouse":warehouse,"plan_digest":digest,"decision_id":decisions[-1]["record_id"],
        "valuation_sha256":before["evidence_sha256"],"transfers":p["transfers"],"shortages":[{**r,"value_delta":v} for r,v in zip(p["shortages"],shortage_values,strict=True)],
        "excesses":contracts,"expense_account":expense_account,"cost_center":cost_center,"reason":reason}
    return actor,s,sku,company,rows,before,payload

def approve(session_id,warehouse,approval_id,expected_digest,expense_account,cost_center,rates,reason):
    actor,s,sku,company,rows,before,p=candidate(session_id,warehouse,expected_digest,expense_account,cost_center,rates,reason)
    p.update(record_id=review._uuid(approval_id),reviewer=actor)
    records=review._records(DOCTYPE,s)
    if review._retry(records,p):return {"record_id":p["record_id"],"replayed":True,"posting_authorized":False}
    review._store(DOCTYPE,s,p,records)
    return {"record_id":p["record_id"],"replayed":False,"posting_authorized":False}

def approved(session_id,warehouse,approval_id,expected_digest):
    actor=review.journal._access(warehouse,"Stock Manager")
    s=review.journal._row(session_id,warehouse)
    records=review._records(DOCTYPE,s)
    if not records or records[-1]["record_id"]!=review._uuid(approval_id) or records[-1].get("kind")!="mixed":raise ValueError("Latest mixed adjustment approval required")
    p=records[-1]
    result=candidate(session_id,warehouse,expected_digest,p["expense_account"],p["cost_center"],{r["batch"]:r["rate"] for r in p["excesses"]},p["reason"])
    if {k:v for k,v in p.items() if k not in ("record_id","reviewer")}!=result[-1]:raise ValueError("Mixed adjustment approval stale")
    return result

def _cancelled(d):
    if d.docstatus!=2 or frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0}):raise ValueError("Mixed reversal retained active stock ledger")
    gl=defaultdict(Decimal)
    for g in frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},fields=["account","cost_center","debit","credit"]):
        gl[(g.account,g.cost_center or "")]+=quantity(g.debit)-quantity(g.credit)
    if any(abs(v)>Decimal("0.01") for v in gl.values()):raise ValueError("Mixed reversal GL mismatch")

def rehearse(session_id,warehouse,approval_id,expected_digest,*,fail_after=None):
    return _execute(session_id,warehouse,approval_id,expected_digest,fail_after=fail_after)

def _execute(session_id,warehouse,approval_id,expected_digest,*,persistent=False,fail_after=None):
    if persistent:
        from qcmc_logic.physical_count_tracked_persistent_v2 import enabled
        if not enabled():raise frappe.PermissionError("Persistent tracked close disabled")
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled():raise frappe.PermissionError("Local mixed rehearsal only")
    actor,s,sku,company,rows,before,p=approved(session_id,warehouse,approval_id,expected_digest)
    from qcmc_logic.physical_count_tracked_operational_v2 import predecessor
    link=predecessor(s.item,warehouse) if persistent else None
    if not persistent and covered(warehouse,s.item):raise ValueError("Published mixed adjustment requires persistent generation")
    if fail_after not in (None,"transfer","issue","receipt","reversal","publication","release"):raise ValueError("Invalid failure injection")
    before_loc=ownership(s.item,warehouse,include_evidence=True)
    original=issue_service._balances(before_loc)
    desired={(r["batch"],r["serial"],r["location"]):quantity(r["effective"]) for r in rows if quantity(r["effective"])}
    employee=relocation.active_employee(actor) if p["transfers"] else None
    sp="pcv2_mixed_"+uuid4().hex
    frappe.db.savepoint(sp)
    posted=[];refs=[];value=before;success=False
    try:
        for m in p["transfers"]:
            d,t,ctx=legs.transfer(s,warehouse,sku,company,employee,actor,m,value)
            posted.append(("transfer",d,t,ctx));refs.append({"kind":"transfer","voucher":d.name,"location_transfer":t.name})
            if fail_after=="transfer":raise RuntimeError("Injected mixed transfer failure")
        for r in p["shortages"]:
            d,pick,ctx,contract,value=legs.issue(s,warehouse,sku,company,r["batch"],r["serial"],r["location"],quantity(r["qty"]),p["expense_account"],p["cost_center"],value)
            if fmt(contract["value_delta"])!=r["value_delta"]:raise ValueError("Mixed shortage approved valuation changed")
            posted.append(("issue",d,pick,{**ctx,"value_delta":r["value_delta"]}));refs.append({"kind":"issue","voucher":d.name,"pick_list":pick.name})
            if fail_after=="issue":raise RuntimeError("Injected mixed issue failure")
        for r in p["excesses"]:
            contract=receipt_contract(value,r["batch"],"",r["qty"],r["rate"],p["reason"])
            if fmt(contract["value_delta"])!=r["value_delta"]:raise ValueError("Mixed receipt approved valuation changed")
            approval={**r,"session_id":s.name,"item":s.item,"warehouse":warehouse,"expense_account":p["expense_account"],"cost_center":p["cost_center"]}
            d,a,value=legs.receipt(s,warehouse,sku.stock_uom,company,value,contract,approval)
            posted.append(("receipt",d,a,approval));refs.append({"kind":"receipt","voucher":d.name,"allocation":a.name})
            if fail_after=="receipt":raise RuntimeError("Injected mixed receipt failure")
        if issue_service._balances(ownership(s.item,warehouse))!=desired:raise ValueError("Mixed final identity ownership mismatch")
        delta=sum((quantity(r["value_delta"]) for k in ("shortages","excesses") for r in p[k]),Decimal(0))
        if value["stock_value"]!=before["stock_value"]+delta:raise ValueError("Mixed final stock value mismatch")
        from qcmc_logic import physical_count_tracked_mixed_publication_v2 as publication
        from qcmc_logic import physical_count_tracked_publication_v2 as pub
        sha=publication.publish(s,actor,p,approval_id,posted,before_loc,before,persistent=persistent,predecessor=link)
        if pub.read(s.name)["publication_sha256"]!=sha:raise ValueError("Mixed checkpoint mismatch")
        if fail_after=="publication":raise RuntimeError("Injected mixed publication failure")
        if persistent:
            from qcmc_logic.physical_count_tracked_persistent_v2 import release_closed
            release_closed(s,actor,sha)
            if fail_after=="release":raise RuntimeError("Injected mixed release failure")
            success=True
            return {"session_id":s.name,"publication_sha256":sha,"native_vouchers":refs,"rollback_only":False}
        for kind,d,child,ctx in reversed(posted):
            if kind=="receipt":
                child.reload();receipt_service._operate(child,"before_cancel",ctx,receipt=d.name,source_row=d.items[0].name)
                d.reload();receipt_service._operate(d,"before_cancel",ctx)
            elif kind=="issue":
                token=issue_service._ctx.set({**ctx,"method":"before_cancel"})
                try:d.cancel()
                finally:issue_service._ctx.reset(token)
                child.reload()
                token=issue_service._ctx.set({**ctx,"doc":child,"method":"before_cancel"})
                try:child.cancel()
                finally:issue_service._ctx.reset(token)
            else:
                child.reload();relocation._operate(child,"before_cancel",ctx)
                d.reload();relocation._operate(d,"before_cancel",ctx)
            _cancelled(d)
            if child.docstatus!=2:raise ValueError("Mixed linked document not cancelled")
            if fail_after=="reversal":raise RuntimeError("Injected mixed reversal failure")
        restored=inspect(s.item,warehouse)
        relocation._value_equal(before,restored)
        publication.restore(s,actor)
        if pub.read(s.name)["state"]!="Restored":raise ValueError("Mixed restoration checkpoint mismatch")
        result={"native_vouchers":refs,"original_qty":before["quantity"],"adjusted_qty":value["quantity"],"restored_qty":restored["quantity"],
            "original_value":before["stock_value"],"adjusted_value":value["stock_value"],"restored_value":restored["stock_value"],
            "rollback_only":True,"posting_authorized":False,"reservation_released":False}
    finally:
        if not success:frappe.db.rollback(save_point=sp)
    if issue_service._balances(ownership(s.item,warehouse))!=original:raise ValueError("Mixed rollback ownership mismatch")
    return result
