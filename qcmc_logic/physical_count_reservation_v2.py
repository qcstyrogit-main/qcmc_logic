"""Persistent scope reservations, isolated from legacy posting.

All writers use the same warehouse row mutex, then locking reads. There are
no commits or whitelisted mutation endpoints here. This is a reservation
registry, not yet an inventory movement lock; do not enable in normal use
until movement hooks and the count lifecycle are integrated.
"""
import json

import frappe
from frappe.utils import now_datetime

from qcmc_logic.physical_count_scope_v2 import CountScope
from qcmc_logic.patches.add_physical_count_v2_reservation import DOCTYPE


def _enabled():
    return str(frappe.conf.get("qcmc_physical_count_v2_reservations", 0)).strip().lower() in {"1", "true"}


def _require_enabled():
    if not _enabled():
        raise ValueError("V2 reservations are disabled")


def _lock_warehouse(warehouse):
    rows = frappe.db.sql(
        "select name from `tabWarehouse` where name=%s for update",
        (warehouse,))
    if not rows:
        raise ValueError("Unknown warehouse")


def _scope_json(scope):
    return json.dumps([{"item": s.item, "location": s.location}
                       for s in scope.selectors],
                      sort_keys=True, separators=(",", ":"))


def _read_scope(row):
    return CountScope.from_payload(row.warehouse, row.count_mode,
                                   json.loads(row.scope_json))


def _active_rows(warehouse):
    return frappe.db.sql("""
        select name, reconciliation, warehouse, count_mode, scope_json
        from `tabQCMC Physical Count Reservation`
        where warehouse=%s and reservation_state='Active'
        order by name for update
        """, (warehouse,), as_dict=True)


def _conflicts_locked(scope, exclude=None):
    from qcmc_logic.physical_count_tracked_reservation_v2 import conflicts as tracked_conflicts
    return [row.reconciliation for row in _active_rows(scope.warehouse)
            if row.reconciliation != exclude and scope.overlaps(_read_scope(row))]+tracked_conflicts(scope)


def _validate_selectors(scope):
    for selector in scope.selectors:
        if selector.item and not frappe.db.exists("Item", {
            "name": selector.item, "disabled": 0, "is_stock_item": 1,
        }):
            raise ValueError("Scope contains an invalid stock item")
        if selector.location and not frappe.db.exists("Storage Location", {
            "name": selector.location, "custom_warehouse": scope.warehouse,
            "disabled": 0, "is_group": 0,
        }):
            raise ValueError("Scope contains an invalid Storage Location")


def reserve_scope(reconciliation, scope):
    """Reserve a saved draft scope. Caller owns commit/rollback.

    Internal only. Cannot change or reactivate an existing reservation.
    No baseline capture or movement enforcement in this increment.
    """
    _require_enabled()
    if not isinstance(scope, CountScope):
        raise ValueError("CountScope required")
    _lock_warehouse(scope.warehouse)
    rows = frappe.db.sql("""
        select name, docstatus, workflow_state, set_warehouse, custom_physical_count
        from `tabStock Reconciliation` where name=%s for update
        """, (reconciliation,), as_dict=True)
    if not rows:
        raise ValueError("Unknown reconciliation")
    row = rows[0]
    if (row.docstatus != 0 or not row.custom_physical_count
            or row.set_warehouse != scope.warehouse
            or row.workflow_state not in ("Draft", "For Recon")):
        raise ValueError("Reservation requires a matching open Physical Count")
    doc = frappe.get_doc("Stock Reconciliation", reconciliation)
    doc.check_permission("write")
    _validate_selectors(scope)
    existing = frappe.db.sql("""
        select name, reconciliation, warehouse, count_mode, scope_json, reservation_state
        from `tabQCMC Physical Count Reservation`
        where reconciliation=%s for update
        """, (reconciliation,), as_dict=True)
    if existing:
        old = existing[0]
        prior = _read_scope(old)
        if (old.reservation_state == "Active" and prior.warehouse == scope.warehouse
                and prior.mode == scope.mode and set(prior.selectors) == set(scope.selectors)):
            return {"reservation": old.name, "created": False}
        raise ValueError("Existing reservation cannot be replaced or reactivated")
    conflicts = _conflicts_locked(scope)
    if conflicts:
        raise ValueError("Overlapping Physical Count: " + ", ".join(conflicts))
    reservation = frappe.get_doc({
        "doctype": DOCTYPE, "reconciliation": reconciliation,
        "warehouse": scope.warehouse, "count_mode": scope.mode.value,
        "scope_json": _scope_json(scope), "reservation_state": "Active",
        "reserved_at": now_datetime(), "reserved_by": frappe.session.user,
    }).insert(ignore_permissions=True)
    return {"reservation": reservation.name, "created": True}


def movement_conflicts(warehouse, item=None, location=None):
    """Internal check under warehouse mutex; caller must retain transaction lock.

    Not wired into stock movement hooks yet.
    """
    _require_enabled()
    _lock_warehouse(warehouse)
    from qcmc_logic.physical_count_tracked_reservation_v2 import movement_conflicts as tracked_conflicts
    return [row.reconciliation for row in _active_rows(warehouse)
            if _read_scope(row).may_touch_movement(warehouse, item, location)]+tracked_conflicts(warehouse,item)


def release_closed(reconciliation, warehouse, reason):
    """Release only after actual submission/cancellation, within caller transaction."""
    _require_enabled()
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("Release reason required")
    _lock_warehouse(warehouse)
    rows = frappe.db.sql("""
        select docstatus, set_warehouse from `tabStock Reconciliation`
        where name=%s for update
        """, (reconciliation,), as_dict=True)
    if not rows or rows[0].set_warehouse != warehouse or rows[0].docstatus not in (1, 2):
        raise ValueError("Release requires submitted or cancelled reconciliation")
    frappe.get_doc("Stock Reconciliation", reconciliation).check_permission("write")
    reservations = [row for row in _active_rows(warehouse)
                    if row.reconciliation == reconciliation]
    if not reservations:
        return False
    frappe.db.set_value(DOCTYPE, reservations[0].name, {
        "reservation_state": "Released", "released_at": now_datetime(),
        "released_by": frappe.session.user, "release_reason": reason.strip(),
    })
    return True
