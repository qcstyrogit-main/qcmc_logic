"""Read-only role-gated count projection. No document or stock mutations."""
from collections import Counter, defaultdict
import frappe
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_scope_v2 import CountScope
from qcmc_logic.physical_count_baseline_v2 import _verify, DOCTYPE as BASELINE

def count_tables(scope, progress_data, effective, uoms, scope_items=()):
    """Read-only count projection; never expose book balances or infer zero."""
    details = []
    totals = defaultdict(lambda: quantity(0))
    counted = Counter()
    expected = Counter()
    for pair in progress_data["scope_pairs"]:
        item, loc = pair["item"], pair["location"]
        key = (item, loc)
        if not scope.covers(scope.warehouse, item, loc):
            continue
        has_count = key in effective and pair["counted"]
        if pair["captured"]:
            expected[item] += 1
        if has_count:
            totals[item] += quantity(effective[key])
            counted[item] += 1
        details.append({
            "item": item, "location": loc, "uom": uoms.get(item),
            "counted_qty": str(quantity(effective[key])) if has_count else None,
            "counted": bool(has_count), "captured": bool(pair["captured"]),
        })
    remaining = Counter(row["item"] for row in details if row["captured"] and not row["counted"])
    items = [{"item": item, "warehouse": scope.warehouse, "uom": uoms.get(item),
              "counted_qty": str(totals[item]) if counted[item] else None,
              "counted_pairs": counted[item], "expected_pairs": expected[item],
              "remaining_pairs": remaining[item]}
             for item in sorted({row["item"] for row in details} | set(scope_items))]
    return {"items": items, "details": details}



# Retired display endpoint; retained only as local source history.
def inline_counts(reconciliation):
    from qcmc_logic.api.physical_count_dashboard_v2 import _authorized_doc, _reservation, _events, progress
    from qcmc_logic.api import physical_count_cost_review_v2 as review
    from qcmc_logic import physical_count_reservation_v2 as registry
    from qcmc_logic import physical_count_session_v2 as sessions
    doc, actor, roles = _authorized_doc(reconciliation)
    reservation = _reservation(doc)
    parents = frappe.db.sql("select workflow_state,docstatus,set_warehouse from "
        + sessions._table("Stock Reconciliation") + " where name=%s for update",
        (doc.name,), as_dict=True)
    if len(parents) != 1 or parents[0].set_warehouse != reservation.warehouse:
        raise ValueError("Reconciliation changed")
    scope = registry._read_scope(reservation)
    base = frappe.db.sql("select reservation,warehouse,captured_at,snapshot_json,snapshot_sha256 from "
        + sessions._table(BASELINE) + " where reservation=%s for update",
        (reservation.name,), as_dict=True)
    if len(base) > 1:
        raise ValueError("Multiple count baselines")
    snapshot = _verify(base[0]) if base else None
    if snapshot:
        frozen = CountScope.from_payload(snapshot["warehouse"], snapshot["mode"], snapshot["selectors"])
        if snapshot["reconciliation"] != doc.name or frozen != scope:
            raise ValueError("Baseline scope mismatch")
    original, _, _, _ = _events(doc.name, scope)
    effective, _, _ = review._corrections(doc.name, original, scope)
    p = progress(scope, snapshot, original, effective)
    scope_items = sorted(item for item in (snapshot or {}).get("items", {})
                         if scope.mode.value == "Full Warehouse" or any(s.item == item for s in scope.selectors))
    pair_items = sorted({r["item"] for r in p["scope_pairs"]} | set(scope_items))
    uoms = {r.name: r.stock_uom for r in frappe.get_all(
        "Item", filters={"name": ["in", pair_items]}, fields=["name", "stock_uom"]
    )} if pair_items else {}
    return count_tables(scope, p, effective, uoms, scope_items)
