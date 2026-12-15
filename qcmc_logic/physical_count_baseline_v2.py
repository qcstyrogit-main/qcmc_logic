"""Cutoff diagnostics and write-once baseline snapshots.

Current location projection uses legacy readers. It is NOT a historical
location projection or a posting authorization. Capture uses bounded explicit
or full-warehouse scopes and the actual server time; the caller must start a
fresh transaction before reservation/capture. The feature remains disabled.
"""
import hashlib
import json
from datetime import datetime

import frappe
from frappe.utils import get_datetime, now_datetime

from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic.inventory_balance_v2 import inspect_items, quantity
from qcmc_logic.patches.add_physical_count_v2_baseline import DOCTYPE
from qcmc_logic.physical_count_scope_v2 import Mode


def _serialize(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _digest(payload):
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _verify(row):
    if _digest(row.snapshot_json) != row.snapshot_sha256:
        raise ValueError("Baseline checksum mismatch")
    payload = json.loads(row.snapshot_json)
    if (payload.get("reservation") != row.reservation
            or payload.get("warehouse") != row.warehouse
            or get_datetime(payload.get("captured_at")) != get_datetime(row.captured_at)):
        raise ValueError("Baseline identity mismatch")
    return payload


def warehouse_at(item, warehouse, cutoff):
    """Read warehouse SLE quantity/rate as of inclusive posting timestamp.

    This describes surviving ledger entries now, not the historical state
    before any later backdated postings, cancellations or valuation reposts.
    """
    cutoff = get_datetime(cutoff)
    if not isinstance(cutoff, datetime) or cutoff > now_datetime():
        raise ValueError("Invalid or future inventory cutoff")
    rows = frappe.db.sql("""
        select name, posting_datetime, qty_after_transaction, valuation_rate
        from `tabStock Ledger Entry`
        where item_code=%s and warehouse=%s and is_cancelled=0
          and posting_datetime<=%s
        order by posting_datetime desc, creation desc, name desc
        limit 1
        """, (item, warehouse, cutoff), as_dict=True)
    if not rows:
        return {"ledger_entry": None, "posting_datetime": None,
                "quantity": "0", "valuation_rate": "0"}
    row = rows[0]
    return {"ledger_entry": row.name, "posting_datetime": str(row.posting_datetime),
            "quantity": str(quantity(row.qty_after_transaction)),
            "valuation_rate": str(quantity(row.valuation_rate))}


def _scope_items(scope):
    if scope.mode is Mode.FULL:
        from qcmc_logic.physical_count_full_scope_v2 import discover
        return discover(scope.warehouse)
    if any(s.item is None for s in scope.selectors):
        raise ValueError("Baseline capture currently requires explicit item scopes")
    return sorted({s.item for s in scope.selectors})


def capture(reservation, warehouse):
    """Create one diagnostic snapshot per active reservation; no commits.

    Does not accept a caller-provided date. Existing snapshot retries return
    the original payload, never replace it with a new reading.
    """
    registry._require_enabled()
    registry._lock_warehouse(warehouse)
    active = [r for r in registry._active_rows(warehouse) if r.name == reservation]
    if not active:
        raise ValueError("Active reservation required")
    row = active[0]
    doc = frappe.get_doc("Stock Reconciliation", row.reconciliation)
    doc.check_permission("write")
    if doc.docstatus != 0 or doc.set_warehouse != warehouse:
        raise ValueError("Open matching Physical Count required")
    scope = registry._read_scope(row)
    existing = frappe.db.sql("""
        select reservation, warehouse, captured_at, snapshot_json, snapshot_sha256
        from `tabQCMC Physical Count Baseline` where reservation=%s for update
        """, (reservation,), as_dict=True)
    if existing:
        return {"created": False, "snapshot": _verify(existing[0])}
    cutoff = now_datetime()
    # Frappe Datetime storage is second precision. The same cutoff is used
    # in the SQL query, payload and document field.
    cutoff = cutoff.replace(microsecond=0)
    items = {}
    evidence_bytes=0
    pair_count=0
    from qcmc_logic.inventory_balance_v2 import MAX_SCOPE_PAIRS
    projections=inspect_items(warehouse, _scope_items(scope))
    full_manifest=None
    if scope.mode is Mode.FULL:
        from qcmc_logic.physical_count_full_scope_v2 import manifest,leaf_locations
        full_manifest=manifest(warehouse,projections,leaf_locations(warehouse))
    for item, projected in projections.items():
        if quantity(projected.get("pending_receipt_qty",0))>0:
            raise ValueError("Complete pending receipt allocation before reserving physical count: "+item)
        ledger = warehouse_at(item, warehouse, cutoff)
        if quantity(ledger["quantity"]) != projected["warehouse_qty"]:
            raise ValueError("Warehouse balance differs from cutoff; resolve future or inconsistent entries")
        future = frappe.db.sql("""
            select name from `tabStock Ledger Entry`
            where item_code=%s and warehouse=%s and is_cancelled=0
              and posting_datetime>%s limit 1
            """, (item, warehouse, cutoff))
        if future:
            raise ValueError("Future-posted ledger entries prevent cutoff capture")
        locations = {loc: str(q) for loc, q in projected["locations"].items()}
        # Explicitly selected empty locations are still part of the count scope.
        for selector in scope.selectors:
            if selector.item == item and selector.location:
                locations.setdefault(selector.location, "0")
        from qcmc_logic.physical_count_checkpoint_v2 import freeze
        items[item] = {
            "movement_checkpoint": freeze(item,warehouse),
            "ledger": ledger,
            "locations": locations,
            "integrity": {k: v for k, v in projected.items()
                          if k not in {"locations", "item_code", "warehouse"}},
        }
        pair_count+=len(locations)
        if pair_count>MAX_SCOPE_PAIRS:
            raise ValueError("Baseline exceeds bounded location-pair limit")
        evidence_bytes+=len(_serialize({item:items[item]}).encode("utf-8"))
        if evidence_bytes>8*1024*1024:
            raise ValueError("Baseline exceeds 8 MiB pilot evidence budget; no partial capture")
    payload = {"version": 1, "reservation": reservation,
               "reconciliation": row.reconciliation, "warehouse": warehouse,
               "captured_at": str(cutoff), "mode": scope.mode.value,
               "selectors": json.loads(registry._scope_json(scope)), "items": items,
               "diagnostic_only": True, "posting_authorized": False,
               "location_projection": "legacy_current_not_historical"}
    if full_manifest is not None:
        payload['full_warehouse_manifest']=full_manifest
    encoded = _serialize(payload)
    if len(encoded.encode("utf-8"))>8*1024*1024:
        raise ValueError("Baseline exceeds 8 MiB pilot evidence budget; no partial capture")
    frappe.get_doc({
        "doctype": DOCTYPE, "reservation": reservation, "warehouse": warehouse,
        "captured_at": cutoff, "captured_by": frappe.session.user,
        "snapshot_json": encoded, "snapshot_sha256": _digest(encoded),
    }).insert(ignore_permissions=True)
    return {"created": True, "snapshot": json.loads(encoded)}


def review_snapshot(snapshot, item, approved_counts):
    """Pure read-only planning from stored quantities, not current stock."""
    from qcmc_logic.physical_count_scope_v2 import CountScope
    from qcmc_logic.physical_count_review_v2 import review_item
    scope = CountScope.from_payload(snapshot["warehouse"], snapshot["mode"],
                                   snapshot["selectors"])
    data = snapshot["items"][item]
    report = review_item(scope, item, data["ledger"]["quantity"],
                         data["locations"], approved_counts)
    report["captured_at"] = snapshot["captured_at"]
    report["posting_authorized"] = False
    return report
