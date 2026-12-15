"""Persistent native WRR reversal in separate private connections."""
from decimal import Decimal
from time import sleep
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.physical_count_commercial_reversal_v2 import DOCTYPE,excluded
from qcmc_logic.physical_count_tracked_operational_v2 import read
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.wrr_allocation import linked_allocations

def run(sites,checks,item,warehouse,location,batch,publication):
    sleep(1.1)
    with conn(sites) as first:
        assert frappe.conf.get("pcv2_disposable_acceptance")
        assert valuation(item,warehouse)["stock_value"]==40
        company=frappe.db.get_value("Warehouse",warehouse,"company")
        uom=frappe.db.get_value("Item",item,"stock_uom")
        supplier=frappe.db.get_value("Purchase Receipt",{"company":company,"docstatus":1},"supplier")
        cc=frappe.db.get_value("Company",company,"cost_center")
        rule=frappe.get_doc({"doctype":"Putaway Rule","company":company,"item_code":item,"warehouse":warehouse,"location":location,"stock_uom":uom,"capacity":100,"stock_capacity":100,"priority":1})
        rule.insert(ignore_permissions=True)
        d=frappe.new_doc("Purchase Receipt")
        d.company=company;d.supplier=supplier;d.posting_date=nowdate();d.posting_time=nowtime();d.set_posting_time=1;d.set_warehouse=warehouse;d.apply_putaway_rule=1
        d.append("items",{"item_code":item,"warehouse":warehouse,"qty":1,"rate":10,"uom":uom,"stock_uom":uom,"conversion_factor":1,"cost_center":cc,"use_serial_batch_fields":1,"batch_no":batch})
        d.insert(ignore_permissions=True);d.submit()
        a=linked_allocations(d.name)[0]
        receipt,allocation,row=d.name,a.name,a.locations[0].name
        frappe.db.commit()
    with conn(sites) as second:
        assert first!=second
        assert frappe.db.get_value("Purchase Receipt",receipt,"docstatus")==1
        assert frappe.db.get_value("Storage Allocation",allocation,"docstatus")==1
        assert not frappe.db.exists(DOCTYPE,receipt)
        v=valuation(item,warehouse);s=read(item,warehouse)
        assert v["quantity"]==5 and v["stock_value"]==50 and s["warehouse_qty"]==5 and s["publication"]==publication
        frappe.get_doc("Purchase Receipt",receipt).cancel()
        audit=frappe.db.get_value(DOCTYPE,receipt,"payload_sha256")
        assert audit and len(audit)==64
        frappe.db.commit()
    with conn(sites) as third:
        assert third not in (first,second)
        assert frappe.db.get_value("Purchase Receipt",receipt,"docstatus")==2
        assert frappe.db.get_value("Storage Allocation",allocation,"docstatus")==2
        assert frappe.db.get_value(DOCTYPE,receipt,"payload_sha256")==audit
        assert frappe.db.count(DOCTYPE,{"receipt":receipt})==1 and row in excluded(item,warehouse)
        v=valuation(item,warehouse);s=read(item,warehouse)
        assert v["quantity"]==4 and v["stock_value"]==40 and s["warehouse_qty"]==4 and s["publication"]==publication
        assert s["subsequent_evidence_rows"]==0
        from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity
        assert _current_inventory_quantity(item,warehouse,location,batch)==4
        # A fresh read must also reject a corrupted native cancelled pair.
        frappe.db.savepoint("pcv2_committed_wrr_tamper")
        try:
            frappe.db.set_value("Warehouse Allocation Location",row,"actual_qty",2)
            try:read(item,warehouse)
            except ValueError as exc:assert "Commercial reversal" in str(exc),str(exc)
            else:raise AssertionError("Modified cancelled allocation accepted")
        finally:frappe.db.rollback(save_point="pcv2_committed_wrr_tamper")
        assert read(item,warehouse)["warehouse_qty"]==4
        checks.append({"test":"commercial receipt reversal committed and verified across three independent database connections","verified":True})
        checks.append({"test":"persisted commercial reversal rejects modified native allocation evidence","verified":True})
        # Native cancellation may create a queued repost. It must complete
        # normally before subsequent controlled reconciliation cancellation.
        jobs=frappe.get_all("Repost Item Valuation",filters={"docstatus":1,"status":"Queued","voucher_type":"Purchase Receipt","voucher_no":receipt},pluck="name")
        jobs+=frappe.get_all("Repost Item Valuation",filters={"docstatus":1,"status":"Queued","based_on":"Item and Warehouse","item_code":item,"warehouse":warehouse},pluck="name")
        jobs=sorted(set(jobs))
    from qcmc_logic.tests.physical_count_queued_repost_acceptance import enqueue_repost
    for job in jobs:enqueue_repost(sites,job,"Administrator")
    with conn(sites):
        assert read(item,warehouse)["warehouse_qty"]==4
        assert valuation(item,warehouse)["stock_value"]==40
        assert frappe.db.get_value(DOCTYPE,receipt,"payload_sha256")==audit
    return receipt
