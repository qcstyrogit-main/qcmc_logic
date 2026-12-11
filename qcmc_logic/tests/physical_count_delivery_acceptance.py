"""Private actual outbound Delivery Note and Pick List acceptance."""
from time import sleep
from uuid import uuid4
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.tests.physical_count_historical_repost_acceptance import snapshot
from qcmc_logic.physical_count_tracked_operational_v2 import read
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation

def run(sites,checks,item,warehouse,location,batch):
    with conn(sites):
        assert frappe.conf.get("pcv2_disposable_acceptance")
        original=snapshot(item,warehouse)
        company=frappe.db.get_value("Warehouse",warehouse,"company")
        customer=frappe.db.get_value("Delivery Note",{"company":company,"docstatus":1},"customer")
        uom=frappe.db.get_value("Item",item,"stock_uom")
        cc=frappe.db.get_value("Company",company,"cost_center")
        sleep(1.1)
        frappe.db.savepoint("pcv2_delivery")
        try:
            pick=frappe.new_doc("Pick List")
            pick.company=company;pick.customer=customer;pick.purpose="Delivery";pick.parent_warehouse=warehouse
            pick.pick_manually=1;pick.use_serial_batch_fields=1
            pick.append("locations",{"item_code":item,"warehouse":warehouse,"location":location,"qty":1,"stock_qty":1,"picked_qty":1,"uom":uom,"stock_uom":uom,"conversion_factor":1,"batch_no":batch,"use_serial_batch_fields":1})
            pick.insert();pick.submit()
            d=frappe.new_doc("Delivery Note")
            d.company=company;d.customer=customer;d.posting_date=nowdate();d.posting_time=nowtime();d.set_posting_time=1
            d.set_warehouse=warehouse
            d.custom_dr_number="PC"+uuid4().hex[:8]
            d.append("items",{"item_code":item,"warehouse":warehouse,"qty":1,"rate":20,"uom":uom,"stock_uom":uom,"conversion_factor":1,"cost_center":cc,"use_serial_batch_fields":1,"batch_no":batch,"against_pick_list":pick.name,"pick_list_item":pick.locations[0].name})
            d.insert()
            frappe.db.savepoint("pcv2_invalid_delivery_pick")
            try:
                frappe.db.set_value("Pick List Item",pick.locations[0].name,"location",None)
                try:d.submit()
                except frappe.ValidationError as exc:assert "exact verified single-row Pick List" in str(exc),str(exc)
                else:raise AssertionError("Missing physical pick location accepted")
                assert not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Delivery Note","voucher_no":d.name})
                assert not frappe.db.exists("GL Entry",{"voucher_type":"Delivery Note","voucher_no":d.name})
                checks.append({"test":"actual delivery without physical picked location rejected before posting","verified":True})
            finally:frappe.db.rollback(save_point="pcv2_invalid_delivery_pick")
            d.reload();d.submit()
            v=valuation(item,warehouse);s=read(item,warehouse)
            assert v["quantity"]==3 and v["stock_value"]==30 and s["warehouse_qty"]==3
            from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity
            assert _current_inventory_quantity(item,warehouse,location,batch)==3
            assert frappe.db.get_value("Pick List",pick.name,"status")=="Completed"
            checks.append({"test":"actual later Delivery Note and exact native Pick List batch withdrawal restores coherent balances","verified":True})
            from qcmc_logic.physical_count_delivery_v2 import DOCTYPE
            audit=frappe.db.get_value(DOCTYPE,d.name,"payload_sha256")
            assert audit and len(audit)==64
            from decimal import Decimal
            gl=frappe.get_all("GL Entry",filters={"voucher_type":"Delivery Note","voucher_no":d.name,"is_cancelled":0},fields=["debit","credit"])
            assert gl and sum(Decimal(str(x.debit)) for x in gl)==sum(Decimal(str(x.credit)) for x in gl)==Decimal(10),gl
            frappe.db.savepoint("pcv2_delivery_audit_tamper")
            try:
                frappe.db.set_value(DOCTYPE,d.name,"payload_sha256","0"*64)
                try:read(item,warehouse)
                except ValueError as exc:assert "Delivery evidence checksum" in str(exc)
                else:raise AssertionError("Modified delivery audit accepted")
            finally:frappe.db.rollback(save_point="pcv2_delivery_audit_tamper")
            assert read(item,warehouse)["warehouse_qty"]==3
            checks.append({"test":"outbound replay rejects altered delivery evidence checksum; native GL balanced","verified":True})
            frappe.db.savepoint("pcv2_delivery_pick_tamper")
            try:
                other=frappe.db.get_value("Storage Location",{"custom_warehouse":warehouse,"is_group":0,"disabled":0,"name":["!=",location]},"name")
                assert other
                frappe.db.set_value("Pick List Item",pick.locations[0].name,"location",other)
                try:read(item,warehouse)
                except (ValueError,frappe.ValidationError) as exc:assert "Delivery evidence changed" in str(exc) or "exact verified single-row Pick List" in str(exc),str(exc)
                else:raise AssertionError("Altered pick location accepted")
            finally:frappe.db.rollback(save_point="pcv2_delivery_pick_tamper")
            assert read(item,warehouse)["warehouse_qty"]==3
            checks.append({"test":"outbound replay rejects modified native pick location","verified":True})
            before=snapshot(item,warehouse)
            try:d.reload();d.cancel()
            except frappe.ValidationError as exc:assert "requires verified identity reversal review" in str(exc),str(exc)
            else:raise AssertionError("Unsupported delivery cancellation accepted")
            assert snapshot(item,warehouse)==before
            checks.append({"test":"published delivery cancellation denied without changing stock or financial evidence","verified":True})
        finally:frappe.db.rollback(save_point="pcv2_delivery")
        assert snapshot(item,warehouse)==original
