"""Native FIFO queue preservation and nonzero posting guard; rollback-only."""
from uuid import uuid4
from time import sleep
from unittest.mock import patch
import frappe
from frappe.utils import nowdate,nowtime,now_datetime
from qcmc_logic import physical_count_lifecycle_v2 as lifecycle
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic.api import physical_count_cost_review_v2 as review
from qcmc_logic.physical_count_fifo_v2 import inspect_fifo,estimate
from qcmc_logic import physical_count_close_rehearsal_v2 as close
from qcmc_logic import physical_count_published_balance_v2 as pub

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("Local disabled feature only")
    ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    source=frappe.get_doc("Item","EIEHB1BL50")
    sku="PCV2-FIFO-"+uuid4().hex[:10].upper()
    wh=ref.set_warehouse
    locs=["B3GFAR2L1C10","B3GFAR2L1C11"]
    receipts=[];allocs=[];parent=None;checks=[]
    try:
        frappe.get_doc({"doctype":"Item","item_code":sku,"item_name":sku,"item_group":source.item_group,
            "stock_uom":source.stock_uom,"custom_inventory_group":source.custom_inventory_group,
            "is_stock_item":1,"valuation_method":"FIFO"}).insert(ignore_permissions=True)
        for loc,rate in zip(locs,(10,20)):
            d=frappe.new_doc("Stock Entry")
            d.company,d.purpose,d.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
            d.posting_date,d.posting_time=nowdate(),nowtime()
            d.apply_putaway_rule=0
            if d.meta.has_field("custom_storage_allocation_enabled"): d.custom_storage_allocation_enabled=0
            if d.meta.has_field("custom_wh_code"): d.custom_wh_code="PCOUNT"
            d.append("items",{"item_code":sku,"qty":5,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                "conversion_factor":1,"t_warehouse":wh,"basic_rate":rate,"set_basic_rate_manually":1,
                "expense_account":ref.expense_account,"cost_center":ref.cost_center})
            d.insert(ignore_permissions=True);receipts.append(d.name);d.submit()
            a=frappe.new_doc("Storage Allocation")
            a.company,a.warehouse,a.status=ref.company,wh,"Completed"
            a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
            a.append("items",{"item_code":sku,"uom":source.stock_uom,"qty":5,"putaway_qty":5,"remaining_qty":0})
            a.append("locations",{"item_code":sku,"warehouse":wh,"source_doctype":"Stock Entry","source_document":d.name,
                "source_row":d.items[0].name,"stock_uom":source.stock_uom,"actual_location":loc,"actual_qty":5,
                "original_qty":5,"suggested_qty":5,"suggested_location":loc,"status":"VERIFIED","allocation_id":str(uuid4())})
            a.flags.ignore_permissions=True;a.insert(ignore_permissions=True);allocs.append(a.name);a.submit()
            sleep(1.1)
        queue=inspect_fifo(sku,wh)
        assert queue["layers"]==[(5,10),(5,20)] and queue["stock_value"]==150,queue
        assert estimate(queue,-6)==-70
        checks.append("actual_two_layer_fifo_queue_verified")
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=ref.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1;doc.workflow_state="Draft";doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=ref.expense_account,ref.cost_center
        doc.append("items",{"item_code":sku,"warehouse":wh,"qty":10,"valuation_rate":15,"stock_uom":source.stock_uom})
        doc.insert(ignore_permissions=True);parent=doc.name
        with patch.object(registry,"_enabled",return_value=True),patch.object(pub,"enabled",return_value=True):
            lifecycle.start(parent,wh,"Partial Count",[{"item":sku}])
            doc.reload();doc.workflow_state="For Recon";doc.save()
            review.record_correction(parent,str(uuid4()),sku,locs[0],None,"4","Synthetic FIFO count")
            review.record_correction(parent,str(uuid4()),sku,locs[1],None,"5","Synthetic FIFO count")
            p=lifecycle.close_preflight(parent)
            assert p["plan"] is None and any(b["code"]=="FIFO_NATIVE_ADJUSTMENT_UNVERIFIED" for b in p["blockers"]),p
            assert p["valuation_checks"][sku]["fifo_estimated_value_delta"]==-10
            checks.append("actual_fifo_shortage_cost_preview_and_posting_block")
            review.record_correction(parent,str(uuid4()),sku,locs[1],"5","6","Synthetic FIFO redistribution")
            p=lifecycle.close_preflight(parent)
            assert p["plan"] and not p["blockers"],p
            assert p["plan"]["fifo_valuation_evidence"][sku]["native_queue"]==queue
            def verify(parent,voucher,ids):
                assert voucher is None and len(ids)==1
                assert inspect_fifo(sku,wh)==queue
                assert pub.read(sku,wh)["locations"]=={locs[0]:4,locs[1]:6}
                checks.append("zero_net_fifo_published_distribution_preserves_native_layers")
            r=close.rehearse(parent,after_publication=verify)
            assert r["parent_submitted"] and r["reservation_released"] and r["native_voucher"] is None
            assert inspect_fifo(sku,wh)==queue
            assert frappe.db.get_value("Stock Reconciliation",parent,"docstatus")==0
            checks.append("fifo_zero_net_atomic_rehearsal_rollback")
            from qcmc_logic import physical_count_fifo_rate_approval_v2 as rates
            review.record_correction(parent,str(uuid4()),sku,locs[1],"6","9","Synthetic FIFO excess")
            p=lifecycle.close_preflight(parent)
            check=p["valuation_checks"][sku]
            assert check["rate_approval"]["status"]=="Required" and p["multi_voucher_candidate"] is None
            digest=check["rate_basis"]
            aid=str(uuid4())
            try: rates.record(parent,sku,aid,digest,0,"Invalid rate")
            except ValueError: pass
            else: raise AssertionError("Zero valuation accepted")
            assert not frappe.db.exists(rates.DOCTYPE,aid)
            checks.append("fifo_excess_requires_explicit_positive_rate")
            with patch.object(review,"_participants",return_value={frappe.session.user}):
                try: rates.record(parent,sku,aid,digest,30,"Synthetic cost")
                except frappe.PermissionError: pass
                else: raise AssertionError("Counter approved own rate")
            assert not frappe.db.exists(rates.DOCTYPE,aid)
            checks.append("fifo_rate_counter_self_approval_rejected")
            assert not rates.record(parent,sku,aid,digest,30,"Synthetic approved cost")["replayed"]
            assert rates.record(parent,sku,aid,digest,30,"Synthetic approved cost")["replayed"]
            p=lifecycle.close_preflight(parent)
            candidate=p["multi_voucher_candidate"]
            assert p["plan"] is None and candidate and not p["multi_voucher_candidate_blockers"],p
            row=candidate["main_items"][0]
            assert row["native_method"]=="Material Receipt" and row["estimated_value_delta"]==90
            assert row["fifo_contract"]["after"]["layers"]==[(5,10),(5,20),(3,30)]
            assert row["rate_approval"]["approval_id"]==aid
            checks.append("actual_immutable_rate_approval_and_exact_candidate")
            review.record_correction(parent,str(uuid4()),sku,locs[1],"9","8","Synthetic changed count")
            p=lifecycle.close_preflight(parent)
            assert p["valuation_checks"][sku]["rate_approval"]["status"]=="Stale"
            assert p["multi_voucher_candidate"] is None
            review.record_correction(parent,str(uuid4()),sku,locs[1],"8","9","Synthetic return to prior quantity")
            p=lifecycle.close_preflight(parent)
            assert p["valuation_checks"][sku]["rate_approval"]["status"]=="Stale"
            checks.append("correction_history_invalidates_approval_even_if_quantity_returns")
            aid2=str(uuid4())
            rates.record(parent,sku,aid2,p["valuation_checks"][sku]["rate_basis"],35,"Synthetic revised approved cost")
            p=lifecycle.close_preflight(parent)
            assert p["multi_voucher_candidate"]["main_items"][0]["estimated_value_delta"]==105
            assert frappe.db.count(rates.DOCTYPE,{"reconciliation":parent})==2
            checks.append("new_approval_supersedes_without_overwriting_history")
            frappe.db.savepoint("pcv2_rate_tamper")
            frappe.db.set_value(rates.DOCTYPE,aid2,"payload_json","{}")
            p=lifecycle.close_preflight(parent)
            assert p["multi_voucher_candidate"] is None and p["plan"] is None
            frappe.db.rollback(save_point="pcv2_rate_tamper")
            checks.append("corrupt_approval_blocks_candidate")
            from qcmc_logic.physical_count_baseline_v2 import _digest,_serialize
            p=lifecycle.close_preflight(parent)
            try: close.rehearse_multi(parent,expected_plan_digest=_digest(_serialize(p["multi_voucher_candidate"])))
            except ValueError as exc: assert "Mixed-direction" in str(exc),str(exc)
            else: raise AssertionError("Mixed direction attribution silently inferred")
            checks.append("mixed_direction_fifo_rehearsal_blocked")
            review.record_correction(parent,str(uuid4()),sku,locs[0],"4","5","Synthetic exact receipt location")
            review.record_correction(parent,str(uuid4()),sku,locs[1],"9","8","Synthetic exact receipt location")
            p=lifecycle.close_preflight(parent)
            aid3=str(uuid4())
            rates.record(parent,sku,aid3,p["valuation_checks"][sku]["rate_basis"],30,"Synthetic approved cost")
            candidate=lifecycle.close_preflight(parent)["multi_voucher_candidate"]
            digest=_digest(_serialize(candidate))
            from qcmc_logic.physical_count_cancel_rehearsal_v2 import rehearse_cancel
            from qcmc_logic.physical_count_close_v2 import load_audit,voucher_references
            from qcmc_logic.physical_count_multi_voucher_v2 import DOCTYPE as VOUCHERS
            try:close.rehearse_multi(parent,expected_plan_digest="0"*64)
            except ValueError as exc:assert "preview changed" in str(exc),str(exc)
            else:raise AssertionError("Stale multi preview accepted")
            def verify_receipt(doc,voucher,ids):
                assert voucher is None and len(ids)==1 and doc.docstatus==1
                audit,p=load_audit(doc.name)
                refs=voucher_references(audit,p)
                assert len(refs)==1 and refs[0]["method"]=="Material Receipt"
                assert pub.read(sku,wh)["locations"]=={locs[0]:5,locs[1]:8}
                assert pub.read(sku,wh)["pending_receipt_qty"]==0
                assert inspect_fifo(sku,wh)["layers"]==[(5,10),(5,20),(3,30)]
                assert inspect_fifo(sku,wh)["stock_value"]==240
                restored=rehearse_cancel(doc,"Synthetic controlled FIFO excess reversal")
                assert restored[sku]["locations"]=={locs[0]:5,locs[1]:5}
                assert inspect_fifo(sku,wh)["stock_value"]==240
            r=close.rehearse_multi(parent,expected_plan_digest=digest,after_publication=verify_receipt)
            assert r["parent_submitted"] and r["reservation_released"] and r["native_vouchers"]["Material Receipt"]
            assert inspect_fifo(sku,wh)==queue and not frappe.db.exists(VOUCHERS,{"reconciliation":parent})
            assert frappe.db.get_value("Stock Reconciliation",parent,"docstatus")==0
            checks.append("actual_fifo_excess_parent_publication_and_controlled_cancel_rehearsal")
            review.record_correction(parent,str(uuid4()),sku,locs[0],"5","0","Synthetic exact FIFO shortage")
            review.record_correction(parent,str(uuid4()),sku,locs[1],"8","4","Synthetic exact FIFO shortage")
            candidate=lifecycle.close_preflight(parent)["multi_voucher_candidate"]
            assert candidate["main_items"][0]["estimated_value_delta"]==-70
            digest=_digest(_serialize(candidate))
            def verify_issue(doc,voucher,ids):
                audit,p=load_audit(doc.name)
                refs=voucher_references(audit,p)
                assert len(refs)==1 and refs[0]["method"]=="Material Issue"
                pick=frappe.get_doc("Pick List",refs[0]["pick_list"])
                assert {r.location:r.picked_qty for r in pick.locations}=={locs[0]:5,locs[1]:1}
                assert pub.read(sku,wh)["locations"]=={locs[0]:0,locs[1]:4}
                assert inspect_fifo(sku,wh)["layers"]==[(4,20)] and inspect_fifo(sku,wh)["stock_value"]==80
                restored=rehearse_cancel(doc,"Synthetic controlled FIFO shortage reversal")
                assert restored[sku]["locations"]=={locs[0]:5,locs[1]:5}
                assert inspect_fifo(sku,wh)["stock_value"]==80
            r=close.rehearse_multi(parent,expected_plan_digest=digest,after_publication=verify_issue)
            assert r["parent_submitted"] and r["reservation_released"] and r["native_vouchers"]["Material Issue"]
            assert inspect_fifo(sku,wh)==queue and not frappe.db.exists(VOUCHERS,{"reconciliation":parent})
            checks.append("actual_fifo_shortage_parent_publication_and_controlled_cancel_rehearsal")
            try:close.rehearse_multi(parent,expected_plan_digest=digest,fail_after_release=True)
            except RuntimeError as exc:assert "Injected failure after release" in str(exc)
            else:raise AssertionError("Expected post-release failure")
            assert inspect_fifo(sku,wh)==queue
            assert frappe.db.get_value(registry.DOCTYPE,parent,"reservation_state")=="Active"
            assert frappe.db.get_value("Stock Reconciliation",parent,"docstatus")==0
            assert not frappe.db.exists(VOUCHERS,{"reconciliation":parent})
            checks.append("actual_multi_close_failure_after_release_rolls_back")
    finally:
        frappe.db.rollback()
    assert not frappe.db.exists("Item",sku) and not frappe.db.exists("Stock Ledger Entry",{"item_code":sku})
    assert all(not frappe.db.exists("Stock Entry",d) and not frappe.db.exists("GL Entry",{"voucher_no":d,"voucher_type":"Stock Entry"}) for d in receipts)
    assert all(not frappe.db.exists("Storage Allocation",d) for d in allocs)
    assert not frappe.db.exists("Stock Reconciliation",parent)
    return {"passed":len(checks),"checks":checks,"queue":[[5,10],[5,20]],"stock_value":150,
        "shortage_six_fifo_value":-70,"rollback_verified":True,"persistent_posting_enabled":False}
