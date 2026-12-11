"""ERP-Local dashboard verification, with rollback-only fixture."""
from uuid import uuid4
from unittest.mock import patch
from io import BytesIO
from openpyxl import load_workbook
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic.api import physical_count_dashboard_v2 as api
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    original=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    wh,item,loc=original.set_warehouse,"EIEHB1BL50","B3GFAR2L1C1"
    uom=frappe.db.get_value("Item",item,"stock_uom")
    doctypes=(registry.DOCTYPE,baseline.DOCTYPE,sessions.DOCTYPE,journal.DOCTYPE)
    before=tuple(frappe.db.count(d) for d in doctypes)
    name=None;checks=[]
    try:
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=original.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1
        doc.workflow_state="Draft"
        doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=original.expense_account,original.cost_center
        doc.append("items",{"item_code":item,"warehouse":wh,"qty":7549860,
                            "valuation_rate":172.91272019,"stock_uom":uom})
        doc.insert(ignore_permissions=True);name=doc.name
        assert not api.availability(name)["available"]
        with patch.object(registry,"_enabled",return_value=True):
            registry.reserve_scope(name,CountScope(wh,Mode.PARTIAL,(Selector(item=item),)))
            assert api.availability(name)["available"]
            empty=api.dashboard(name)
            assert empty["progress"]["coverage_percent"] is None
            checks.append("missing_baseline_not_zero")
            baseline.capture(name,wh)
            sid=str(uuid4());eid=str(uuid4())
            sessions.open_session(name,wh,sid,"DASHBOARD-TEST")
            entry={"identity":{"item":item,"warehouse":wh,"location":loc},
                   "event":{"event_id":eid,"action":"RECOUNT","source":"Scanner","quantity":0,
                            "expected_previous":0,"uom":uom,"reason":"Verified empty"}}
            sessions.sync_events(name,wh,sid,[entry],pending=2)
            data=api.dashboard(name)
            assert data["progress"]["expected_pairs"]==120
            assert data["progress"]["counted_pairs"]==1 and data["progress"]["uncounted_pairs"]==119
            assert data["scanner"]["reported_pending"]==2 and data["scanner"]["unfinalized"]==1
            assert data["event_sources"]=={"Scanner":1}
            checks.append("actual_coverage_and_scanner_pending")
            assert not data["financial_visible"] and "financial" not in data
            book=load_workbook(BytesIO(api.make_workbook(data,item=item,status="Counted")))
            assert book.sheetnames==["Summary","Count Progress","Scanner Sessions"]
            assert book["Count Progress"].max_row==2
            checks.append("draft_financial_fields_not_exposed_in_export")
            with patch.object(api,"check_warehouse_access",return_value=False):
                try: api.dashboard(name)
                except frappe.PermissionError: checks.append("warehouse_access_denied")
                else: raise AssertionError("Warehouse access bypass")
            sessions.sync_events(name,wh,sid,[entry],pending=0)
            sessions.finalize_session(name,wh,sid,[eid],0)
            doc.reload();doc.workflow_state="For Recon";doc.save(ignore_permissions=True)
            data=api.dashboard(name)
            assert not data["financial_visible"]
            assert data["scanner"]["finalized"]==1
            checks.append("participant_financial_fields_hidden_after_forward")
            # Actual records and projection, simulated separate reviewer.
            auth=api._authorized_doc(name)
            with patch.object(api,"_authorized_doc",return_value=(auth[0],"independent-test-reviewer",{"Stock Manager"})):
                data=api.dashboard(name)
                assert data["financial_visible"]
                assert data["financial"]["main_items"][0]["overallocated"]=="234000"
                assert data["financial"]["main_items"][0]["target_qty"] is None
                assert not data["posting_authorized"]
                book=load_workbook(BytesIO(api.make_workbook(data,location=loc,status="Counted")))
                assert "Item Variances" in book.sheetnames and "Review Blockers" in book.sheetnames
                assert book["Location Variances"].max_row==2
                checks.append("financial_projection_and_filtered_export")
            assert frappe.db.count(journal.DOCTYPE,{"reconciliation":name})==1
            checks.append("dashboard_does_not_mutate_count_journal")
    finally:
        frappe.db.rollback()
    assert tuple(frappe.db.count(d) for d in doctypes)==before
    assert name and not frappe.db.exists("Stock Reconciliation",name)
    assert frappe.db.get_value("Stock Reconciliation",original.name,"docstatus")==0
    return {"passed":len(checks),"checks":checks,"rollback_verified":True,
            "independent_reviewer_and_denial_simulated":True,"feature_enabled":False}
