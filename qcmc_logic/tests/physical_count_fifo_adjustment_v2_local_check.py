"""Native FIFO adjustment acceptance, independent of V2 close. Rollback only."""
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
        from qcmc_logic.physical_count_fifo_adjustment_v2 import adjustment,verify
        def ledger_and_gl(d,kind,contract):
            rows=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":kind,"voucher_no":d.name,
                "item_code":sku,"warehouse":wh,"is_cancelled":0},fields=["actual_qty","stock_value_difference"])
            assert len(rows)==1,rows
            assert rows[0].actual_qty==contract["delta"],rows
            assert verify(contract,inspect_fifo(sku,wh),rows[0].stock_value_difference)
            gl=frappe.get_all("GL Entry",filters={"voucher_type":kind,"voucher_no":d.name,"is_cancelled":0},fields=["account","debit","credit"])
            assert gl and abs(sum(r.debit-r.credit for r in gl))<0.01,gl
            assert abs(sum(r.debit for r in gl)-abs(float(contract["value_delta"])))<0.01,gl
        # Native Stock Reconciliation is an absolute target, not necessarily
        # a FIFO issue. Capture what it actually does, then undo it.
        frappe.db.savepoint("pcv2_fifo_absolute")
        absolute=frappe.new_doc("Stock Reconciliation")
        absolute.company,absolute.purpose=ref.company,"Stock Reconciliation"
        absolute.custom_physical_count=0;absolute.set_warehouse=wh
        absolute.posting_date,absolute.posting_time=nowdate(),nowtime()
        absolute.expense_account,absolute.cost_center=ref.expense_account,ref.cost_center
        absolute.append("items",{"item_code":sku,"warehouse":wh,"qty":4,"valuation_rate":15,"stock_uom":source.stock_uom})
        absolute.insert(ignore_permissions=True);absolute.submit()
        absolute_state=inspect_fifo(sku,wh)
        absolute_result={"quantity":absolute_state["quantity"],"stock_value":absolute_state["stock_value"],"layers":absolute_state["layers"]}
        assert absolute_result=={"quantity":4,"stock_value":60,"layers":[(4,15)]},absolute_result
        from qcmc_logic.physical_count_fifo_adjustment_v2 import adjustment,verify
        try:
            verify(adjustment(queue,-6),absolute_state,-90)
        except ValueError:
            pass
        else:
            raise AssertionError("Absolute stock reconciliation incorrectly accepted as FIFO issue")
        frappe.db.rollback(save_point="pcv2_fifo_absolute")
        assert not frappe.db.exists("Stock Reconciliation",absolute.name)
        assert inspect_fifo(sku,wh)==queue
        checks.append("native_absolute_reconciliation_behavior_measured")
        # Ordinary material issue through the existing Pick List workflow.
        shortage=adjustment(queue,-6)
        pick=frappe.new_doc("Pick List")
        pick.company,pick.purpose,pick.parent_warehouse=ref.company,"Material Issue",wh
        pick.pick_manually=1
        for loc,q in zip(locs,(5,1)):
            pick.append("locations",{"item_code":sku,"warehouse":wh,"location":loc,
                "qty":q,"stock_qty":q,"picked_qty":q,"uom":source.stock_uom,"stock_uom":source.stock_uom,"conversion_factor":1})
        pick.insert(ignore_permissions=True);pick.submit()
        issue=frappe.new_doc("Stock Entry")
        issue.company,issue.purpose,issue.stock_entry_type=ref.company,"Material Issue","Material Issue"
        issue.posting_date,issue.posting_time=nowdate(),nowtime()
        issue.pick_list=pick.name;issue.from_warehouse=wh
        if issue.meta.has_field("custom_wh_code"): issue.custom_wh_code="PCOUNT"
        issue.append("items",{"item_code":sku,"qty":6,"uom":source.stock_uom,"stock_uom":source.stock_uom,
            "conversion_factor":1,"s_warehouse":wh,"expense_account":ref.expense_account,"cost_center":ref.cost_center})
        issue.insert(ignore_permissions=True);receipts.append(issue.name);issue.submit()
        ledger_and_gl(issue,"Stock Entry",shortage)
        checks.append("actual_fifo_shortage_consumes_oldest_layers_and_balanced_gl")
        after_issue=inspect_fifo(sku,wh)
        sleep(1.1)
        excess=adjustment(after_issue,3,receipt_rate=30,reason="Synthetic explicit approved receipt rate")
        receipt=frappe.new_doc("Stock Entry")
        receipt.company,receipt.purpose,receipt.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
        receipt.posting_date,receipt.posting_time=nowdate(),nowtime();receipt.apply_putaway_rule=0
        if receipt.meta.has_field("custom_storage_allocation_enabled"): receipt.custom_storage_allocation_enabled=0
        if receipt.meta.has_field("custom_wh_code"): receipt.custom_wh_code="PCOUNT"
        receipt.append("items",{"item_code":sku,"qty":3,"uom":source.stock_uom,"stock_uom":source.stock_uom,
            "conversion_factor":1,"t_warehouse":wh,"basic_rate":30,"set_basic_rate_manually":1,
            "expense_account":ref.expense_account,"cost_center":ref.cost_center})
        receipt.insert(ignore_permissions=True);receipts.append(receipt.name);receipt.submit()
        ledger_and_gl(receipt,"Stock Entry",excess)
        checks.append("actual_fifo_excess_appends_approved_layer_and_balanced_gl")
        after_receipt=inspect_fifo(sku,wh)
        receipt.cancel()
        assert inspect_fifo(sku,wh)["layers"]==after_issue["layers"] and inspect_fifo(sku,wh)["stock_value"]==80
        issue.cancel()
        restored=inspect_fifo(sku,wh)
        assert restored["layers"]==queue["layers"] and restored["stock_value"]==150 and restored["quantity"]==10,restored
        checks.append("actual_native_cancellation_restores_original_fifo_layers")
        from collections import defaultdict
        for doc in (issue,receipt):
            assert frappe.db.get_value("Stock Entry",doc.name,"docstatus")==2
            gl=frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":doc.name,"is_cancelled":0},
                fields=["account","cost_center","debit","credit"])
            totals=defaultdict(float)
            for r in gl: totals[(r.account,r.cost_center)]+=r.debit-r.credit
            assert all(abs(v)<0.01 for v in totals.values()),totals
        checks.append("actual_cancelled_fifo_adjustments_have_no_active_net_gl")
    finally:
        frappe.db.rollback()
    assert not frappe.db.exists("Item",sku) and not frappe.db.exists("Stock Ledger Entry",{"item_code":sku})
    assert all(not frappe.db.exists("Stock Entry",d) and not frappe.db.exists("GL Entry",{"voucher_no":d,"voucher_type":"Stock Entry"}) for d in receipts)
    assert all(not frappe.db.exists("Storage Allocation",d) for d in allocs)
    assert not frappe.db.exists("Pick List",pick.name)
    return {"passed":len(checks),"checks":checks,"original":{"quantity":10,"value":150,"layers":queue["layers"]},
        "absolute_reconciliation":absolute_result,
        "after_issue":after_issue,"after_receipt":after_receipt,"restored":restored,
        "rollback_verified":True,"persistent_posting_enabled":False}