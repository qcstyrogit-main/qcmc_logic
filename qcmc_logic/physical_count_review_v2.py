"""Read-only V2 item review. Never authorizes stock posting.

Current shadow inventory is not yet a historical or transaction-locked snapshot.
Legacy cost-accounting values retain their existing interpretation until a
separate correction-presence migration exists.
"""
from qcmc_logic.inventory_balance_v2 import build_count_plan, integrity, quantity
from qcmc_logic.physical_count_scope_v2 import Mode


def review_item(scope, item, warehouse_qty, baseline, counts):
    before = {loc: quantity(qty) for loc, qty in baseline.items()}
    approved = {loc: quantity(qty) for loc, qty in counts.items()}
    state = integrity(warehouse_qty, before)
    missing = [loc for _, loc in scope.missing_counts(
        ((item, loc) for loc, qty in before.items() if qty != 0 or scope.mode is Mode.FULL),
        ((item, loc) for loc in approved))]
    outside = [loc for _, loc in scope.outside_counts(
        (item, loc) for loc in approved)]
    blockers = []
    if missing:
        blockers.append("UNCOUNTED_IN_SCOPE")
    if outside:
        blockers.append("COUNT_OUTSIDE_SCOPE")
    if any(qty < 0 for qty in approved.values()):
        blockers.append("NEGATIVE_APPROVED_COUNT")
    if not state["balanced"]:
        blockers.append("EXISTING_INVENTORY_DISCREPANCY")
    if not approved:
        blockers.append("NO_EXPLICIT_COUNTS")
    plan = None
    if not blockers:
        # Partial counts preserve historical zero-only locations without
        # pretending they were counted. Full counts require explicit zeros.
        planning_baseline = {loc: qty for loc, qty in before.items()
                             if qty != 0 or loc in approved}
        plan = build_count_plan(warehouse_qty, planning_baseline, approved,
                                full_warehouse=scope.mode is Mode.FULL)
        plan["location_quantities"].update({
            loc: qty for loc, qty in before.items()
            if loc not in plan["location_quantities"]
        })
    return {
        "item_code": item, "mode": scope.mode.value,
        "warehouse": scope.warehouse, "missing_locations": missing,
        "outside_locations": outside, "integrity": state,
        "blockers": blockers, "plan": plan, "diagnostic_only": True,
        "posting_authorized": False,
    }


def review_draft_item(doc, scope, item):
    """Read an existing draft and project one untracked item.

    Not a complete warehouse review; callers must enumerate all affected items
    separately. No permission bypass, persistence or submission.
    """
    from qcmc_logic.inventory_balance_v2 import inspect_item
    from qcmc_logic.physical_count_grouping import aggregate_physical_count_locations
    from qcmc_logic.overrides.stock_reconciliation import effective_physical_count

    doc.check_permission("read")
    if doc.docstatus != 0 or not doc.get("custom_physical_count"):
        raise ValueError("An unsubmitted Physical Count is required")
    if scope.warehouse != doc.set_warehouse:
        raise ValueError("Scope warehouse differs from document warehouse")
    state = inspect_item(item, scope.warehouse)
    rows = [row for row in doc.get("custom_physical_count_results") or []
            if row.item_code == item]
    if any(row.warehouse != scope.warehouse or row.get("batch_no") or
           row.get("serial_no") for row in rows):
        raise ValueError("Mixed warehouses or tracked identities are not supported")
    counts = {}
    for key, aggregate in aggregate_physical_count_locations(rows, effective_physical_count).items():
        location = key[2]
        if not location or location in counts:
            raise ValueError("Unallocated or ambiguous location count")
        counts[location] = aggregate.effective_count
    report = review_item(scope, item, state["warehouse_qty"], state["locations"], counts)
    report["document"] = doc.name
    report["counted_locations"] = len(counts)
    return report
