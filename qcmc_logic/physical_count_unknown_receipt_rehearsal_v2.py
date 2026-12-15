"""Rollback-only native receipt validation of a genuinely new quarantined identity.

A submitted native receipt is comparable cost evidence, not proof of acquisition.
No persistent posting, no modification to original count manifest.
"""
from decimal import Decimal
from uuid import uuid4
import frappe
from qcmc_logic import physical_count_identity_investigation_v2 as investigation
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_receipt_rehearsal_v2 as receiving
from qcmc_logic import physical_count_tracked_native_legs_v2 as legs
from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope,_balances
from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect,new_identity_contract
from qcmc_logic.physical_count_baseline_v2 import _digest,_serialize
from qcmc_logic.inventory_balance_v2 import quantity

def _absent(p):
    b,t=p["batch"],p["serial"]
    dt,key=("Serial No",t) if t else ("Batch",b)
    if frappe.db.sql("select name from "+journal._table(dt)+" where name=%s for update",(key,)):
        raise ValueError("Only genuinely unregistered identity supported")
    field="serial_no" if t else "batch_no"
    if frappe.db.sql("select name from "+journal._table("Serial and Batch Entry")+" where "+field+"=%s limit 1 for update",(key,)):
        raise ValueError("Identity already referenced by native bundle")
    # Check legacy evidence too. Serial fields can contain newline-delimited lists.
    if t:
        rows=frappe.db.sql("select name,serial_no from "+journal._table("Stock Ledger Entry")+" where serial_no is not null and locate(lower(%s),lower(serial_no))>0 limit 20001",(t,),as_dict=True)
        if len(rows)>20000:raise ValueError("Legacy serial evidence limit exceeded")
        if any(t.casefold() in {x.strip().casefold() for x in r.serial_no.splitlines()} for r in rows):
            raise ValueError("Identity already referenced by legacy ledger")
    elif frappe.db.exists("Stock Ledger Entry",{"batch_no":b}):raise ValueError("Identity already referenced by legacy ledger")

def _reference(p,decision,company):
    ref=frappe.get_doc("Stock Ledger Entry",decision["source_reference"])
    if ref.item_code!=p["item"] or ref.is_cancelled or quantity(ref.actual_qty)<=0 or ref.voucher_type!="Stock Entry" or not ref.serial_and_batch_bundle:
        raise ValueError("Comparable submitted native receipt required")
    d=frappe.get_doc("Stock Entry",ref.voucher_no)
    if d.docstatus!=1 or d.purpose!="Material Receipt" or d.company!=company:
        raise ValueError("Comparable submitted native receipt required")
    bundle=frappe.get_doc("Serial and Batch Bundle",ref.serial_and_batch_bundle)
    if bundle.docstatus!=1 or bundle.is_cancelled or bundle.item_code!=p["item"] or bundle.voucher_no!=d.name or bundle.voucher_detail_no!=ref.voucher_detail_no or bundle.warehouse!=ref.warehouse or not bundle.entries:
        raise ValueError("Comparable receipt bundle mismatch")
    rate=quantity(decision["proposed_rate"])
    if any(e.is_cancelled or quantity(e.qty)<=0 or quantity(e.stock_value_difference)!=quantity(e.qty)*rate for e in bundle.entries) or sum((quantity(e.qty) for e in bundle.entries),Decimal(0))!=quantity(ref.actual_qty) or quantity(ref.stock_value_difference)!=quantity(ref.actual_qty)*rate:
        raise ValueError("Proposed rate differs from comparable native receipt")
    return rate

