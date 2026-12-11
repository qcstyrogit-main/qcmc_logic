"""Append-only movement replay. Conservative diagnostic, never a stock writer.

Only fresh fully attributed SLEs are replayed; existing rows must be unchanged.
An allocation must match a fresh nondimensional incoming voucher detail exactly.
Outbound attribution must match the actual issued voucher and posting time.
"""
from collections import Counter, defaultdict
from decimal import Decimal

from frappe.utils import get_datetime
from qcmc_logic.inventory_balance_v2 import quantity, EPSILON
from qcmc_logic.physical_count_checkpoint_v2 import _hash


def _new(before,after,rows,label):
    if any(after.get(k)!=v for k,v in before.items()):
        raise ValueError("Historical "+label+" changed or cancelled")
    fresh=[r for r in rows if r["name"] not in before]
    if len(fresh)!=len(set(after)-set(before)) or {r["name"] for r in fresh}!=set(after)-set(before):
        raise ValueError("Incomplete "+label+" evidence")
    if any(_hash(r)!=after[r["name"]] for r in fresh):
        raise ValueError("Invalid "+label+" digest")
    return fresh


def replay_movements(checkpoint,current,locations,cutoff,stock_uom,*,allow_pending_receipts=False):
    if checkpoint["counts"]!=current["counts"]:
        raise ValueError("Changed counts evidence requires review")
    ledger=_new(checkpoint["ledger_ids"],current["ledger_ids"],current["ledger_rows"],"ledger")
    alloc=_new(checkpoint["allocation_ids"],current["allocation_ids"],current["allocation_rows"],"allocation")
    transfers=_new(checkpoint["transfers"],current["transfers"],current["transfer_rows"],"location transfer")
    old=Counter(checkpoint["outbound_ids"])
    new=Counter(current["outbound_ids"])
    if old-new:
        raise ValueError("Historical outbound attribution changed")
    remaining=old.copy()
    outgoing=[]
    for row in current["outbound_rows"]:
        digest=_hash(row)
        if remaining[digest]:
            remaining[digest]-=1
        else:
            outgoing.append(row)
    if Counter(_hash(r) for r in outgoing)!=new-old:
        raise ValueError("Incomplete outbound attribution evidence")
    cutoff=get_datetime(cutoff)
    def later(value):
        return value and get_datetime(value)>cutoff
    # Each positive receipt row is separately matched by immutable detail ID.
    incoming={}
    issued=defaultdict(list)
    events=[]
    ledger_delta=Decimal(0)
    pending_receipts=[]
    for row in ledger:
        q=quantity(row["actual_qty"])
        if row["is_cancelled"] or not later(row["posting_datetime"]) or row["stock_uom"]!=stock_uom or not q:
            raise ValueError("Unsupported or backdated ledger movement: "+row["name"])
        kind=row["voucher_type"]
        if kind not in ("Purchase Receipt","Stock Entry","Warehouse Transfer","Delivery Note","Sales Invoice"):
            raise ValueError("Unsupported ledger voucher: "+kind)
        ledger_delta+=q
        key=(kind,row["voucher_no"],row["voucher_detail_no"])
        if q>0:
            if key in incoming or not key[2]:
                raise ValueError("Ambiguous incoming source row")
            incoming[key]=row
        else:
            issued[(kind,row["voucher_no"],str(row["posting_datetime"]))].append(row)
    linked=defaultdict(list)
    for row in alloc:
        if row["docstatus"]!=1 or row["parent_status"]!="Completed" or row["status"]!="VERIFIED" or not row["actual_location"] or row["stock_uom"]!=stock_uom or not later(row["completed_at"]):
            raise ValueError("Unsupported or backdated allocation: "+row["name"])
        key=(row["source_doctype"],row["source_document"],row["source_row"])
        if key not in incoming:
            raise ValueError("Allocation has no exact fresh incoming ledger source")
        linked[key].append(row)
    for key,row in incoming.items():
        q=quantity(row["actual_qty"])
        location=row.get("location")
        if location:
            # Legacy direct WRR receipt is the only independently validated
            # dimensional incoming path; never also credit an allocation.
            if key[0]!="Purchase Receipt" or linked[key]:
                raise ValueError("Ambiguous dimensional receipt or duplicate allocation")
            events.append((get_datetime(row["posting_datetime"]),location,q,row["name"]))
        else:
            matches=linked[key]
            if any(quantity(a["actual_qty"])<=0 or get_datetime(a["completed_at"])<get_datetime(row["posting_datetime"]) for a in matches):
                raise ValueError("Incoming ledger requires completed allocation")
            allocated=sum((quantity(a["actual_qty"]) for a in matches),Decimal(0))
            gap=q-allocated
            if gap>EPSILON and not matches and allow_pending_receipts:
                pending_receipts.append({"voucher_type":key[0],"voucher":key[1],"source_row":key[2],"quantity":gap})
            elif not matches:
                raise ValueError("Incoming ledger requires completed allocation")
            elif abs(gap)>EPSILON:
                raise ValueError("Allocation quantity does not match receipt")
            for a in matches:
                events.append((get_datetime(a["completed_at"]),a["actual_location"],quantity(a["actual_qty"]),a["name"]))
    out=defaultdict(list)
    for row in outgoing:
        key=(row["voucher_type"],row["reference_name"],str(row["movement_time"]))
        if key not in issued or not row.get("location") or row["uom"]!=stock_uom or quantity(row["quantity"])>=0 or not later(row["movement_time"]):
            raise ValueError("Outbound attribution has no exact fresh issue")
        out[key].append(row)
    for key,rows in issued.items():
        matched=out[key]
        if key[0] not in ("Warehouse Transfer","Stock Entry","Delivery Note") or not matched:
            raise ValueError("Unsupported or unattributed outbound issue")
        total=sum((quantity(r["actual_qty"]) for r in rows),Decimal(0))
        if abs(total-sum((quantity(r["quantity"]) for r in matched),Decimal(0)))>EPSILON:
            raise ValueError("Outbound attribution quantity does not match ledger")
        # For dimensional ledger rows require exact agreement per location.
        if any(r.get("location") for r in rows):
            if any(not r.get("location") for r in rows):
                raise ValueError("Mixed dimensional outbound evidence")
            dim=defaultdict(Decimal); picks=defaultdict(Decimal)
            for r in rows: dim[r["location"]]+=quantity(r["actual_qty"])
            for r in matched: picks[r["location"]]+=quantity(r["quantity"])
            if dict(dim)!=dict(picks):
                raise ValueError("Dimensional issue disagrees with picks")
        for r in matched:
            events.append((get_datetime(r["movement_time"]),r["location"],quantity(r["quantity"]),r["reference_name"]))
    for r in transfers:
        source,target=r["source_location"],r["target_location"]
        q=quantity(r["quantity"])
        if r["docstatus"]!=1 or not source or not target or source==target or q<=0 or r["uom"]!=stock_uom or not later(r["transferred_at"]):
            raise ValueError("Unsupported or backdated location transfer: "+r["name"])
        when=get_datetime(r["transferred_at"])
        events.extend([(when,source,-q,r["name"]),(when,target,q,r["name"])])
    balances={loc:quantity(q) for loc,q in locations.items()}
    initial=sum(balances.values(),Decimal(0))
    # At each timestamp disallow ambiguous debit funded by same-time credits.
    by_time=defaultdict(list)
    for event in events: by_time[event[0]].append(event)
    for when,group in sorted(by_time.items()):
        debits=defaultdict(Decimal)
        for _,loc,q,_ in group:
            if q<0: debits[loc]-=q
        if any(balances.get(loc,Decimal(0))<q for loc,q in debits.items()):
            raise ValueError("Movement exceeds checkpoint source balance or has ambiguous ordering")
        for _,loc,q,_ in group:
            balances[loc]=balances.get(loc,Decimal(0))+q
    pending_qty=sum((r["quantity"] for r in pending_receipts),Decimal(0))
    if abs(sum(balances.values(),Decimal(0))+pending_qty-initial-ledger_delta)>EPSILON:
        raise ValueError("Warehouse movement conservation failed")
    return {"locations":balances,"warehouse_delta":ledger_delta,
            "pending_receipts":pending_receipts,"pending_receipt_qty":pending_qty,
            "replayed_transfers":[r["name"] for r in transfers],
            "replayed_ledger_entries":[r["name"] for r in ledger],
            "replayed_allocations":[r["name"] for r in alloc],
            "diagnostic_only":True,"posting_authorized":False}
