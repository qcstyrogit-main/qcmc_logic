"""Real later Purchase Receipt and managed Storage Allocation, private clone."""
from decimal import Decimal
from time import sleep
from uuid import uuid4
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.tests.physical_count_historical_repost_acceptance import snapshot
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.physical_count_tracked_operational_v2 import read
from qcmc_logic.wrr_allocation import linked_allocations

def run(sites,checks,item,warehouse,location,batch,*,pending=True):
    with conn(sites):
        assert frappe.conf.get("pcv2_disposable_acceptance")
        original=snapshot(item,warehouse)
        company=frappe.db.get_value("Warehouse",warehouse,"company")
        uom=frappe.db.get_value("Item",item,"stock_uom")
        supplier=frappe.db.get_value("Purchase Receipt",{"company":company,"docstatus":1},"supplier")
        cc=frappe.db.get_value("Company",company,"cost_center")
        sleep(1.1)
        frappe.db.savepoint("pcv2_positive_wrr")
        try:
            rule=frappe.get_doc({"doctype":"Putaway Rule","company":company,"item_code":item,"warehouse":warehouse,"location":location,"stock_uom":uom,"capacity":100,"stock_capacity":100,"priority":1})
            rule.insert(ignore_permissions=True)
            d=frappe.new_doc("Purchase Receipt")
            d.company=company;d.supplier=supplier;d.posting_date=nowdate();d.posting_time=nowtime();d.set_posting_time=1
            d.set_warehouse=warehouse;d.apply_putaway_rule=1
            d.append("items",{"item_code":item,"warehouse":warehouse,"qty":1,"rate":10,"uom":uom,"stock_uom":uom,"conversion_factor":1,"cost_center":cc,"use_serial_batch_fields":1,"batch_no":batch})
            d.insert(ignore_permissions=True)
            drafts=linked_allocations(d.name)
            assert len(drafts)==1 and drafts[0].docstatus==0 and len(drafts[0].locations)==1
            assert drafts[0].locations[0].suggested_location==location
            d.submit()
            assert d.docstatus==1
            allocations=linked_allocations(d.name)
            assert len(allocations)==1 and allocations[0].docstatus==1 and allocations[0].status=="Completed"
            a=allocations[0];r=a.locations[0]
            assert r.source_doctype=="Purchase Receipt" and r.source_document==d.name and r.source_row==d.items[0].name and r.actual_location==location and r.actual_qty==1 and r.status=="VERIFIED"
            v=valuation(item,warehouse)
            assert v["quantity"]==5 and v["stock_value"]==50,v
            state=read(item,warehouse)
            assert state["warehouse_qty"]==5 and state["subsequent_evidence_rows"]==2,state
            from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity
            assert _current_inventory_quantity(item,warehouse,location,batch)==5
            gl=frappe.get_all("GL Entry",filters={"voucher_type":"Purchase Receipt","voucher_no":d.name,"is_cancelled":0},fields=["debit","credit"])
            assert gl and sum(Decimal(str(x.debit)) for x in gl)==sum(Decimal(str(x.credit)) for x in gl)==Decimal(10),gl
            if pending:checks.append({"test":"actual later Purchase Receipt and automatic Storage Allocation replay verified","verified":True})
            frappe.db.savepoint("pcv2_unallocated_wrr")
            try:
                unallocated=frappe.new_doc("Purchase Receipt")
                unallocated.company=company;unallocated.supplier=supplier;unallocated.posting_date=nowdate();unallocated.posting_time=nowtime();unallocated.set_posting_time=1
                unallocated.set_warehouse=warehouse;unallocated.apply_putaway_rule=0
                unallocated.append("items",{"item_code":item,"warehouse":warehouse,"qty":1,"rate":10,"uom":uom,"stock_uom":uom,"conversion_factor":1,"cost_center":cc,"use_serial_batch_fields":1,"batch_no":batch})
                unallocated.insert(ignore_permissions=True)
                try:unallocated.submit()
                except frappe.ValidationError as exc:assert "requires complete exact-source Storage Allocation" in str(exc),str(exc)
                else:raise AssertionError("Unallocated tracked Purchase Receipt accepted")
                assert not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Purchase Receipt","voucher_no":unallocated.name})
                assert not frappe.db.exists("GL Entry",{"voucher_type":"Purchase Receipt","voucher_no":unallocated.name})
                assert read(item,warehouse)["warehouse_qty"]==5
                if pending:checks.append({"test":"later tracked Purchase Receipt without allocation rejected before ledger posting","verified":True})
            finally:frappe.db.rollback(save_point="pcv2_unallocated_wrr")
            frappe.db.savepoint("pcv2_later_wrr_cancel")
            try:
                if pending:
                    before_cancel=snapshot(item,warehouse)
                    d.reload()
                    try:d.cancel()
                    except ValueError as exc:assert "Outstanding native valuation repost" in str(exc),str(exc)
                    else:raise AssertionError("Pending repost allowed commercial cancellation")
                    assert snapshot(item,warehouse)==before_cancel
                    checks.append({"test":"pending native repost prevents actual commercial cancellation","verified":True})
                else:
                    frappe.db.savepoint("pcv2_supplier_return")
                    try:
                        sleep(1.1)
                        ret=frappe.new_doc("Purchase Receipt")
                        ret.company=company;ret.supplier=supplier;ret.posting_date=nowdate();ret.posting_time=nowtime();ret.set_posting_time=1
                        ret.set_warehouse=warehouse;ret.is_return=1;ret.return_against=d.name;ret.apply_putaway_rule=0
                        ret.append("items",{"item_code":item,"warehouse":warehouse,"qty":-1,"rate":10,"uom":uom,"stock_uom":uom,"conversion_factor":1,"cost_center":cc,"use_serial_batch_fields":1,"batch_no":batch,"purchase_receipt_item":d.items[0].name})
                        ret.insert(ignore_permissions=True);ret.submit()
                        ra=linked_allocations(ret.name)[0]
                        assert ra.docstatus==1 and ra.locations[0].actual_qty==-1 and ra.locations[0].return_against_allocation==r.name
                        assert read(item,warehouse)["warehouse_qty"]==4 and valuation(item,warehouse)["stock_value"]==40
                        assert _current_inventory_quantity(item,warehouse,location,batch)==4
                        checks.append({"test":"actual native supplier return exact batch and original location withdraws 1 unit PHP10","verified":True})
                        # No independent return cancellation is authorized.
                        before_return_cancel=snapshot(item,warehouse)
                        try:ret.reload();ret.cancel()
                        except frappe.ValidationError as exc:assert "requires verified identity reversal review" in str(exc),str(exc)
                        else:raise AssertionError("Unsupported supplier return cancellation accepted")
                        assert snapshot(item,warehouse)==before_return_cancel
                        checks.append({"test":"unsupported native supplier return cancellation leaves ledger and allocation intact","verified":True})
                        frappe.db.savepoint("pcv2_return_source_tamper")
                        try:
                            frappe.db.set_value("Warehouse Allocation Location",ra.locations[0].name,"return_against_allocation",None)
                            try:read(item,warehouse)
                            except (ValueError,frappe.ValidationError) as exc:assert "verified identity withdrawal review" in str(exc),str(exc)
                            else:raise AssertionError("Unlinked supplier return accepted")
                        finally:frappe.db.rollback(save_point="pcv2_return_source_tamper")
                        assert read(item,warehouse)["warehouse_qty"]==4
                        checks.append({"test":"supplier return with altered original allocation rejected by replay","verified":True})
                    finally:frappe.db.rollback(save_point="pcv2_supplier_return")
                    frappe.db.savepoint("pcv2_wrr_dependency")
                    try:
                        sleep(1.1)
                        dependent=frappe.new_doc("Purchase Receipt")
                        dependent.company=company;dependent.supplier=supplier;dependent.posting_date=nowdate();dependent.posting_time=nowtime();dependent.set_posting_time=1
                        dependent.set_warehouse=warehouse;dependent.apply_putaway_rule=1
                        dependent.append("items",{"item_code":item,"warehouse":warehouse,"qty":1,"rate":10,"uom":uom,"stock_uom":uom,"conversion_factor":1,"cost_center":cc,"use_serial_batch_fields":1,"batch_no":batch})
                        dependent.insert(ignore_permissions=True);dependent.submit()
                        assert read(item,warehouse)["warehouse_qty"]==6
                        before_dependency=snapshot(item,warehouse)
                        d.reload()
                        try:d.cancel()
                        except frappe.ValidationError as exc:assert "requires verified identity reversal review" in str(exc),str(exc)
                        else:raise AssertionError("Receipt with subsequent movement was reversed")
                        assert snapshot(item,warehouse)==before_dependency
                        checks.append({"test":"subsequent native receipt prevents earlier commercial reversal","verified":True})
                    finally:frappe.db.rollback(save_point="pcv2_wrr_dependency")
                    d.reload();d.cancel()
                    from qcmc_logic.physical_count_commercial_reversal_v2 import DOCTYPE,excluded
                    assert frappe.db.get_value(d.doctype,d.name,"docstatus")==2
                    assert frappe.db.get_value(a.doctype,a.name,"docstatus")==2
                    assert frappe.db.exists(DOCTYPE,d.name) and r.name in excluded(item,warehouse)
                    assert read(item,warehouse)["warehouse_qty"]==4
                    assert valuation(item,warehouse)["stock_value"]==40
                    assert _current_inventory_quantity(item,warehouse,location,batch)==4
                    checks.append({"test":"actual later Purchase Receipt cancellation preserves audited history and restores 4 units PHP40","verified":True})
                    frappe.db.savepoint("pcv2_wrr_audit_tamper")
                    try:
                        frappe.db.set_value(DOCTYPE,d.name,"payload_sha256","0"*64)
                        try:read(item,warehouse)
                        except ValueError as exc:assert "Commercial reversal checksum mismatch" in str(exc),str(exc)
                        else:raise AssertionError("Tampered commercial reversal accepted")
                    finally:frappe.db.rollback(save_point="pcv2_wrr_audit_tamper")
                    assert read(item,warehouse)["warehouse_qty"]==4
                    checks.append({"test":"commercial reversal audit tamper rejected by operational reader","verified":True})
            finally:frappe.db.rollback(save_point="pcv2_later_wrr_cancel")
        finally:frappe.db.rollback(save_point="pcv2_positive_wrr")
        assert snapshot(item,warehouse)==original