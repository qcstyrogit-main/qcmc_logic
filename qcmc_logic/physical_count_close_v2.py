"""Internal transaction boundary for experimental V2 close.

Not a whitelisted API and not called by the live workflow. The caller must
supply server-validated plan and transaction callbacks. A savepoint rolls back
all writes on failure; the surrounding Frappe request owns commit/rollback.
"""
from decimal import Decimal
from uuid import uuid4

import frappe

from qcmc_logic.inventory_balance_v2 import quantity, EPSILON


def native_rows(plan):
    """Build only changed warehouse rows; retain every item in the audit plan."""
    seen = set()
    result = []
    for row in plan["main_items"]:
        key = (row["item_code"], row["warehouse"])
        if not all(key) or key in seen:
            raise ValueError("Duplicate or invalid warehouse adjustment identity")
        seen.add(key)
        before = quantity(row["current_qty"])
        target = quantity(row["target_qty"])
        delta = quantity(row["warehouse_delta"])
        rate = quantity(row["valuation_rate"])
        locations = {k: quantity(v) for k, v in row["location_quantities"].items()}
        if before < 0 or target < 0 or any(not k or v < 0 for k,v in locations.items()):
            raise ValueError("Invalid inventory quantity")
        if abs(target - before - delta) > EPSILON or abs(sum(locations.values(), Decimal(0)) - target) > EPSILON:
            raise ValueError("Warehouse target does not reconcile to locations")
        if abs(delta) <= EPSILON:
            continue
        if rate <= 0:
            raise ValueError("Adjustment requires positive valuation")
        result.append({"item_code":key[0], "warehouse":key[1], "qty":float(target),
                       "valuation_rate":float(rate), "current_qty":float(before)})
    if not seen:
        raise ValueError("Empty close plan")
    return result


def execute(plan, post_native, persist_locations, verify, finalize):
    """Internal orchestration. No permission bypass or commit.

    This primitive cannot authorize Close Inventory: the eventual lifecycle
    must validate scope, cutoff, actor, pending sync and exact ledger state
    before invocation. All supplied callbacks must remain in this transaction.
    """
    rows = native_rows(plan)
    savepoint = "pcv2_" + uuid4().hex
    frappe.db.savepoint(savepoint)
    try:
        voucher = post_native(rows) if rows else None
        persist_locations(plan, voucher)
        verify(plan, voucher)
        finalize(plan, voucher)
        return voucher
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


def save_audit(reconciliation, warehouse, plan, native_voucher=None):
    """Internal audit persistence, within caller transaction.

    This does not submit the parent or publish its location state. The future
    lifecycle must own permissions and prove the parent, scope and approval.
    """
    from frappe.utils import now_datetime
    from qcmc_logic.physical_count_baseline_v2 import _serialize, _digest
    from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE
    if plan.get("native_voucher_mode")=="multi":
        raise ValueError("Multi-voucher plan requires complete manifest")
    rows = native_rows(plan)
    if any(row["warehouse"] != warehouse for row in plan["main_items"]):
        raise ValueError("Plan warehouse mismatch")
    if bool(rows) != bool(native_voucher):
        raise ValueError("Native voucher does not match plan")
    if frappe.db.exists(DOCTYPE, {"reconciliation":reconciliation}):
        raise ValueError("Close audit already exists")
    if native_voucher and frappe.db.get_value("Stock Reconciliation",native_voucher,"docstatus") != 1:
        raise ValueError("Submitted native voucher required")
    encoded = _serialize(plan)
    audit = frappe.get_doc({
        "doctype":DOCTYPE,"reconciliation":reconciliation,
        "warehouse":warehouse,"native_voucher":native_voucher,
        "closed_at":now_datetime(),"closed_by":frappe.session.user,
        "plan_json":encoded,"plan_sha256":_digest(encoded),"close_state":"Closed",
    }).insert(ignore_permissions=True)
    return audit.name


def load_audit(reconciliation):
    import json
    from qcmc_logic.physical_count_baseline_v2 import _digest
    from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE
    audit = frappe.get_doc(DOCTYPE,reconciliation)
    if _digest(audit.plan_json) != audit.plan_sha256:
        raise ValueError("Close audit checksum mismatch")
    return audit, json.loads(audit.plan_json)


def voucher_references(audit,plan):
    if plan.get("native_voucher_mode")=="multi":
        if audit.native_voucher:
            raise ValueError("Mixed legacy and multi-voucher audit")
        from qcmc_logic.physical_count_multi_voucher_v2 import references
        return references(audit,plan)
    if bool(native_rows(plan))!=bool(audit.native_voucher):
        raise ValueError("Native voucher does not match plan")
    return [{"voucher_type":"Stock Reconciliation","voucher_name":audit.native_voucher,"pick_list":None}] if audit.native_voucher else []

def cancel_audit(reconciliation, reason, check_dependencies, restore_locations, verify):
    """Internal cancellation boundary; not a workflow or permission endpoint.

    Callbacks must check current downstream movements and locks, restore the
    location state, and verify resulting balances. Caller holds warehouse
    mutex and must enforce permissions. No commits.
    """
    from frappe.utils import now_datetime
    from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("Cancellation reason required")
    savepoint = "pcv2_cancel_" + uuid4().hex
    frappe.db.savepoint(savepoint)
    try:
        # Use a locking read; no check-and-write race on the audit state.
        rows = frappe.db.sql(
            "select name from " + chr(96) + "tabQCMC Physical Count Close Audit"
            + chr(96) + " where name=%s for update", (reconciliation,))
        if not rows:
            raise ValueError("Close audit required")
        audit, plan = load_audit(reconciliation)
        if audit.close_state != "Closed":
            raise ValueError("Close audit already cancelled")
        movements, reservations = check_dependencies(audit, plan)
        assert_cancel_safe(audit.closed_at, movements, reservations)
        for ref in reversed(voucher_references(audit,plan)):
            voucher=frappe.get_doc(ref["voucher_type"],ref["voucher_name"])
            if voucher.docstatus!=1:
                raise ValueError("Native adjustment is not submitted")
            voucher.cancel()
            if ref["pick_list"]:
                pick=frappe.get_doc("Pick List",ref["pick_list"])
                if pick.docstatus!=1:
                    raise ValueError("Native adjustment pick is not submitted")
                pick.cancel()
        restore_locations(audit, plan)
        verify(audit, plan)
        frappe.db.set_value(DOCTYPE, audit.name, {
            "close_state":"Cancelled","cancelled_at":now_datetime(),
            "cancelled_by":frappe.session.user,"cancel_reason":reason.strip(),
        })
        return audit.name
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


def assert_cancel_safe(closed_at, subsequent_movements, active_reservations):
    """Conservative cancellation prerequisite; caller supplies verified events."""
    if not closed_at:
        raise ValueError("Recorded close time required")
    if subsequent_movements:
        raise ValueError("Subsequent inventory movements exist; use corrective reconciliation")
    if active_reservations:
        raise ValueError("Active Physical Count overlaps cancellation")
