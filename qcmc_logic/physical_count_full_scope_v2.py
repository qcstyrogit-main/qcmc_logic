"""Bounded full-warehouse discovery using historical sources, never Bin.

Every candidate is retained, including historical zero-only, negative and
unallocated stock. Fail closed rather than silently truncate or skip a SKU.
Empty warehouses and location-only partial selectors remain unsupported.
"""
import frappe
from qcmc_logic.physical_count_scope_v2 import Mode
from qcmc_logic.inventory_balance_v2 import MAX_SCOPE_ITEMS,MAX_SCOPE_PAIRS
MAX_ITEMS=MAX_SCOPE_ITEMS

def discover(warehouse):
    rows=frappe.db.sql("""
        select item_code from (
            select item_code from `tabStock Ledger Entry`
              where warehouse=%s and is_cancelled=0
            union
            select c.item_code from `tabQCMC Physical Count Result` c
              join `tabStock Reconciliation` s on s.name=c.parent
              where c.warehouse=%s and s.docstatus=1 and s.custom_physical_count=1
            union
            select l.item_code from `tabWarehouse Allocation Location` l
              join `tabStorage Allocation` a on a.name=l.parent
              where a.warehouse=%s and a.docstatus=1 and a.status='Completed' and l.status='VERIFIED'
            union
            select item_code from `tabLocation Transfer`
              where warehouse=%s and docstatus=1
        ) candidates order by item_code limit %s
        """,(warehouse,)*4+(MAX_ITEMS+1,))
    codes={r[0] for r in rows}
    if len(codes)>MAX_ITEMS:
        raise ValueError("Full Warehouse exceeds pilot limit of %s historical item candidates; no partial capture"%MAX_ITEMS)
    # Outbound readers can resolve a source warehouse through a linked
    # voucher, not necessarily its SLE warehouse. Include those SKUs too.
    from qcmc_logic.warehouse_transfer_out_balance import get_out_movements as wt
    from qcmc_logic.stock_entry_out_balance import get_out_movements as se
    from qcmc_logic.delivery_note_pick_list import get_delivery_note_out_movements as dn
    for reader in (wt,se,dn):
        codes.update(r["item_code"] for r in reader(warehouse))
        if len(codes)>MAX_ITEMS:
            raise ValueError("Full Warehouse exceeds pilot limit of %s historical item candidates; no partial capture"%MAX_ITEMS)
    if not codes or any(not isinstance(code,str) or not code for code in codes):
        raise ValueError("Full Warehouse requires identifiable historical item candidates")
    return sorted(codes)

def leaf_locations(warehouse):
    return sorted(frappe.get_all("Storage Location",
        filters={"custom_warehouse":warehouse,"disabled":0,"is_group":0},pluck="name"))

def manifest(warehouse,projections,leaves):
    """Require every captured pair; do not infer an empty rack from absence."""
    leaves=set(leaves)
    if not leaves:
        raise ValueError("Full Warehouse requires active leaf Storage Locations")
    pairs=[]; no_locations=[]
    for item,state in sorted(projections.items()):
        if not state["locations"]:
            no_locations.append(item)
        for loc,q in sorted(state["locations"].items()):
            if loc not in leaves:
                raise ValueError("Historical location is not an active warehouse leaf: "+loc)
            pairs.append({"item":item,"location":loc})
    if len(pairs)>MAX_SCOPE_PAIRS:
        raise ValueError("Full Warehouse exceeds pilot limit of %s location pairs"%MAX_SCOPE_PAIRS)
    used={row["location"] for row in pairs}
    return {"version":1,"warehouse":warehouse,"items":sorted(projections),
            "active_leaf_locations":sorted(leaves),"required_pairs":pairs,
            "items_without_location_history":no_locations,
            "locations_without_item_history":sorted(leaves-used),
            "empty_location_attestation_supported":True}

def coverage(captured,effective,current_items,current_leaves,inspections=None):
    pairs={(r["item"],r["location"]) for r in captured["required_pairs"]}
    counted=set(effective)
    missing=sorted(pairs-counted)
    blockers=[]
    if set(captured["items"])!=set(current_items):
        blockers.append({"code":"FULL_WAREHOUSE_ITEM_UNIVERSE_CHANGED"})
    if set(captured["active_leaf_locations"])!=set(current_leaves):
        blockers.append({"code":"FULL_WAREHOUSE_LOCATION_UNIVERSE_CHANGED"})
    if missing:
        blockers.append({"code":"FULL_WAREHOUSE_EXPLICIT_COUNTS_MISSING","count":len(missing)})
    if captured["items_without_location_history"]:
        blockers.append({"code":"FULL_WAREHOUSE_UNATTRIBUTED_ITEMS_REQUIRE_REVIEW",
                         "items":captured["items_without_location_history"]})
    inspected=inspections or {"confirmed":[],"missing":captured["locations_without_item_history"],"stale":[]}
    if inspected["missing"]:
        blockers.append({"code":"FULL_WAREHOUSE_EMPTY_LOCATION_ATTESTATION_REQUIRED",
                         "locations":inspected["missing"]})
    if inspected["stale"]:
        blockers.append({"code":"FULL_WAREHOUSE_LOCATION_INSPECTION_STALE","locations":inspected["stale"]})
    return {"expected_pairs":len(pairs),"counted_pairs":len(pairs&counted),
            "missing_pairs":[{"item":i,"location":l} for i,l in missing],
            "location_inspections":inspected,"blockers":blockers,"posting_authorized":False}
