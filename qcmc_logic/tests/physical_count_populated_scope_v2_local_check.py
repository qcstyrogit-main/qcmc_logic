"""Populated 60-SKU Full Warehouse baseline acceptance, rollback-only."""
from time import perf_counter,sleep
from uuid import uuid4
from unittest.mock import patch
import frappe
from frappe.utils import nowdate,nowtime,now_datetime
from qcmc_logic import physical_count_full_scope_v2 as full
from qcmc_logic import physical_count_lifecycle_v2 as lifecycle
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.inventory_balance_v2 import inspect_items,quantity
from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local, disabled feature only")
    ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    source=frappe.get_doc("Item","EIEHB1BL50")
    suffix=uuid4().hex[:10].upper()
    codes=["PCV2-SCALE-"+suffix+"-"+str(i).zfill(3) for i in range(60)]
    loc="PCV2-SCALE-"+suffix
    wh=receipt=allocation=parent=None
    checks=[]
    before=tuple(frappe.db.count(d) for d in (registry.DOCTYPE,baseline.DOCTYPE))
    try:
        w=frappe.get_doc({"doctype":"Warehouse","warehouse_name":loc,
            "company":ref.company,"parent_warehouse":frappe.db.get_value("Warehouse",ref.set_warehouse,"parent_warehouse"),
            "is_group":0,"custom_wh_code":frappe.db.get_value("Warehouse",ref.set_warehouse,"custom_wh_code")}).insert(ignore_permissions=True)
        wh=w.name
        frappe.get_doc({"doctype":"Storage Location","location_code":loc,"location_name":loc,
            "location_type":"Bin","custom_warehouse":wh,"is_group":0}).insert(ignore_permissions=True)
        d=frappe.new_doc("Stock Entry")
        d.company,d.purpose,d.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
        d.posting_date,d.posting_time=nowdate(),nowtime();d.apply_putaway_rule=0
        if d.meta.has_field("custom_storage_allocation_enabled"): d.custom_storage_allocation_enabled=0
        if d.meta.has_field("custom_wh_code"): d.custom_wh_code="PCOUNT"
        for item in codes:
            frappe.get_doc({"doctype":"Item","item_code":item,"item_name":item,"item_group":source.item_group,
                "stock_uom":source.stock_uom,"custom_inventory_group":source.custom_inventory_group,
                "is_stock_item":1,"valuation_method":"Moving Average"}).insert(ignore_permissions=True)
            d.append("items",{"item_code":item,"qty":10,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                "conversion_factor":1,"t_warehouse":wh,"basic_rate":10,"set_basic_rate_manually":1,
                "expense_account":ref.expense_account,"cost_center":ref.cost_center})
        d.insert(ignore_permissions=True);receipt=d.name;d.submit()
        a=frappe.new_doc("Storage Allocation")
        a.company,a.warehouse,a.status=ref.company,wh,"Completed"
        a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
        for r in d.items:
            a.append("items",{"item_code":r.item_code,"uom":source.stock_uom,"qty":10,"putaway_qty":10,"remaining_qty":0})
            a.append("locations",{"item_code":r.item_code,"warehouse":wh,"source_doctype":"Stock Entry","source_document":d.name,
                "source_row":r.name,"stock_uom":source.stock_uom,"actual_location":loc,"actual_qty":10,
                "original_qty":10,"suggested_qty":10,"suggested_location":loc,"status":"VERIFIED","allocation_id":str(uuid4())})
        a.flags.ignore_permissions=True;a.insert(ignore_permissions=True);allocation=a.name;a.submit()
        assert full.discover(wh)==codes
        checks.append("60_actual_stocked_items_discovered")
        values=inspect_items(wh,codes)
        assert all(v["warehouse_qty"]==10 and v["locations"]=={loc:10} and v["balanced"] for v in values.values())
        assert all(quantity(_current_inventory_quantity(i,wh,loc))==v["locations"][loc] for i,v in values.items())
        checks.append("60_actual_location_balances_match_reference")
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=ref.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1;doc.workflow_state="Draft";doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=ref.expense_account,ref.cost_center
        doc.append("items",{"item_code":codes[0],"warehouse":wh,"qty":10,"valuation_rate":10,"stock_uom":source.stock_uom})
        doc.insert(ignore_permissions=True);parent=doc.name
        sleep(1.2)
        with patch.object(registry,"_enabled",return_value=True):
            t=perf_counter()
            started=lifecycle.start(parent,wh,"Full Warehouse",[])
            elapsed=round(perf_counter()-t,3)
            assert started["items"]==60
            base=frappe.db.get_value(baseline.DOCTYPE,{"reservation":parent},
                ["reservation","warehouse","captured_at","snapshot_json","snapshot_sha256"],as_dict=True)
            snapshot=baseline._verify(base)
            assert len(snapshot["items"])==60 and len(snapshot["full_warehouse_manifest"]["required_pairs"])==60
            assert all(quantity(v["ledger"]["quantity"])==10 and quantity(v["locations"][loc])==10 for v in snapshot["items"].values())
            checks.append("60_item_atomic_full_baseline_captured")
            assert not lifecycle.start(parent,wh,"Full Warehouse",[])["baseline_created"]
            checks.append("large_scope_duplicate_start_safe")
    finally:
        frappe.db.rollback()
    assert wh and not frappe.db.exists("Warehouse",wh)
    assert parent and not frappe.db.exists("Stock Reconciliation",parent)
    assert receipt and not frappe.db.exists("Stock Entry",receipt)
    assert allocation and not frappe.db.exists("Storage Allocation",allocation)
    assert not frappe.db.exists("GL Entry",{"voucher_type":"Stock Entry","voucher_no":receipt})
    assert all(not frappe.db.exists("Item",i) and not frappe.db.exists("Stock Ledger Entry",{"item_code":i}) for i in codes)
    assert tuple(frappe.db.count(d) for d in (registry.DOCTYPE,baseline.DOCTYPE))==before
    return {"passed":len(checks),"checks":checks,"stocked_items":60,"location_pairs":60,
            "baseline_seconds":elapsed,"snapshot_bytes":len(base.snapshot_json.encode()),"rollback_verified":True,"feature_enabled":False}
