"""ERP-Local integrated V2 lifecycle, with no submitted stock."""
from uuid import uuid4
from unittest.mock import patch
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic import physical_count_lifecycle_v2 as lifecycle
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic.api import physical_count_cost_review_v2 as review
from qcmc_logic.inventory_balance_v2 import inspect_items

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    original=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    wh,item,loc=original.set_warehouse,"EIEHB1BL50","B3GFAR2L1C1"
    uom=frappe.db.get_value("Item",item,"stock_uom")
    doctypes=(registry.DOCTYPE,baseline.DOCTYPE,sessions.DOCTYPE,journal.DOCTYPE)
    before=tuple(frappe.db.count(d) for d in doctypes)
    name=None;checks=[]
    def reject(fn,message):
        try: fn()
        except ValueError as exc:
            assert message.lower() in str(exc).lower(),str(exc)
        else: raise AssertionError("Expected rejection: "+message)
    try:
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=original.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1;doc.workflow_state="Draft"
        doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=original.expense_account,original.cost_center
        doc.append("items",{"item_code":item,"warehouse":wh,"qty":7549860,
                            "valuation_rate":172.91272019,"stock_uom":uom})
        doc.insert(ignore_permissions=True);name=doc.name
        with patch.object(registry,"_enabled",return_value=True):
            args=(name,wh,"Partial Count",[{"item":item}])
            reject(lambda:lifecycle.start(name,wh,"Partial Count",[{"location":loc}]),"explicit item")
            assert not frappe.db.exists(registry.DOCTYPE,{"reconciliation":name})
            checks.append("unsupported_scope_no_reservation")
            with patch.object(baseline,"capture",side_effect=ValueError("intentional capture failure")):
                reject(lambda:lifecycle.start(*args),"intentional capture failure")
            assert not frappe.db.exists(registry.DOCTYPE,{"reconciliation":name})
            checks.append("failed_capture_rolls_back_reservation")
            first=lifecycle.start(*args)
            assert first["created"] and first["baseline_created"]
            second=lifecycle.start(*args)
            assert not second["created"] and not second["baseline_created"] and second["cutoff"]==first["cutoff"]
            checks.append("atomic_start_and_idempotency")
            from qcmc_logic.api import stock_reconciliation as legacy
            for attempt in (
                lambda:legacy._ensure_pcount_open_for_scanning(doc),
                lambda:legacy.upload_pcount_submission(name,[{"itemCode":item}],str(uuid4())),
                lambda:legacy.add_manual_pcount_row(name,item,loc,1),
            ):
                try:
                    attempt()
                except legacy.PhysicalCountNotOpen as exc:
                    assert "V2 count journal" in str(exc)
                else:
                    raise AssertionError("Legacy submission accepted")
            assert not frappe.db.exists("Physical Count Submission",{"reconciliation":name})
            checks.append("legacy_entry_points_rejected")
            state=inspect_items(wh,[item])[item]
            assert state["warehouse_qty"]==7549860 and state["overallocated_qty"]==234000
            assert state["negative_locations"]["B4MB3L23"]==-14000
            checks.append("signed_projection_preserves_discrepancy")
            sid,eid=str(uuid4()),str(uuid4())
            sessions.open_session(name,wh,sid,"LIFECYCLE-TEST")
            entry={"identity":{"item":item,"warehouse":wh,"location":loc},
                   "event":{"event_id":eid,"action":"RECOUNT","source":"Scanner",
                            "quantity":0,"expected_previous":0,"uom":uom,"reason":"Verified empty"}}
            sessions.sync_events(name,wh,sid,[entry],pending=0)
            sessions.finalize_session(name,wh,sid,[eid],0)
            doc.reload();doc.workflow_state="For Recon";doc.save(ignore_permissions=True)
            checks.append("start_count_sync_forward_connected")
            with patch.object(review,"_participants",return_value={"independent-test-counter"}):
                result=lifecycle.close_preflight(name)
                codes={r["code"] for r in result["blockers"]}
                assert {"EXISTING_INVENTORY_DISCREPANCY","CURRENT_INVENTORY_DISCREPANCY","UNCOUNTED_IN_SCOPE"}<=codes
                assert result["plan"] is None and not result["posting_authorized"]
                assert result["location_discrepancies"][item]["required_location_net_change"]==-234000
                assert result["location_discrepancies"][item]["negative_locations"]["B4MB3L23"]==-14000
                checks.append("actual_discrepancy_requirements_reported")
                assert frappe.db.get_value("Stock Reconciliation",name,"docstatus")==0
                checks.append("preflight_blocks_actual_discrepancy")
            assert frappe.db.get_value("Stock Reconciliation",name,"workflow_state")=="For Recon"
            assert frappe.db.get_value(registry.DOCTYPE,name,"reservation_state")=="Active"
            checks.append("no_early_release_or_posting")
    finally:
        frappe.db.rollback()
    assert tuple(frappe.db.count(d) for d in doctypes)==before
    assert name and not frappe.db.exists("Stock Reconciliation",name)
    assert frappe.db.get_value("Stock Reconciliation",original.name,"docstatus")==0
    return {"passed":len(checks),"checks":checks,"rollback_verified":True,
        "independent_reviewer_simulated":True,"feature_enabled":False,"posting_authorized":False}
