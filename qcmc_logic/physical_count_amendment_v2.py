"""Controlled local amendment: fresh count, never copy old physical counts.

The cancelled source stays intact; the amendment has a new reservation,
baseline, count journal and independent review. No commit or public API.
"""
from uuid import uuid4
import json
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic import physical_count_lifecycle_v2 as lifecycle
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_close_rehearsal_v2 as closing
from qcmc_logic import physical_count_published_balance_v2 as published
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.physical_count_close_v2 import load_audit
from qcmc_logic.physical_count_cancel_rehearsal_v2 import restored_checkpoint
from qcmc_logic.physical_count_session_v2 import _actor,_table
from qcmc_logic.utils import check_warehouse_access

def create(source):
    if not closing.persistence_enabled():
        raise frappe.PermissionError("Persistent V2 amendment is disabled")
    actor=_actor("Stock Manager")
    wh=frappe.db.get_value("Stock Reconciliation",source,"set_warehouse")
    if not wh or not check_warehouse_access(actor,wh,require_transact=True):
        raise frappe.PermissionError("Warehouse transaction access denied")
    sp="pcv2_amend_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        registry._lock_warehouse(wh)
        original=frappe.get_doc("Stock Reconciliation",source)
        original.check_permission("read")
        if original.docstatus!=2 or original.set_warehouse!=wh or not original.custom_physical_count:
            raise ValueError("Cancelled V2 physical count required")
        audit,plan=load_audit(source)
        if audit.close_state!="Cancelled":
            raise ValueError("Cancelled V2 close audit required")
        for row in plan["main_items"]:
            records=published._rows(wh,row["item_code"])
            if not records or records[0].reconciliation!=source:
                raise ValueError("Newer reconciliation requires separate corrective count")
            restored_checkpoint(published._decode(records[0]))
        existing=frappe.db.sql("select name,docstatus from "+_table("Stock Reconciliation")
            +" where amended_from=%s and docstatus!=2 for update",(source,),as_dict=True)
        if existing:
            if len(existing)!=1:
                raise ValueError("Multiple amendments require investigation")
            doc=frappe.get_doc("Stock Reconciliation",existing[0].name)
            doc.check_permission("read")
            if doc.set_warehouse!=wh or not doc.custom_physical_count or not frappe.db.exists(registry.DOCTYPE,doc.name):
                raise ValueError("Existing amendment is not a controlled V2 count")
            return {"reconciliation":doc.name,"source":source,"replayed":True}
        base=frappe.db.get_value(baseline.DOCTYPE,{"reservation":source},
            ["reservation","warehouse","captured_at","snapshot_json","snapshot_sha256"],as_dict=True)
        if not base:
            raise ValueError("Source baseline missing")
        snapshot=baseline._verify(base)
        if snapshot["reconciliation"]!=source or snapshot["warehouse"]!=wh:
            raise ValueError("Source baseline identity mismatch")
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=original.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1;doc.workflow_state="Draft"
        doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=original.expense_account,original.cost_center
        doc.amended_from=source
        # Main items are regenerated only at close. No old quantities copied.
        doc.insert()
        started=lifecycle.start(doc.name,wh,snapshot["mode"],snapshot["selectors"])
        return {"reconciliation":doc.name,"source":source,"replayed":False,"start":started}
    except Exception:
        frappe.db.rollback(save_point=sp)
        raise
