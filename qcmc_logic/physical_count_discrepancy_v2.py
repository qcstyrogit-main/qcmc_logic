"""Read-only proposal for correcting pre-existing location attribution.

This is NOT a physical count adjustment. It requires explicit evidence for
each changed book location and leaves the warehouse ledger unchanged. Never
use an invented balancing entry or publish the proposal as physical stock.
"""
from decimal import Decimal
from qcmc_logic.inventory_balance_v2 import quantity, integrity, EPSILON


def requirements(warehouse_qty, locations):
    state=integrity(warehouse_qty,locations)
    return {"warehouse_qty":state["warehouse_qty"],
            "signed_location_qty":state["signed_location_qty"],
            "required_location_net_change":state["warehouse_qty"]-state["signed_location_qty"],
            "negative_locations":state["negative_locations"],
            "overallocated_qty":state["overallocated_qty"],
            "unallocated_qty":state["unallocated_qty"],
            "balanced":state["balanced"],"posting_authorized":False}


def propose(warehouse_qty, locations, changes):
    """Exact quantities and evidence references supplied by an investigator.

    The caller must verify references and role/warehouse permissions before
    any future approval. Proposed corrections do not become ledger movements.
    """
    book=quantity(warehouse_qty)
    original={loc:quantity(qty) for loc,qty in locations.items()}
    if book<0:
        raise ValueError("Negative warehouse ledger requires separate investigation")
    if not isinstance(changes,list) or not changes:
        raise ValueError("Explicit evidence-backed corrections required")
    final=dict(original)
    records=[]
    seen=set()
    for row in changes:
        if not isinstance(row,dict):
            raise ValueError("Invalid correction")
        loc=row.get("location")
        if not isinstance(loc,str) or not loc.strip() or loc in seen:
            raise ValueError("Unique location required")
        seen.add(loc)
        reason=row.get("reason")
        reference=row.get("evidence_reference")
        if any(not isinstance(v,str) or not v.strip() for v in (reason,reference)):
            raise ValueError("Reason and evidence reference required")
        before=original.get(loc,Decimal(0))
        if quantity(row.get("expected_previous"))!=before:
            raise ValueError("Location evidence changed; refresh proposal")
        after=quantity(row.get("proposed_quantity"))
        if after<0 or after==before:
            raise ValueError("Explicit nonnegative changed quantity required")
        final[loc]=after
        records.append({"location":loc,"before":before,"after":after,"delta":after-before,
                        "reason":reason.strip(),"evidence_reference":reference.strip()})
    state=integrity(book,final)
    return {"original_integrity":requirements(book,original),
            "proposed_integrity":requirements(book,final),
            "proposed_locations":final,"changes":records,"warehouse_delta":Decimal(0),
            "mathematically_balanced":state["balanced"],
            "evidence_verified":False,"resolution_authorized":False,"posting_authorized":False}
