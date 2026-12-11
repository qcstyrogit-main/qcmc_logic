"""Rollback-only ERP-Local review test. Independent reviewer simulated only
for successful writes; actual same-user rejection is tested first."""
from uuid import uuid4
from unittest.mock import patch
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic.api import physical_count_cost_review_v2 as api
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    original=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    wh,item,loc=original.set_warehouse,"EIEHB1BL50","B3GFAR2L1C1"
    uom=frappe.db.get_value("Item",item,"stock_uom")
    doctypes=(api.DOCTYPE,journal.DOCTYPE,registry.DOCTYPE,baseline.DOCTYPE)
    before=tuple(frappe.db.count(d) for d in doctypes)
    checks=[];name=None
    def reject(fn,cls,expected):
        try:
            fn()
        except cls as exc:
            assert expected.lower() in str(exc).lower(),str(exc)
        else:
            raise AssertionError("Expected rejection")
    try:
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=original.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1
        doc.workflow_state="Draft"
        doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=original.expense_account,original.cost_center
        doc.append("items",{"item_code":item,"warehouse":wh,"qty":7549860,
                            "valuation_rate":172.91272019,"stock_uom":uom})
        doc.insert(ignore_permissions=True)
        name=doc.name
        with patch.object(registry,"_enabled",return_value=True):
            registry.reserve_scope(name,CountScope(wh,Mode.PARTIAL,(Selector(item=item),)))
            baseline.capture(name,wh)
            entry={"identity":{"item":item,"warehouse":wh,"location":loc},
                "event":{"event_id":str(uuid4()),"action":"ADD","source":"Manual",
                         "quantity":10,"expected_previous":0,"uom":uom}}
            journal.record(name,wh,[entry])
            reject(lambda:api.review(name),ValueError,"For Recon")
            checks.append("draft_review_rejected")
            doc.reload()
            doc.workflow_state="For Recon"
            doc.save(ignore_permissions=True)
            reject(lambda:api.review(name),frappe.PermissionError,"Independent")
            checks.append("actual_same_actor_rejected")
            original_json=frappe.db.get_value(journal.DOCTYPE,entry["event"]["event_id"],"event_json")
            with patch.object(api,"_participants",return_value={"independent-test-counter"}):
                data=api.review(name)
                assert data["event_count"]==1
                assert data["main_items"][0]["overallocated"]=="234000"
                assert data["main_items"][0]["target_qty"] is None
                checks.append("actual_baseline_discrepancy_blocked")
                eid=str(uuid4())
                args=(name,eid,item,loc,"10","0","Verified empty")
                assert api.record_correction(*args)["recorded"]
                assert api.record_correction(*args)["replayed"]
                checks.append("explicit_zero_and_retry")
                reject(lambda:api.record_correction(name,str(uuid4()),item,loc,"10","1","Stale"),ValueError,"refresh")
                reject(lambda:api.record_correction(name,str(uuid4()),item,loc,"0","1",""),ValueError,"reason")
                checks.append("stale_and_missing_reason_rejected")
                missed="B3GFAR2L1C10"
                api.record_correction(name,str(uuid4()),item,missed,None,"5","Independently counted")
                data=api.review(name)
                index={r["location"]:r for r in data["details"]}
                assert index[loc]["original"]=="10" and index[loc]["approved"]=="0"
                assert index[missed]["original"] is None and index[missed]["approved"]=="5"
                assert index[missed]["correction"]["kind"]=="Missed Count"
                assert frappe.db.get_value(journal.DOCTYPE,entry["event"]["event_id"],"event_json")==original_json
                assert data["correction_count"]==2
                checks.append("missed_count_and_original_immutable")
                assert not data["posting_authorized"]
                checks.append("posting_not_authorized")
    finally:
        frappe.db.rollback()
    assert tuple(frappe.db.count(d) for d in doctypes)==before
    assert name and not frappe.db.exists("Stock Reconciliation",name)
    assert frappe.db.get_value("Stock Reconciliation",original.name,"docstatus")==0
    return {"passed":len(checks),"checks":checks,"rollback_verified":True,
            "reviewer_independence_simulated_for_success":True,"feature_enabled":False}
