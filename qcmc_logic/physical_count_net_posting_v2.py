"""Pure net warehouse adjustment planner, not a live posting authorization.

A cutoff is diagnostic until historical movement attribution, complete scope
enumeration and lifecycle guards are available. The caller supplies current
readings separately so unrelated movement is preserved and stale counted
locations block planning. This version supports untracked items only.
"""
from decimal import Decimal

from qcmc_logic.inventory_balance_v2 import EPSILON, integrity, quantity
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode


def plan_item(scope, item, cutoff, current, counts, *, override_rate=None, override_reason=None):
    old = {loc: quantity(q) for loc, q in cutoff["locations"].items()}
    live = {loc: quantity(q) for loc, q in current["locations"].items()}
    book = quantity(current["warehouse_qty"])
    initial_book = quantity(cutoff["warehouse_qty"])
    approved = {loc: quantity(q) for loc, q in counts.items()}
    if not approved or any(not loc or q < 0 for loc, q in approved.items()):
        raise ValueError("Explicit nonnegative counts required")
    if not integrity(initial_book, old)["balanced"] or not integrity(book, live)["balanced"]:
        raise ValueError("Existing inventory discrepancy must be resolved")
    if any(not scope.covers(scope.warehouse, item, loc) for loc in approved):
        raise ValueError("Count outside approved scope")
    relevant = {loc for loc in old.keys() | live.keys() | approved.keys()
                if scope.covers(scope.warehouse, item, loc)}
    for loc in relevant:
        if abs(old.get(loc, Decimal(0)) - live.get(loc, Decimal(0))) > EPSILON:
            raise ValueError("Counted scope changed since cutoff: " + loc)
        if (scope.mode is Mode.FULL or old.get(loc, Decimal(0)) != 0 or live.get(loc, Decimal(0)) != 0) and loc not in approved:
            raise ValueError("Missing explicit count: " + loc)
    if scope.mode is Mode.FULL and abs(book-initial_book) > EPSILON:
        raise ValueError("Full warehouse balance changed since cutoff")
    final = {**live, **approved}
    delta = sum((approved[loc] - live.get(loc, Decimal(0)) for loc in approved), Decimal(0))
    target = book + delta
    if target < 0 or abs(target-sum(final.values(), Decimal(0))) > EPSILON:
        raise ValueError("Invalid consolidated warehouse target")
    rate = quantity(current["valuation_rate"])
    if override_rate is not None:
        if delta <= EPSILON:
            raise ValueError("Valuation override is only for a positive warehouse adjustment")
        if not isinstance(override_reason, str) or not override_reason.strip():
            raise ValueError("Valuation override requires documented reason")
        if quantity(override_rate) <= 0:
            raise ValueError("Override valuation must be positive")
        rate = quantity(override_rate)
    if abs(delta) > EPSILON and rate <= 0:
        raise ValueError("Nonzero adjustment requires valid valuation")
    return {
        "item_code": item, "warehouse": scope.warehouse,
        "current_qty": book, "target_qty": target, "warehouse_delta": delta,
        "previous_location_quantities": live,
        "location_quantities": final,
        "location_deltas": {loc: approved[loc]-live.get(loc, Decimal(0)) for loc in approved},
        "valuation_rate": rate,
        "estimated_value_delta": delta*rate,
        "posting_action": "Material Receipt" if delta > EPSILON else "Material Issue" if delta < -EPSILON else None,
        "valuation_override_reason": override_reason if override_rate is not None else None,
        "posting_authorized": False,
    }


def batch_plan(scope, cutoffs, currents, counts, overrides=None):
    """Consolidate one row per item; never offset different SKUs against each other."""
    if not isinstance(scope, CountScope):
        raise ValueError("CountScope required")
    if set(cutoffs) != set(currents) or set(counts) != set(cutoffs) or not cutoffs:
        raise ValueError("Complete matching item inputs required")
    overrides = overrides or {}
    if set(overrides) - set(cutoffs):
        raise ValueError("Valuation override outside plan")
    rows = []
    for item in sorted(cutoffs):
        options = overrides.get(item, {})
        rows.append(plan_item(scope,item,cutoffs[item],currents[item],counts[item],**options))
    return {
        "main_items": rows,
        "receipts": [row for row in rows if row["posting_action"] == "Material Receipt"],
        "issues": [row for row in rows if row["posting_action"] == "Material Issue"],
        "location_only": [row for row in rows if row["posting_action"] is None],
        "posting_authorized": False,
    }
