"""Synthetic item, real discrepancy and persisted scoped correction. Rollback only."""
from uuid import uuid4
from time import sleep
from unittest.mock import patch
from qcmc_logic.tests.physical_count_discrepancy_approval_v2_local_check import simulated_actor
from qcmc_logic import physical_count_discrepancy_approval_v2 as approvals
from qcmc_logic import physical_count_location_correction_v2 as correction
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector
from qcmc_logic.inventory_balance_v2 import inspect_item
import frappe
from frappe.utils import nowdate,nowtime,now_datetime
from qcmc_logic import physical_count_checkpoint_v2 as checkpoint
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic.inventory_balance_v2 import quantity

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    reco=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    wh,company=reco.set_warehouse,reco.company
    source=frappe.get_doc("Item","EIEHB1BL50")
    name="PCV2-REPLAY-"+uuid4().hex[:10]
    loc="B3GFAR2L1C10"
    receipt_name=allocation_name=parent_name=pid=None
    types=(registry.DOCTYPE,baseline.DOCTYPE,approvals.PROPOSAL,approvals.DECISION,correction.DOCTYPE)
    before=tuple(frappe.db.count(d) for d in types)
    checks=[]
    try:
        item=frappe.get_doc({"doctype":"Item","item_code":name,"item_name":name,
            "item_group":source.item_group,"stock_uom":source.stock_uom,
            "custom_inventory_group":source.custom_inventory_group,"is_stock_item":1,
            "valuation_method":"Moving Average"}).insert(ignore_permissions=True)
        cutoff=now_datetime().replace(microsecond=0)
        frozen=checkpoint.freeze(name,wh)
        snapshot={"warehouse":wh,"captured_at":str(cutoff),"items":{name:{
            "movement_checkpoint":frozen,"locations":{},"ledger":{"quantity":"0"}}}}
        sleep(1.1)
        doc=frappe.new_doc("Stock Entry")
        doc.company,doc.purpose,doc.stock_entry_type=company,"Material Receipt","Material Receipt"
        doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.apply_putaway_rule=0
        if doc.meta.has_field("custom_storage_allocation_enabled"):
            doc.custom_storage_allocation_enabled=0
        if doc.meta.has_field("custom_wh_code"):
            doc.custom_wh_code=frappe.db.get_value("Warehouse",wh,"custom_wh_code") or "PCOUNT"
        doc.append("items",{"item_code":name,"qty":10,"uom":source.stock_uom,"stock_uom":source.stock_uom,
            "conversion_factor":1,"t_warehouse":wh,"basic_rate":10,"set_basic_rate_manually":1,
            "expense_account":reco.expense_account,"cost_center":reco.cost_center})
        doc.insert(ignore_permissions=True);receipt_name=doc.name;doc.submit()
        try: checkpoint.inspect_checkpoint(snapshot,name)
        except ValueError as exc:
            assert "allocation" in str(exc).lower(),str(exc)
        else: raise AssertionError("Unallocated receipt replay accepted")
        checks.append("actual_unallocated_receipt_blocked")
        a=frappe.new_doc("Storage Allocation")
        a.company,a.warehouse,a.status=company,wh,"Completed"
        a.transaction_type="Stock Entry"
        a.posting_date,a.posting_time=nowdate(),nowtime()
        a.completed_at=now_datetime()
        a.append("items",{"item_code":name,"uom":source.stock_uom,"qty":10,"putaway_qty":10,"remaining_qty":0})
        a.append("locations",{"item_code":name,"warehouse":wh,"source_doctype":"Stock Entry","source_document":doc.name,
            "source_row":doc.items[0].name,"stock_uom":source.stock_uom,"actual_location":loc,
            "actual_qty":12,"original_qty":10,"suggested_qty":10,"suggested_location":loc,"status":"VERIFIED",
            "allocation_id":str(uuid4())})
        a.flags.ignore_permissions=True
        a.insert(ignore_permissions=True);allocation_name=a.name;a.submit()
        # The extra 2 units deliberately represent erroneous book attribution
        # on this synthetic SKU, not a change to existing inventory.
        raw=inspect_item(name,wh)
        assert raw["warehouse_qty"]==10 and raw["locations"][loc]==12
        assert raw["overallocated_qty"]==2
        checks.append("actual_synthetic_overallocation")
        parent=frappe.new_doc("Stock Reconciliation")
        parent.company,parent.set_warehouse,parent.purpose=company,wh,"Stock Reconciliation"
        parent.custom_physical_count=1;parent.workflow_state="Draft"
        parent.posting_date,parent.posting_time=nowdate(),nowtime()
        parent.expense_account,parent.cost_center=reco.expense_account,reco.cost_center
        parent.append("items",{"item_code":name,"warehouse":wh,"qty":10,"valuation_rate":10,"stock_uom":source.stock_uom})
        parent.insert(ignore_permissions=True);parent_name=parent.name
        def reject(fn,cls,message):
            try: fn()
            except cls as exc:
                assert message.lower() in str(exc).lower(),str(exc)
            else: raise AssertionError("Expected rejection: "+message)
        with patch.object(registry,"_enabled",return_value=True):
            registry.reserve_scope(parent_name,CountScope(wh,Mode.PARTIAL,(Selector(item=name),)))
            sleep(1.2)
            baseline.capture(parent_name,wh)
            parent.reload();parent.workflow_state="For Recon";parent.save(ignore_permissions=True)
            context=approvals._context(parent_name,name)
            changes=[{"location":loc,"expected_previous":"12","proposed_quantity":"10",
                      "reason":"Synthetic fixture: erroneous allocation of 12 against receipt of 10",
                      "evidence_reference":"Storage Allocation:"+a.name}]
            p=approvals.preview(parent_name,name,changes)
            pid=str(uuid4())
            approvals.record(parent_name,name,pid,changes,p["preview_digest"])
            reject(lambda:correction.stage(parent_name,name,pid,"Test"),ValueError,"approved proposal")
            checks.append("unapproved_staging_rejected")
            other=frappe.db.get_value("User",{"enabled":1,"name":["not in",[frappe.session.user,"Guest"]]},"name")
            # The second reviewer authorization is simulated, while all
            # quantity, source, checksum and database checks are real.
            with patch.object(approvals,"_context",return_value=context),simulated_actor(other):
                # Use actual evidence read with the original test permissions.
                with patch.object(type(a),"check_permission",return_value=None):
                    approvals.decide(parent_name,name,pid,"Approved","Synthetic receipt vs allocation test")
                    result=correction.stage(parent_name,name,pid,"Documented test staging")
                    assert result["projection"]["locations"][loc]==10
                    assert result["projection"]["original_locations"][loc]==12
                    assert result["projection"]["warehouse_delta"]==0
                    assert correction.stage(parent_name,name,pid,"Documented test staging")["replayed"]
                    checks.append("approved_projection_persisted_and_retry_safe")
            reject(lambda:correction.stage(parent_name,name,pid,"Test"),frappe.PermissionError,"approving reviewer")
            checks.append("non_approver_staging_denied")
            verified=correction.inspect_staged(parent_name,name)
            assert verified["projection"]["integrity"]["balanced"]
            assert not verified["projection"]["global_balance_applied"]
            assert inspect_item(name,wh)["locations"][loc]==12
            assert inspect_item(name,wh)["warehouse_qty"]==10
            checks.append("scoped_projection_does_not_modify_legacy_or_ledger")
            from qcmc_logic.api import physical_count_cost_review_v2 as review
            from qcmc_logic.physical_count_lifecycle_v2 import close_preflight
            review.record_correction(parent_name,str(uuid4()),name,loc,None,"10","Synthetic independent count")
            preflight=close_preflight(parent_name)
            assert preflight["plan"] is None and not preflight["posting_authorized"]
            assert preflight["staged_candidate_plan"]["main_items"][0]["warehouse_delta"]==0
            assert preflight["staged_candidate_plan"]["main_items"][0]["target_qty"]==10
            assert preflight["staged_candidate_plan"]["main_items"][0]["posting_action"] is None
            checks.append("corrected_preflight_candidate_zero_net_and_live_posting_blocked")
            frappe.db.savepoint("pcv2_changed_evidence")
            frappe.db.set_value("Warehouse Allocation Location",a.locations[0].name,"actual_qty",13)
            reject(lambda:correction.inspect_staged(parent_name,name),ValueError,"historical")
            frappe.db.rollback(save_point="pcv2_changed_evidence")
            checks.append("stale_evidence_rejected_on_read")
            assert correction.inspect_staged(parent_name,name)["projection"]["locations"][loc]==10
            frappe.db.savepoint("pcv2_changed_audit")
            frappe.db.set_value(correction.DOCTYPE,pid,"payload_json","{}")
            reject(lambda:correction.inspect_staged(parent_name,name),ValueError,"checksum")
            frappe.db.rollback(save_point="pcv2_changed_audit")
            checks.append("staged_record_tampering_rejected")
    finally:
        frappe.db.rollback()
    assert not frappe.db.exists("Item",name)
    assert not frappe.db.exists("Stock Ledger Entry",{"item_code":name})
    assert receipt_name and not frappe.db.exists("Stock Entry",receipt_name)
    assert allocation_name and not frappe.db.exists("Storage Allocation",allocation_name)
    assert not frappe.db.exists("GL Entry",{"voucher_type":"Stock Entry","voucher_no":receipt_name})
    assert parent_name and not frappe.db.exists("Stock Reconciliation",parent_name)
    assert tuple(frappe.db.count(d) for d in types)==before
    return {"passed":len(checks),"checks":checks,"warehouse_qty":10,"raw_location_qty":12,
        "staged_location_qty":10,"rollback_verified":True,"feature_enabled":False,
        "second_reviewer_authorization_simulated":True,"global_balance_applied":False}