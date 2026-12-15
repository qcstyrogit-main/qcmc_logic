"""Actual mixed-valuation Physical Count parent, atomic close and cancellation."""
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
    wh=ref.set_warehouse
    locs=["B3GFAR2L1C10","B3GFAR2L1C11"]
    suffix=uuid4().hex[:10].upper()
    codes=["PCV2-COMBINED-"+suffix+"-"+s for s in ("MA","OUT","IN","ZERO")]
    receipts=[];allocs=[];checks=[];parent=None
    from qcmc_logic import physical_count_fifo_rate_approval_v2 as rates
    from qcmc_logic.api import physical_count_lifecycle_v2 as desk
    from qcmc_logic.overrides.pick_list import get_location_balances
    from qcmc_logic.physical_count_baseline_v2 import _digest,_serialize
    from qcmc_logic.physical_count_close_v2 import load_audit,voucher_references
    from qcmc_logic.physical_count_cancel_rehearsal_v2 import rehearse_cancel
    from qcmc_logic.physical_count_multi_voucher_v2 import DOCTYPE as VOUCHERS
    from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance,_current_inventory_quantity,_get_physical_location_balances
    from qcmc_logic.warehouse_capacity import get_physical_quantities
    def stock():
        return [float(_warehouse_ledger_balance(i,wh).qty_after_transaction) for i in codes]
    def read_plan():
        p=lifecycle.close_preflight(parent)
        return p["multi_voucher_candidate"]
    try:
        for sku,method in zip(codes,("Moving Average","FIFO","FIFO","FIFO")):
            frappe.get_doc({"doctype":"Item","item_code":sku,"item_name":sku,"item_group":source.item_group,
                "stock_uom":source.stock_uom,"custom_inventory_group":source.custom_inventory_group,
                "is_stock_item":1,"valuation_method":method}).insert(ignore_permissions=True)
        for loc,rate in zip(locs,(10,20)):
            d=frappe.new_doc("Stock Entry")
            d.company,d.purpose,d.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
            d.posting_date,d.posting_time=nowdate(),nowtime()
            d.apply_putaway_rule=0
            if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
            if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
            for sku in codes:
                d.append("items",{"item_code":sku,"qty":5,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                    "conversion_factor":1,"t_warehouse":wh,"basic_rate":10 if sku==codes[0] else rate,
                    "set_basic_rate_manually":1,"expense_account":ref.expense_account,"cost_center":ref.cost_center})
            d.insert(ignore_permissions=True);receipts.append(d.name);d.submit()
            a=frappe.new_doc("Storage Allocation")
            a.company,a.warehouse,a.status=ref.company,wh,"Completed"
            a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
            for row in d.items:
                a.append("items",{"item_code":row.item_code,"uom":source.stock_uom,"qty":5,"putaway_qty":5,"remaining_qty":0})
                a.append("locations",{"item_code":row.item_code,"warehouse":wh,"source_doctype":"Stock Entry",
                    "source_document":d.name,"source_row":row.name,"stock_uom":source.stock_uom,"actual_location":loc,
                    "actual_qty":5,"original_qty":5,"suggested_qty":5,"suggested_location":loc,"status":"VERIFIED","allocation_id":str(uuid4())})
            a.flags.ignore_permissions=True;a.insert(ignore_permissions=True);allocs.append(a.name);a.submit()
            sleep(1.1)
        assert stock()==[10]*4
        before={sku:inspect_fifo(sku,wh) for sku in codes[1:]}
        assert all(v["layers"]==[(5,10),(5,20)] for v in before.values())
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=ref.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1;doc.workflow_state="Draft";doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=ref.expense_account,ref.cost_center
        doc.insert(ignore_permissions=True);parent=doc.name
        counts=[(4,5),(0,4),(8,5),(4,6)]
        with patch.object(registry,"_enabled",return_value=True),patch.object(pub,"enabled",return_value=True):
            lifecycle.start(parent,wh,"Partial Count",[{"item":i} for i in codes])
            doc.reload();doc.workflow_state="For Recon";doc.save()
            for sku,qs in zip(codes,counts):
                for loc,q in zip(locs,qs):
                    review.record_correction(parent,str(uuid4()),sku,loc,None,str(q),"Synthetic independent mixed valuation count")
            p=lifecycle.close_preflight(parent)
            assert p["multi_voucher_candidate"] is None and p["plan"] is None
            rate_id=str(uuid4())
            rates.record(parent,codes[2],rate_id,p["valuation_checks"][codes[2]]["rate_basis"],30,"Synthetic reviewed FIFO receipt cost")
            candidate=read_plan()
            assert candidate and len(candidate["main_items"])==4
            by={r["item_code"]:r for r in candidate["main_items"]}
            assert [by[i]["native_method"] for i in codes]==["Stock Reconciliation","Material Issue","Material Receipt",None]
            assert [by[i]["estimated_value_delta"] for i in codes]==[-10,-70,90,0]
            digest=_digest(_serialize(candidate))
            checks.append("actual_mixed_count_and_approval_plan")
            def verify(doc,voucher,ids):
                assert voucher is None and len(ids)==4 and doc.docstatus==1
                assert stock()==[9,4,13,10]
                audit,plan=load_audit(doc.name)
                refs=voucher_references(audit,plan)
                assert len(refs)==3
                assert not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Stock Reconciliation","voucher_no":doc.name})
                assert frappe.db.get_value(registry.DOCTYPE,doc.name,"reservation_state")=="Released"
                assert inspect_fifo(codes[1],wh)["layers"]==[(4,20)]
                assert inspect_fifo(codes[2],wh)["layers"]==[(5,10),(5,20),(3,30)]
                assert inspect_fifo(codes[3],wh)==before[codes[3]]
                expected={(sku,loc):q for sku,qs in zip(codes,counts) for loc,q in zip(locs,qs) if q}
                assert {(r.item_code,r.location):r.quantity for r in _get_physical_location_balances(wh) if r.item_code in codes}==expected
                assert {(i,l):q for (i,l,u),q in get_physical_quantities(wh).items() if i in codes}==expected
                for sku,qs in zip(codes,counts):
                    assert pub.read(sku,wh)["locations"]==dict(zip(locs,qs))
                    assert pub.read(sku,wh)["pending_receipt_qty"]==0
                    for loc,q in zip(locs,qs):assert _current_inventory_quantity(sku,wh,loc)==q
                    assert {r.location:r.available_qty for r in get_location_balances(sku,wh)}=={l:q for l,q in zip(locs,qs) if q}
                checks.append("mixed_parent_three_vouchers_and_four_publications_match_readers")
                try:close.rehearse_multi(parent,expected_plan_digest=digest)
                except ValueError as exc:assert "Nested" in str(exc)
                else:raise AssertionError("Nested duplicate close accepted")
                checks.append("nested_duplicate_close_blocked")
                try:rehearse_cancel(doc,"Synthetic failure",fail_after_restore=True)
                except RuntimeError as exc:assert "Injected cancellation failure" in str(exc)
                else:raise AssertionError("Injected cancellation failure not raised")
                assert stock()==[9,4,13,10]
                assert all(frappe.db.get_value(r["voucher_type"],r["voucher_name"],"docstatus")==1 for r in refs)
                checks.append("mixed_cancellation_failure_restores_all_vouchers")
                restored=rehearse_cancel(doc,"Synthetic mixed reversal")
                assert all(restored[i]["locations"]==dict(zip(locs,(5,5))) for i in codes)
                assert stock()==[9,4,13,10] # cancellation rehearsal rolls back
                checks.append("mixed_cancellation_restores_original_distribution")
            r=close.rehearse_multi(parent,expected_plan_digest=digest,after_publication=verify)
            assert len(r["native_vouchers"])==3 and r["parent_submitted"] and r["reservation_released"]
            assert stock()==[10]*4 and all(inspect_fifo(i,wh)==before[i] for i in codes[1:])
            assert not frappe.db.exists(VOUCHERS,{"reconciliation":parent})
            assert frappe.db.get_value(registry.DOCTYPE,parent,"reservation_state")=="Active"
            checks.append("mixed_close_rehearsal_rollback")
            try:close.rehearse_multi(parent,expected_plan_digest=digest,fail_after_release=True)
            except RuntimeError as exc:assert "Injected failure after release" in str(exc)
            else:raise AssertionError("Expected post-release failure")
            assert stock()==[10]*4 and frappe.db.get_value("Stock Reconciliation",parent,"docstatus")==0
            assert frappe.db.get_value(registry.DOCTYPE,parent,"reservation_state")=="Active"
            assert not frappe.db.exists(VOUCHERS,{"reconciliation":parent})
            checks.append("mixed_close_failure_after_release_rolls_back")
            from qcmc_logic.physical_count_cancel_rehearsal_v2 import cancel_local
            assert not close.multi_persistence_enabled()
            preview=desk.preview_close(parent)
            assert preview["multi_voucher_candidate"] and not preview["multi_posting_enabled"] and preview["multi_plan_digest"] is None
            try: desk.close_multi_count(parent,digest)
            except frappe.PermissionError: pass
            else: raise AssertionError("Disabled persistent multi close accepted")
            checks.append("persistent_multi_close_flag_off")
            with patch.object(close,"persistence_enabled",return_value=True),patch.object(close,"multi_persistence_enabled",return_value=True):
                preview=desk.preview_close(parent)
                assert preview["multi_posting_enabled"] and preview["multi_plan_digest"]==digest
                with patch.object(desk,"check_warehouse_access",return_value=False):
                    try:desk.close_multi_count(parent,digest)
                    except frappe.PermissionError:pass
                    else:raise AssertionError("Unauthorized warehouse close accepted")
                assert stock()==[10]*4
                try:desk.close_count(parent,digest)
                except ValueError:pass
                else:raise AssertionError("Multi plan accepted by single-voucher route")
                assert stock()==[10]*4
                checks.append("desk_permission_and_separate_route_guards")
                first=desk.close_multi_count(parent,digest)
                assert not first["rollback_only"] and stock()==[9,4,13,10]
                retry=desk.close_multi_count(parent,digest)
                assert retry["replayed"] and retry["native_vouchers"]==first["native_vouchers"]
                assert retry["publications"]==first["publications"]
                assert frappe.db.count(VOUCHERS,{"reconciliation":parent})==3
                try:desk.close_multi_count(parent,"0"*64)
                except ValueError as exc:assert "differs" in str(exc)
                else:raise AssertionError("Changed digest accepted for completed close")
                checks.append("persistent_multi_close_exact_retry_without_duplicate_vouchers")
                restored=cancel_local(parent,"Synthetic persistent reversal")
                assert stock()==[10]*4 and all(restored[i]["locations"]==dict(zip(locs,(5,5))) for i in codes)
                assert desk.cancel_count(parent,"Synthetic persistent reversal")["replayed"]
                try:cancel_local(parent,"Different reason")
                except ValueError as exc:assert "different reason" in str(exc)
                else:raise AssertionError("Different cancellation reason accepted")
                checks.append("persistent_multi_cancellation_and_exact_retry")
    finally:
        frappe.db.rollback()
    assert all(not frappe.db.exists("Item",i) and not frappe.db.exists("Stock Ledger Entry",{"item_code":i}) for i in codes)
    assert all(not frappe.db.exists("Stock Entry",d) and not frappe.db.exists("GL Entry",{"voucher_type":"Stock Entry","voucher_no":d}) for d in receipts)
    assert all(not frappe.db.exists("Storage Allocation",d) for d in allocs)
    assert not frappe.db.exists("Stock Reconciliation",parent)
    return {"passed":len(checks),"checks":checks,"items":4,"vouchers":3,"rollback_verified":True,"persistent_enabled":False}
