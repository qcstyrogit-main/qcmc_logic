"""Conservative, read-only location checkpoint replay.

A baseline is a checkpoint of the legacy projection, not proof of physical
stock. Version 2 replays strictly matched append-only receipts, issues and
Location Transfers; historical edits and ambiguous evidence require review. Do not
publish these quantities into legacy readers or authorize posting.
"""
from decimal import Decimal
import hashlib
import json

import frappe
from frappe.utils import get_datetime
from qcmc_logic.inventory_balance_v2 import quantity, integrity, EPSILON


def _hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,default=str,separators=(",",":")).encode()).hexdigest()


def _table(name):
    return chr(96)+"tab"+name+chr(96)


def _read(query, params):
    rows=frappe.db.sql(query+" limit 20001",params,as_dict=True)
    if len(rows)>20000:
        raise ValueError("Checkpoint evidence limit exceeded")
    return rows


def evidence(item,warehouse):
    """Capture source facts, not just net quantity (which can conceal changes)."""
    p={"item":item,"warehouse":warehouse}
    sle=_read("select name, is_cancelled, posting_datetime, actual_qty, qty_after_transaction,"
        " valuation_rate, location, voucher_type, voucher_no, voucher_detail_no, stock_value_difference, stock_uom, creation"
        " from "+_table("Stock Ledger Entry")+" where item_code=%(item)s and warehouse=%(warehouse)s order by name",p)
    counts=_read("select c.name,c.parent,c.location,c.inventory_location,c.physical_count,c.cost_acct_cnt,"
        " c.inventory_tag,c.batch_no,c.serial_no,c.uom,c.submitted_at,c.idx,s.docstatus,s.modified"
        " from "+_table("QCMC Physical Count Result")+" c join "+_table("Stock Reconciliation")+" s on s.name=c.parent"
        " where s.docstatus in (1,2) and s.custom_physical_count=1 and c.item_code=%(item)s and c.warehouse=%(warehouse)s order by c.name",p)
    alloc=_read("select l.name,l.parent,l.actual_location,l.actual_qty,l.status,a.docstatus,a.status as parent_status,"
        " a.completed_at,a.modified,l.source_doctype,l.source_document,l.source_row,l.stock_uom from "+_table("Warehouse Allocation Location")+" l join "+_table("Storage Allocation")+" a on a.name=l.parent"
        " where a.docstatus in (1,2) and l.item_code=%(item)s and a.warehouse=%(warehouse)s order by l.name",p)
    transfers=_read("select name,docstatus,source_location,target_location,quantity,uom,transferred_at,creation"
        " from "+_table("Location Transfer")+" where docstatus in (1,2) and item_code=%(item)s and warehouse=%(warehouse)s order by name",p)
    from qcmc_logic.warehouse_transfer_out_balance import get_out_movements as wt
    from qcmc_logic.stock_entry_out_balance import get_out_movements as se
    from qcmc_logic.delivery_note_pick_list import get_delivery_note_out_movements as dn
    outbound={}; outbound_rows=[]
    for label,reader in (("WT",wt),("SE",se),("DN",dn)):
        rows=reader(warehouse,item_code=item)
        if len(rows)>20000:
            raise ValueError("Checkpoint outbound evidence limit exceeded")
        outbound[label]=sorted(_hash(row) for row in rows)
        outbound_rows.extend(dict(row, voucher_type={"WT":"Warehouse Transfer","SE":"Stock Entry","DN":"Delivery Note"}[label]) for row in rows)
    return {"version":2,"item":item,"warehouse":warehouse,
            "ledger_rows":[dict(row) for row in sle],"ledger_ids":{row.name:_hash(row) for row in sle},
            "allocation_rows":[dict(row) for row in alloc],"allocation_ids":{row.name:_hash(row) for row in alloc},
            "outbound_rows":outbound_rows,"outbound_ids":sorted(_hash(row) for row in outbound_rows),
            "ledger":_hash(sle),"counts":_hash(counts),"allocations":_hash(alloc),
            "outbound":_hash(outbound),
            "transfers":{row.name:_hash(row) for row in transfers},
            "transfer_rows":[dict(row) for row in transfers]}


