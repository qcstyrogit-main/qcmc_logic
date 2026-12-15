"""Stock Reconciliation V2: read-only shadow inventory projection.

This deliberately does not replace production-facing balance readers yet.
The bulk legacy projection preserves the existing single-location attribution rules.
Results are diagnostic, not proof of physical quantity or a posting authorization.
"""
from decimal import Decimal, InvalidOperation

import frappe

EPSILON = Decimal("0.000000001")
MAX_SCOPE_ITEMS = 250
MAX_SCOPE_PAIRS = 10000


def quantity(value):
    """Reject invalid/non-finite quantities instead of silently returning zero."""
    if value is None or isinstance(value, bool) or str(value).strip() == "":
        raise ValueError("Quantity is required")
    try:
        result = Decimal(str(value).strip().replace(",", ""))
    except InvalidOperation as exc:
        raise ValueError("Invalid quantity") from exc
    if not result.is_finite():
        raise ValueError("Quantity must be finite")
    return result


def integrity(warehouse_qty, locations):
    """Keep negative, zero, positive and unallocated quantities distinct."""
    book = quantity(warehouse_qty)
    balances = {key: quantity(value) for key, value in locations.items()}
    positive = sum((q for q in balances.values() if q > EPSILON), Decimal(0))
    negative = sum((q for q in balances.values() if q < -EPSILON), Decimal(0))
    signed = sum(balances.values(), Decimal(0))
    gap = book - signed
    return {
        "warehouse_qty": book,
        "positive_qty": positive,
        "negative_qty": negative,
        "signed_location_qty": signed,
        "unallocated_qty": max(Decimal(0), gap),
        "overallocated_qty": max(Decimal(0), -gap),
        "negative_locations": {k: q for k, q in balances.items() if q < -EPSILON},
        "balanced": abs(gap) <= EPSILON and not any(q < -EPSILON for q in balances.values()) and book >= 0,
    }


def build_count_plan(warehouse_qty, baseline, approved, *, full_warehouse=False,
                     preserve_unallocated=False):
    """Pure planning primitive. Not a posting method.

    For full counts every known location requires an explicit count, including
    zero. Partial counts preserve untouched locations. A pre-existing integrity
    exception blocks partial plans; it must be investigated independently.
    """
    book = quantity(warehouse_qty)
    before = {k: quantity(v) for k, v in baseline.items()}
    counts = {k: quantity(v) for k, v in approved.items()}
    if not counts or any(not k for k in counts):
        raise ValueError("Explicit location counts are required")
    if any(q < 0 for q in counts.values()):
        raise ValueError("Approved count cannot be negative")
    state = integrity(book, before)
    if full_warehouse:
        if set(before) - set(counts):
            raise ValueError("Uncounted locations require explicit review")
        if not state["balanced"] and not (
            preserve_unallocated and not state["negative_locations"]
            and state["overallocated_qty"] <= EPSILON and book >= 0
        ):
            raise ValueError("Resolve existing inventory discrepancies before planning")
        final = counts
    else:
        if not state["balanced"] and not (
            preserve_unallocated and not state["negative_locations"]
            and state["overallocated_qty"] <= EPSILON and book >= 0
        ):
            raise ValueError("Resolve existing inventory discrepancies before planning")
        final = {**before, **counts}
    unallocated = state["unallocated_qty"] if preserve_unallocated else Decimal(0)
    target = sum(final.values(), Decimal(0)) + unallocated
    return {
        "target_qty": target, "warehouse_delta": target - book,
        "location_quantities": final, "preserved_unallocated": unallocated,
        "location_deltas": {k: final[k] - before.get(k, Decimal(0)) for k in final},
    }


