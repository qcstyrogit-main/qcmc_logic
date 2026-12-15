"""ERP-Local scanner API wrapper integration; actual journal and session persistence."""
from uuid import uuid4
from unittest.mock import patch
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic.api import physical_count_scanner_v2 as api
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector


def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    original=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    wh,item,loc=original.set_warehouse,"EIEHB1BL50","B3GFAR2L1C1"
    before=tuple(frappe.db.count(d) for d in (sessions.DOCTYPE,journal.DOCTYPE,registry.DOCTYPE))
    name=None
    checks=[]
    def reject(fn,expected):
        try:
            fn()
        except (ValueError,frappe.PermissionError,frappe.ValidationError) as exc:
            assert expected.lower() in str(exc).lower(),str(exc)
        else:
            raise AssertionError("Expected rejection: "+expected)
    try:
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=original.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1
        doc.workflow_state="Draft"
        doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=original.expense_account,original.cost_center
        uom=frappe.db.get_value("Item",item,"stock_uom")
        doc.append("items",{"item_code":item,"warehouse":wh,"qty":7549860,
                            "valuation_rate":172.91272019,"stock_uom":uom})
        doc.insert(ignore_permissions=True)
        name=doc.name
        assert "Stock User" in frappe.get_roles(frappe.session.user)
        with patch.object(registry,"_enabled",return_value=True):
            with patch.object(api,"_authenticate_request_user",return_value=None):
                try:
                    api.open_count(name,str(uuid4()),"PCV2-TEST")
                except frappe.AuthenticationError:
                    checks.append("unauthenticated_api_rejected")
                else:
                    raise AssertionError("Authentication bypass")
            registry.reserve_scope(name,CountScope(wh,Mode.PARTIAL,(Selector(item=item),)))
            s=str(uuid4())
            opened=api.open_count(name,s,"PCV2-TEST-DEVICE")
            assert opened["protocol"]==2 and opened["site"]==frappe.local.site and opened["actor"]==frappe.session.user
            checks.append("api_open_authenticated")
            assert sessions.readiness(sessions._sessions(name))
            checks.append("open_scanner_blocks_even_zero_pending")
            attempt=frappe.get_doc("Stock Reconciliation",name)
            attempt.workflow_state="For Recon"
            reject(lambda:attempt.save(ignore_permissions=True),"incomplete")
            checks.append("actual_forward_save_blocked")
            attempt=frappe.get_doc("Stock Reconciliation",name)
            attempt.workflow_state="Close Inventory"
            reject(lambda:sessions.guard_workflow(attempt),"Invalid V2")
            checks.append("direct_close_rejected")
            eid=str(uuid4())
            entry={"identity":{"item":item,"warehouse":wh,"location":loc},
                   "event":{"event_id":eid,"action":"ADD","source":"Scanner",
                            "quantity":5,"expected_previous":0,"uom":uom,
                            "package_capture":{"raw_barcode":item+";2;"+uom,"pack_count":"2","loose_quantity":"1"}}}
            result=api.sync(name,s,[entry],pending=1)
            assert result["protocol"]==2 and result["session_id"]==s
            assert result["acknowledged_count"]==1
            import json
            saved=json.loads(frappe.db.get_value(journal.DOCTYPE,eid,"event_json"))
            assert saved["event"]["package_capture"]["pack_count"]=="2"
            assert saved["event"]["package_capture"]["loose_quantity"]=="1"
            checks.append("package_capture_persisted")
            reject(lambda:sessions.finalize_session(name,wh,s,[eid],0),"Pending")
            checks.append("reported_pending_blocks_finalization")
            retry=api.sync(name,s,[entry],pending=0)
            assert retry["outcomes"][0]["replayed"]
            assert frappe.db.count(journal.DOCTYPE,{"reconciliation":name})==1
            checks.append("retry_idempotent")
            reject(lambda:sessions.finalize_session(name,wh,s,[],0),"manifest")
            checks.append("manifest_mismatch_blocked")
            assert api.finalize(name,s,[eid],0)["state"]=="Finalized"
            assert not sessions.readiness(sessions._sessions(name))
            reject(lambda:sessions.sync_events(name,wh,s,[entry],0),"sealed")
            checks.append("finalized_session_sealed")
            forwarded=frappe.get_doc("Stock Reconciliation",name)
            forwarded.workflow_state="For Recon"
            forwarded.save(ignore_permissions=True)
            assert frappe.db.get_value("Stock Reconciliation",name,"workflow_state")=="For Recon"
            checks.append("actual_forward_save_succeeded")
            sealed_before=frappe.db.get_value(sessions.DOCTYPE,s,["modified","last_sync_at","finished_at"],as_dict=True)
            assert api.finalize(name,s,[eid],0)["state"]=="Finalized"
            assert frappe.db.get_value(sessions.DOCTYPE,s,["modified","last_sync_at","finished_at"],as_dict=True)==sealed_before
            reject(lambda:api.finalize(name,s,[],0),"manifest")
            reject(lambda:api.finalize(name,s,[eid],1),"Pending")
            checks.append("lost_finalize_response_recovers_after_forward_without_mutation")
            reject(lambda:sessions.sync_events(name,wh,s,[entry],0),"no longer open")
            checks.append("late_events_after_forward_blocked")
            attempt=frappe.get_doc("Stock Reconciliation",name)
            attempt.workflow_state="Close Inventory"
            reject(lambda:sessions.guard_workflow(attempt),"Independent Stock Manager")
            checks.append("same_actor_close_denied")
    finally:
        frappe.db.rollback()
    assert tuple(frappe.db.count(d) for d in (sessions.DOCTYPE,journal.DOCTYPE,registry.DOCTYPE))==before
    assert name and not frappe.db.exists("Stock Reconciliation",name)
    assert frappe.db.get_value("Stock Reconciliation",original.name,"docstatus")==0
    return {"checks":checks,"passed":len(checks),"all_test_rows_rolled_back":True,
            "feature_enabled":False,"actual_stock_posted":False}