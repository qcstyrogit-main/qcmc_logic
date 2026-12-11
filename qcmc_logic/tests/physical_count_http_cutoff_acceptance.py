"""Publication cutoff acceptance with actual private committed inventory.

Native Stock Entry submission is exercised in the calling suite. Here each
other real document type is passed through the registered guard with actual
published evidence; this does not claim full ERPNext voucher validation.
"""
from datetime import timedelta
from uuid import uuid4
import frappe
from frappe.utils import get_datetime
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic import physical_count_movement_guard_v2 as guard
from qcmc_logic import physical_count_tracked_operational_v2 as op
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation

def run(sites,checks,item,warehouse,location,batch,publication):
    with conn(sites):
        state=op.read(item,warehouse)
        assert state["warehouse_qty"]==4 and state["publication"]==publication and not state["subsequent_evidence_rows"]
        p,_,_,_=op.generation_chain(item,warehouse)[-1]
        cutoff=max(get_datetime(x) for x in (p["checkpoint_at"],p["after_history"]["cutoff"]) if x)
        before=cutoff-timedelta(seconds=2);after=cutoff+timedelta(seconds=2)
        def rejected(label,fn):
            try:fn()
            except frappe.ValidationError as exc:
                assert "Backdated inventory movement" in str(exc),(label,str(exc))
            else:raise AssertionError(label+" accepted")
            checks.append({"test":label,"verified":True})
        hooks=frappe.get_hooks("doc_events")
        for kind in sorted(guard.NATIVE_VOUCHERS-{"Stock Entry"}):
            assert guard.HOOK in hooks[kind]["before_submit"]
            assert guard.HOOK in hooks[kind]["before_cancel"]
            d=frappe.new_doc(kind)
            d.posting_date=before.date();d.posting_time=before.time()
            if kind in ("Sales Invoice","Purchase Invoice","POS Invoice"):d.update_stock=1
            d.append("items",{"item_code":item,"warehouse":warehouse})
            rejected(kind+" actual document guard rejects earlier posting",lambda:guard.guard_document(d,"before_submit"))
            # Cancellation of old non-PCV2 native evidence must fail closed.
            rejected(kind+" actual document guard rejects historical cancellation",lambda:guard.guard_document(d,"before_cancel"))
            d.posting_date=after.date();d.posting_time=after.time()
            guard.guard_document(d,"before_submit")
            checks.append({"test":kind+" guard accepts timestamp after checkpoint","verified":True})
            if kind in ("Sales Invoice","Purchase Invoice"):
                d.update_stock=0;d.posting_date=before.date();d.posting_time=before.time()
                guard.guard_document(d,"before_submit")
                checks.append({"test":kind+" non-stock document unaffected","verified":True})
        for kind,field in (("Storage Allocation","completed_at"),("Location Transfer","transferred_at")):
            assert guard.HOOK in hooks[kind]["before_submit"]
            d=frappe.new_doc(kind);d.warehouse=warehouse;d.set(field,before)
            if kind=="Storage Allocation":
                d.status="Completed";d.append("locations",{"item_code":item,"actual_location":location,"status":"VERIFIED"})
            else:
                d.item_code=item;d.source_location=location;d.target_location="B3GFAR2L1C11"
            rejected(kind+" actual document guard rejects backdated physical evidence",lambda:guard.guard_document(d,"before_submit"))
            rejected(kind+" actual document guard rejects historical cancellation",lambda:guard.guard_document(d,"before_cancel"))
            previous=frappe.copy_doc(d)
            d.set(field,after)
            # Call actual guard with prior document supplied by the framework.
            d._doc_before_save=previous
            rejected(kind+" guard rejects mutation of prior historical evidence",lambda:guard.guard_document(d,"before_update_after_submit"))
            d._doc_before_save=None
            guard.guard_document(d,"before_submit")
            checks.append({"test":kind+" later physical evidence passes cutoff guard","verified":True})
        rows=[frappe._dict(warehouse=warehouse,item_code=item,posting_date=before.date(),posting_time=before.time(),voucher_type="Warehouse Transfer",actual_qty=1)]
        rejected("direct Warehouse Transfer ledger guard rejects backdated routed row",lambda:guard.guard_ledger_rows(rows))
        rows[0].posting_date=after.date();rows[0].posting_time=after.time()
        guard.guard_ledger_rows(rows)
        checks.append({"test":"direct Warehouse Transfer ledger guard accepts later timestamp","verified":True})
        # Non-covered item has no publication and cannot be restricted by another item.
        d=frappe.new_doc("Stock Entry");d.posting_date=before.date();d.posting_time=before.time()
        d.append("items",{"item_code":"PCV2-UNPUBLISHED-"+uuid4().hex[:8],"t_warehouse":warehouse})
        guard.guard_document(d,"before_submit")
        checks.append({"test":"unpublished item unaffected by tracked cutoff","verified":True})
        # Historical initial stock and allocation documents are not the
        # adjustment vouchers. Their native cancellation must also be blocked.
        from qcmc_logic.physical_count_session_v2 import _table
        baseline=frappe.db.sql("select voucher_no from "+_table("Stock Ledger Entry")+" where item_code=%s and warehouse=%s and voucher_type=%s and is_cancelled=0 order by posting_date,posting_time,creation limit 1",(item,warehouse,"Stock Entry"))[0][0]
        allocation=frappe.db.get_value("Warehouse Allocation Location",{"source_doctype":"Stock Entry","source_document":baseline,"item_code":item},"parent")
        assert baseline!=p["footprint"]["voucher"] and allocation
        for kind,name in (("Storage Allocation",allocation),("Stock Entry",baseline)):
            frappe.db.savepoint("pcv2_actual_cutoff_cancel")
            try:
                d=frappe.get_doc(kind,name)
                assert d.docstatus==1
                rejected(kind+" real historical cancellation blocked before reversal",d.cancel)
            finally:frappe.db.rollback(save_point="pcv2_actual_cutoff_cancel")
            assert frappe.db.get_value(kind,name,"docstatus")==1
        frappe.db.savepoint("pcv2_actual_allocation_cutoff")
        try:
            d=frappe.copy_doc(frappe.get_doc("Storage Allocation",allocation))
            d.completed_at=before
            for row in d.locations:row.allocation_id=str(uuid4())
            d.insert(ignore_permissions=True)
            rejected("real backdated Storage Allocation submission blocked",d.submit)
        finally:frappe.db.rollback(save_point="pcv2_actual_allocation_cutoff")
        # Real subsequent ordinary receipt plus exact physical allocation
        # should remain supported, not just pass the timestamp check.
        from time import sleep
        from frappe.utils import nowdate,nowtime,now_datetime
        from decimal import Decimal
        from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _verify_gl
        sleep(1.1)
        frappe.db.savepoint("pcv2_ordinary_later_receipt")
        try:
            original=frappe.get_doc("Stock Entry",baseline)
            row=original.items[0]
            d=frappe.new_doc("Stock Entry")
            d.company,d.purpose,d.stock_entry_type=original.company,"Material Receipt","Material Receipt"
            d.posting_date,d.posting_time=nowdate(),nowtime();d.set_posting_time=1;d.apply_putaway_rule=0
            if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
            if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
            d.append("items",{"item_code":item,"qty":1,"uom":row.uom,"stock_uom":row.stock_uom,"conversion_factor":1,"t_warehouse":warehouse,"basic_rate":10,"basic_amount":10,"set_basic_rate_manually":1,"expense_account":row.expense_account,"cost_center":row.cost_center,"use_serial_batch_fields":1,"batch_no":batch})
            d.insert(ignore_permissions=True);d.submit()
            a=frappe.new_doc("Storage Allocation")
            a.company,a.warehouse,a.status=original.company,warehouse,"Completed"
            a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
            a.append("items",{"item_code":item,"uom":row.stock_uom,"qty":1,"putaway_qty":1,"remaining_qty":0})
            a.append("locations",{"item_code":item,"warehouse":warehouse,"source_doctype":"Stock Entry","source_document":d.name,"source_row":d.items[0].name,"stock_uom":row.stock_uom,"actual_location":location,"actual_qty":1,"original_qty":1,"suggested_qty":1,"suggested_location":location,"status":"VERIFIED","allocation_id":str(uuid4())})
            a.insert(ignore_permissions=True);a.submit()
            _verify_gl(d,Decimal(10))
            current=op.read(item,warehouse)
            assert current["warehouse_qty"]==5 and current["subsequent_evidence_rows"]==2
            v=valuation(item,warehouse);assert v["quantity"]==5 and v["stock_value"]==50
            from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity
            assert _current_inventory_quantity(item,warehouse,location,batch)==5
            checks.append({"test":"actual later ordinary receipt and physical allocation post and replay correctly","verified":True})
        finally:frappe.db.rollback(save_point="pcv2_ordinary_later_receipt")
        v=valuation(item,warehouse);assert v["quantity"]==4 and v["stock_value"]==40
        assert op.read(item,warehouse)["publication"]==publication
    from qcmc_logic.tests.physical_count_commercial_cutoff_acceptance import run as commercial
    commercial(sites,checks,item,warehouse,batch)
    from qcmc_logic.tests.physical_count_positive_commercial_acceptance import run as positive_commercial
    positive_commercial(sites,checks,item,warehouse,location,batch)
