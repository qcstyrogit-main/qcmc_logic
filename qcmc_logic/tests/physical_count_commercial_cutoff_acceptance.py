"""Real commercial document submit and custom WT posting denial in private DB."""
from datetime import timedelta
from uuid import uuid4
import frappe
from frappe.utils import get_datetime
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.tests.physical_count_historical_repost_acceptance import snapshot
from qcmc_logic import physical_count_tracked_operational_v2 as op

def run(sites,checks,item,warehouse,batch):
    with conn(sites):
        assert frappe.conf.get("pcv2_disposable_acceptance")
        p,_,_,_=op.generation_chain(item,warehouse)[-1]
        cutoff=max(get_datetime(x) for x in (p["checkpoint_at"],p["after_history"]["cutoff"]) if x)
        before=cutoff-timedelta(days=1)
        base=snapshot(item,warehouse)
        company=frappe.db.get_value("Warehouse",warehouse,"company")
        uom=frappe.db.get_value("Item",item,"stock_uom")
        supplier=frappe.db.get_value("Purchase Receipt",{"company":company,"docstatus":1},"supplier")
        customer=frappe.db.get_value("Delivery Note",{"company":company,"docstatus":1},"customer")
        cc=frappe.db.get_value("Company",company,"cost_center")
        def rejected(label,fn):
            try:fn()
            except frappe.ValidationError as exc:
                assert "Backdated inventory movement" in str(exc),(label,str(exc))
            else:raise AssertionError(label+" accepted")
            checks.append({"test":label,"verified":True})
        for kind in ("Purchase Receipt","Purchase Invoice","Sales Invoice","Stock Reconciliation"):
            frappe.db.savepoint("pcv2_commercial")
            try:
                d=frappe.new_doc(kind)
                d.company=company;d.posting_date=before.date();d.posting_time=before.time();d.set_posting_time=1
                d.set_warehouse=warehouse
                if kind in ("Purchase Receipt","Purchase Invoice"):d.supplier=supplier
                if kind=="Sales Invoice":
                    d.customer=customer;d.custom_invoice_number="PCV2"+uuid4().hex[:6]
                if kind in ("Purchase Invoice","Sales Invoice"):
                    d.update_stock=1;d.due_date=before.date()
                if kind=="Purchase Invoice":d.bill_no="PCV2-"+uuid4().hex[:12];d.bill_date=before.date()
                if kind=="Stock Reconciliation":
                    d.purpose="Stock Reconciliation";d.expense_account=frappe.db.get_value("Company",company,"stock_adjustment_account");d.cost_center=cc
                    d.append("items",{"item_code":item,"warehouse":warehouse,"qty":3,"valuation_rate":10,"use_serial_batch_fields":1,"batch_no":batch})
                else:
                    d.append("items",{"item_code":item,"warehouse":warehouse,"qty":1,"rate":10,"uom":uom,"stock_uom":uom,"conversion_factor":1,"cost_center":cc,"use_serial_batch_fields":1,"batch_no":batch})
                # Real document validation and submission, no hook mocks.
                d.insert(ignore_permissions=True)
                rejected(kind+" actual backdated native submission blocked",d.submit)
            finally:frappe.db.rollback(save_point="pcv2_commercial")
            assert snapshot(item,warehouse)==base
        # Actual custom direct SLE posting functions. These negative tests
        # use persisted draft vouchers and do not claim full WT submission,
        # pick list, scanner receiving or intercompany lifecycle coverage.
        from qcmc_logic.customs import warehouse_transfer_events as wt
        from qcmc_logic.utils import _get_warehouse_is_province
        typ=frappe.db.get_value("Warehouse",warehouse,"warehouse_type")
        candidates=frappe.get_all("Warehouse",filters={"company":company,"warehouse_type":typ,"disabled":0,"is_group":0,"name":["!=",warehouse]},pluck="name")
        other=next(w for w in candidates if not _get_warehouse_is_province(w))
        for side in ("source","target"):
            frappe.db.savepoint("pcv2_actual_wt")
            try:
                d=frappe.new_doc("Warehouse Transfer")
                d.transfer_type="Warehouse Transfer";d.transfer_status="Draft"
                d.source_company=d.target_company=company
                d.source_warehouse,d.target_warehouse=(warehouse,other) if side=="source" else (other,warehouse)
                d.date_transferred=d.date_received=before.date()
                d.append("transfer_items",{"item_code":item,"item_name":item,"uom":uom,"issued_qty":1,"received_qty":1})
                d.insert(ignore_permissions=True)
                assert frappe.db.exists(d.doctype,d.name)
                fn=wt.create_source_stock_entry if side=="source" else wt.create_target_stock_entry
                rejected("Warehouse Transfer actual "+side+" posting path blocks earlier ledger timestamp",lambda:fn(d.name))
                assert not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Warehouse Transfer","voucher_no":d.name})
                assert not frappe.db.exists("GL Entry",{"voucher_type":"Warehouse Transfer","voucher_no":d.name})
            finally:frappe.db.rollback(save_point="pcv2_actual_wt")
            assert snapshot(item,warehouse)==base

        from time import sleep
        from frappe.utils import nowdate
        from qcmc_logic.physical_count_movement_guard_v2 import WT_IDENTITY_BLOCKER,guard_warehouse_transfer_identity
        sleep(1.1)
        for leg in ("covered_source","covered_destination_before_issue","covered_receiving"):
            frappe.db.savepoint("pcv2_actual_wt_identity")
            try:
                d=frappe.new_doc("Warehouse Transfer")
                d.transfer_type="Warehouse Transfer";d.transfer_status="Draft"
                d.source_company=d.target_company=company
                d.source_warehouse,d.target_warehouse=(warehouse,other) if leg=="covered_source" else (other,warehouse)
                d.date_transferred=d.date_received=nowdate()
                d.append("transfer_items",{"item_code":item,"item_name":item,"uom":uom,"issued_qty":1,"received_qty":1})
                d.insert(ignore_permissions=True)
                fn=wt.create_target_stock_entry if leg=="covered_receiving" else wt.create_source_stock_entry
                try:fn(d.name)
                except frappe.ValidationError as exc:assert WT_IDENTITY_BLOCKER in str(exc),(leg,str(exc))
                else:raise AssertionError("Unverified Warehouse Transfer accepted: "+leg)
                assert not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Warehouse Transfer","voucher_no":d.name})
                assert not frappe.db.exists("GL Entry",{"voucher_type":"Warehouse Transfer","voucher_no":d.name})
                checks.append({"test":"later actual Warehouse Transfer "+leg+" blocked before ledger mutation","verified":True})
            finally:frappe.db.rollback(save_point="pcv2_actual_wt_identity")
            assert snapshot(item,warehouse)==base
        guard_warehouse_transfer_identity({(warehouse,"PCV2-UNPUBLISHED-"+uuid4().hex[:8],None),(other,item,None)})
        checks.append({"test":"Warehouse Transfer identity guard does not restrict unpublished item scopes","verified":True})