def rehearse(session_id,warehouse,observation_id,decision_id,expense_account,cost_center,*,fail_after=None,acquisition_approval=None,persistent_close=False):
    if persistent_close:
        from qcmc_logic.physical_count_unknown_persistent_v2 import enabled,_manifest
        from qcmc_logic.physical_count_identity_acquisition_v2 import approved
        if not enabled() or not acquisition_approval:raise frappe.PermissionError("Persistent unknown identity close disabled")
        if approved(session_id,warehouse,acquisition_approval["record_id"])!=acquisition_approval:raise ValueError("Acquisition approval mismatch")
    actor,s=investigation._manager(session_id,warehouse)
    _scope(s)
    if s.capture_state!="Open":raise ValueError("Open quarantined count required")
    if fail_after not in (None,"master","receipt","allocation","reversal","publication","release"):raise ValueError("Invalid failure injection")
    base=journal._base(s);journal.verify_current(base)
    pbase=base["payload"]
    if pbase["batch_required"]==pbase["serial_required"]:raise ValueError("Batch-only or serial-only item required")
    # Restrict this isolated receipt to unchanged known inventory.
    counted=journal.replay(base,journal._events(s),active_locations=journal._locations(warehouse))
    if counted["missing_count"] or any(quantity(r["variance"]) for r in counted["details"]):
        raise ValueError("Complete unchanged known count required for standalone receipt")
    obs,dec,latest=investigation._status(s)
    p=next((r for r in obs if r["record_id"]==journal._uuid(observation_id)),None)
    if not p:raise ValueError("Unknown observation")
    decision=latest.get(p["record_id"])
    if not decision or decision["record_id"]!=journal._uuid(decision_id) or decision["decision"]!="Potential excess":
        raise ValueError("Latest independent potential excess decision required")
    if any(r["record_id"]!=p["record_id"] and (not latest.get(r["record_id"]) or latest[r["record_id"]]["decision"]!="Erroneous observation") for r in obs):
        raise ValueError("Other unresolved identity observations")
    for r in obs:
        current=investigation.evidence(r)
        if _digest(_serialize(current))!=latest[r["record_id"]]["evidence_sha256"]:raise ValueError("Identity investigation evidence changed")
    if investigation.evidence(p)["status"]!="Unregistered identity":raise ValueError("Only genuinely unregistered identity supported")
    company=frappe.db.get_value("Warehouse",warehouse,"company")
    if not frappe.db.exists("Account",{"name":expense_account,"company":company,"is_group":0,"root_type":"Expense","disabled":0}) or not frappe.db.exists("Cost Center",{"name":cost_center,"company":company,"is_group":0,"disabled":0}):raise ValueError("Valid adjustment account and cost center required")
    sku=frappe.get_doc("Item",s.item)
    if sku.valuation_method!="FIFO":raise ValueError("Verified tracked FIFO required")
    rate=_reference(p,decision,company)
    before=inspect(s.item,warehouse);before_loc=ownership(s.item,warehouse,include_evidence=True);original=_balances(before_loc)
    contract=new_identity_contract(before,p["batch"],p["serial"],p["qty"],rate,decision["reason"])
    expected={**original,(p["batch"],p["serial"],p["location"]):contract["quantity"]}
    approval={**p,"rate":str(rate),"expense_account":expense_account,"cost_center":cost_center}
    from qcmc_logic.physical_count_tracked_operational_v2 import predecessor,covered
    link=predecessor(s.item,warehouse) if persistent_close else None
    if not persistent_close and acquisition_approval and covered(warehouse,s.item):raise ValueError("Existing publication requires persistent generation")
    if persistent_close:
        body=_serialize(_manifest(s,journal._events(s),acquisition_approval))
        if s.manifest_json!=body or s.manifest_sha256!=_digest(body):raise ValueError("Counter acknowledgement required")
        if (observation_id,decision_id,expense_account,cost_center)!=(acquisition_approval["observation_id"],acquisition_approval["decision_id"],acquisition_approval["expense_account"],acquisition_approval["cost_center"]):raise ValueError("Acquisition arguments mismatch")
    sp="pcv2_unknown_receipt_"+uuid4().hex
    frappe.db.savepoint(sp)
    success=False
    try:
        _absent(p)
        from qcmc_logic.physical_count_identity_claim_v2 import claim_new
        claim_new(p)
        if fail_after=="master":raise RuntimeError("Injected unknown master failure")
        d,a,after=legs.receipt(s,warehouse,sku.stock_uom,company,before,contract,approval,new_identity=True,fail_after_receipt=fail_after=="receipt")
        if _balances(ownership(s.item,warehouse))!=expected:raise ValueError("New identity location ownership mismatch")
        positive=investigation.evidence(p)
        if positive["status"]!="Existing native stock" or quantity(positive["total_qty"])!=contract["quantity"] or quantity(positive["local_qty"])!=contract["quantity"]:
            raise ValueError("New identity native ownership mismatch")
        if fail_after=="allocation":raise RuntimeError("Injected unknown allocation failure")
        from qcmc_logic import physical_count_tracked_publication_v2 as pub
        if acquisition_approval:
            if pub.schema_ready() and frappe.db.exists(pub.PUBLICATION,s.name):raise ValueError("Existing publication")
            sha=_digest(_serialize(acquisition_approval))
            publication_sha=pub.publish_receipt(s,{**approval,"record_id":acquisition_approval["record_id"],"plan_digest":sha,"acquisition_sha256":sha},actor,d,a,before_loc,before,persistent=persistent_close,predecessor=link)
            if pub.read(s.name)["state"]!="Published":raise ValueError("Unknown receipt publication mismatch")
            if fail_after=="publication":raise RuntimeError("Injected unknown publication failure")
            if persistent_close:
                from frappe.utils import now_datetime
                from qcmc_logic.physical_count_tracked_persistent_v2 import release_closed
                frappe.db.set_value(journal.SESSION,s.name,{"capture_state":"Finalized","sealed_at":now_datetime()})
                release_closed(journal._row(s.name,warehouse),actor,publication_sha)
                if fail_after=="release":raise RuntimeError("Injected unknown release failure")
                success=True
                return {"voucher":d.name,"allocation":a.name,"publication_sha256":publication_sha,"rollback_only":False}
        a.reload();receiving._operate(a,"before_cancel",approval,receipt=d.name,source_row=d.items[0].name)
        d.reload();receiving._operate(d,"before_cancel",approval)
        from qcmc_logic.physical_count_tracked_mixed_v2 import _cancelled
        _cancelled(d)
        if a.docstatus!=2:raise ValueError("New identity allocation cancellation failed")
        restored=inspect(s.item,warehouse)
        if (restored["quantity"],restored["stock_value"],restored["identities"])!=(before["quantity"],before["stock_value"],before["identities"]):
            raise ValueError("New identity native reversal mismatch")
        if acquisition_approval:
            pub.restore_receipt(s,actor)
            if pub.read(s.name)["state"]!="Restored" or _balances(ownership(s.item,warehouse))!=original:raise ValueError("Unknown receipt restoration mismatch")
        if fail_after=="reversal":raise RuntimeError("Injected unknown reversal failure")
        result={"voucher":d.name,"allocation":a.name,"original_qty":before["quantity"],"adjusted_qty":after["quantity"],"restored_qty":restored["quantity"],"original_value":before["stock_value"],"adjusted_value":after["stock_value"],"restored_value":restored["stock_value"],"rollback_only":True,"posting_authorized":False,"acquisition_audit_verified":bool(acquisition_approval)}
    finally:
        if not success:frappe.db.rollback(save_point=sp)
    if _balances(ownership(s.item,warehouse))!=original:raise ValueError("New identity rollback ownership mismatch")
    _absent(p)
    return result