def _candidate_locations(item_code, warehouse, outbound=None):
    """Discover even non-positive and outgoing-only locations, not just positives."""
    rows = frappe.db.sql("""
        select coalesce(nullif(pcr.location, ''), pcr.inventory_location) as location
        from `tabQCMC Physical Count Result` pcr
        join `tabStock Reconciliation` sr on sr.name=pcr.parent
        where sr.docstatus=1 and sr.custom_physical_count=1
          and pcr.item_code=%(item)s and pcr.warehouse=%(warehouse)s
        union
        select wal.actual_location from `tabWarehouse Allocation Location` wal
        join `tabStorage Allocation` wa on wa.name=wal.parent
        where wa.docstatus=1 and wa.status='Completed' and wal.status='VERIFIED'
          and wal.item_code=%(item)s and wa.warehouse=%(warehouse)s
        union
        select source_location from `tabLocation Transfer`
        where docstatus=1 and item_code=%(item)s and warehouse=%(warehouse)s
        union
        select target_location from `tabLocation Transfer`
        where docstatus=1 and item_code=%(item)s and warehouse=%(warehouse)s
        union
        select location from `tabStock Ledger Entry`
        where is_cancelled=0 and item_code=%(item)s and warehouse=%(warehouse)s
        """, {"item": item_code, "warehouse": warehouse}, as_dict=True)
    from qcmc_logic.physical_count_bulk_projection_v2 import outgoing
    locations = {row.location for row in rows if row.location}
    for source in (outbound if outbound is not None else outgoing(warehouse,item_code)):
        locations.update(row["location"] for row in source if row.get("location"))
    return sorted(locations)


def inspect_item(item_code, warehouse):
    """Internal current-state diagnostic, intentionally not whitelisted.

    A per-location legacy reader is not sufficient for batch/serial identities,
    historical cutoffs or concurrent writes. Reject tracked items until that
    projection exists. Do not use this function to authorize posting.
    """
    from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance
    item = frappe.db.get_value("Item", item_code,
                               ["has_batch_no", "has_serial_no"], as_dict=True)
    if not item:
        raise ValueError("Unknown item")
    if item.has_batch_no or item.has_serial_no:
        raise ValueError("Batch/serial projection not implemented")
    if not frappe.db.exists("Warehouse", warehouse):
        raise ValueError("Unknown warehouse")
    from qcmc_logic.physical_count_published_balance_v2 import read as read_published
    published=read_published(item_code,warehouse)
    if published is not None:
        return {**published,"item_code":item_code,"warehouse":warehouse}
    ledger = _warehouse_ledger_balance(item_code, warehouse)
    from qcmc_logic.physical_count_bulk_projection_v2 import outgoing,balances
    outbound=outgoing(warehouse,item_code)
    locations=balances(item_code,warehouse,_candidate_locations(item_code,warehouse,outbound),outbound)
    result = integrity(ledger.qty_after_transaction, locations)
    result.update(item_code=item_code, warehouse=warehouse, locations=locations,
                  valuation_rate=quantity(ledger.valuation_rate), diagnostic_only=True)
    return result


def inspect_items(warehouse, item_codes):
    """One consistent signed projection contract for V2 reports and planning.

    Explicit bounded item list; aggregate historical sources per item while
    retaining signed and zero balances. Never substitute legacy positive-only
    bulk totals. Published items use their own verified checkpoint reader.
    """
    if not isinstance(item_codes,(list,tuple,set)) or not item_codes:
        raise ValueError("Explicit item list required")
    if any(not isinstance(i,str) or not i.strip() for i in item_codes):
        raise ValueError("Invalid item code")
    codes=sorted(set(item_codes))
    if len(codes)>MAX_SCOPE_ITEMS:
        raise ValueError("Maximum %s items per diagnostic projection"%MAX_SCOPE_ITEMS)
    result={}
    pairs=0
    for item in codes:
        state=inspect_item(item,warehouse)
        pairs+=len(state["locations"])
        if pairs>MAX_SCOPE_PAIRS:
            raise ValueError("Projection exceeds bounded location-pair limit")
        result[item]=state
    return result
