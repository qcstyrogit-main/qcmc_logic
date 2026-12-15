"""Final distribution snapshot derived from an immutable close audit.

Internal close callback helper. It does not authorize submission, release
reservations or publish into operational readers. Current verification is
valid only immediately after posting, before subsequent stock movements.
"""
from qcmc_logic.physical_count_close_v2 import load_audit,voucher_references
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON
from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance
import frappe

def final_distribution(reconciliation):
    audit,plan=load_audit(reconciliation)
    if audit.close_state!="Closed":
        raise ValueError("Active closed audit required")
    refs=voucher_references(audit,plan)
    for ref in refs:
        if frappe.db.get_value(ref["voucher_type"],ref["voucher_name"],"docstatus")!=1:
            raise ValueError("Submitted native adjustment required")
    result={}
    for row in plan["main_items"]:
        item,wh=row["item_code"],row["warehouse"]
        if wh!=audit.warehouse:
            raise ValueError("Final distribution warehouse mismatch")
        target=quantity(row["target_qty"])
        ledger=_warehouse_ledger_balance(item,wh)
        if abs(quantity(ledger.qty_after_transaction)-target)>EPSILON:
            raise ValueError("Final distribution no longer matches warehouse ledger")
        locations={loc:quantity(q) for loc,q in row["location_quantities"].items()}
        if any(not frappe.db.exists("Storage Location",{"name":loc,"custom_warehouse":wh,"disabled":0,"is_group":0}) for loc in locations):
            raise ValueError("Final distribution requires active leaf locations")
        result[item]={"target_qty":target,"locations":locations}
    return {"reconciliation":reconciliation,"warehouse":audit.warehouse,"audit_sha256":audit.plan_sha256,
            "native_voucher":audit.native_voucher,"native_vouchers":refs,"items":result,
            "global_balance_applied":False,"posting_authorized":False}
