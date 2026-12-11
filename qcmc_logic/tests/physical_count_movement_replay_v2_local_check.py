"""Rollback-only actual receipt and Storage Allocation checkpoint replay."""
from uuid import uuid4
from time import sleep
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
    receipt_name=allocation_name=None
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
            "actual_qty":10,"original_qty":10,"suggested_qty":10,"suggested_location":loc,"status":"VERIFIED",
            "allocation_id":str(uuid4())})
        a.flags.ignore_permissions=True
        a.insert(ignore_permissions=True);allocation_name=a.name;a.submit()
        result=checkpoint.inspect_checkpoint(snapshot,name)
        assert result["locations"]=={loc:quantity(10)},result
        assert result["warehouse_delta"]==10 and result["integrity"]["balanced"]
        assert len(result["replayed_ledger_entries"])==1 and len(result["replayed_allocations"])==1
        checks.append("actual_receipt_and_allocation_credited_once")
    finally:
        frappe.db.rollback()
    assert not frappe.db.exists("Item",name)
    assert not frappe.db.exists("Stock Ledger Entry",{"item_code":name})
    assert receipt_name and not frappe.db.exists("Stock Entry",receipt_name)
    assert allocation_name and not frappe.db.exists("Storage Allocation",allocation_name)
    assert not frappe.db.exists("GL Entry",{"voucher_type":"Stock Entry","voucher_no":receipt_name})
    return {"passed":len(checks),"checks":checks,"warehouse_delta":10,"location_delta":10,
        "rollback_verified":True,"feature_enabled":False}