def freeze(item,warehouse):
    facts=evidence(item,warehouse)
    for key in ("transfer_rows","ledger_rows","allocation_rows","outbound_rows"):
        facts.pop(key)
    return facts


def replay(checkpoint, current, locations, cutoff, stock_uom, *, allow_pending_receipts=False):
    """Pure replay of new verified internal transfers; reject history edits."""
    if any(checkpoint.get(k)!=current.get(k) for k in ("version","item","warehouse")):
        raise ValueError("Checkpoint identity mismatch")
    if checkpoint["version"]==2:
        from qcmc_logic.physical_count_movement_replay_v2 import replay_movements
        return replay_movements(checkpoint,current,locations,cutoff,stock_uom,allow_pending_receipts=allow_pending_receipts)
    for key in ("ledger","counts","allocations","outbound"):
        if checkpoint[key]!=current[key]:
            raise ValueError("Changed "+key+" evidence requires review")
    before=checkpoint["transfers"]
    after=current["transfers"]
    if any(after.get(name)!=digest for name,digest in before.items()):
        raise ValueError("Historical location transfer changed or cancelled")
    fresh=[row for row in current["transfer_rows"] if row["name"] not in before]
    if {row["name"] for row in fresh}!=set(after)-set(before):
        raise ValueError("Transfer evidence incomplete")
    balances={loc:quantity(q) for loc,q in locations.items()}
    initial=sum(balances.values(),Decimal(0))
    for row in sorted(fresh,key=lambda r:(str(r["transferred_at"]),str(r["creation"]),r["name"])):
        source,target=row["source_location"],row["target_location"]
        qty=quantity(row["quantity"])
        if (row["docstatus"]!=1 or not source or not target or source==target
            or qty<=0 or row["uom"]!=stock_uom or
            get_datetime(row["transferred_at"])<=get_datetime(cutoff)):
            raise ValueError("Unsupported or backdated location transfer: "+row["name"])
        if balances.get(source,Decimal(0))<qty:
            raise ValueError("Transfer exceeds checkpoint source balance: "+row["name"])
        balances[source]-=qty
        balances[target]=balances.get(target,Decimal(0))+qty
    if abs(sum(balances.values(),Decimal(0))-initial)>EPSILON:
        raise ValueError("Internal transfer conservation failed")
    return {"locations":balances,"replayed_transfers":[r["name"] for r in fresh],
            "diagnostic_only":True,"posting_authorized":False}


def inspect_checkpoint(snapshot,item):
    """Compare replay against today's legacy projection and warehouse ledger."""
    from qcmc_logic.inventory_balance_v2 import inspect_item
    data=snapshot["items"][item]
    if "movement_checkpoint" not in data:
        raise ValueError("Snapshot predates movement checkpoints")
    wh=snapshot["warehouse"]
    uom=frappe.db.get_value("Item",item,"stock_uom")
    result=replay(data["movement_checkpoint"],evidence(item,wh),data["locations"],snapshot["captured_at"],uom)
    current=inspect_item(item,wh)
    if abs(quantity(data["ledger"]["quantity"])+result.get("warehouse_delta",Decimal(0))-current["warehouse_qty"])>EPSILON:
        raise ValueError("Checkpoint and current warehouse ledger disagree")
    for loc in set(result["locations"])|set(current["locations"]):
        if abs(result["locations"].get(loc,Decimal(0))-current["locations"].get(loc,Decimal(0)))>EPSILON:
            raise ValueError("Checkpoint and current location projection disagree: "+loc)
    result["integrity"]=integrity(current["warehouse_qty"],result["locations"])
    return result
