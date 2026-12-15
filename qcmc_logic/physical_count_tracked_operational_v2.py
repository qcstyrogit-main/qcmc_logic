"""Published tracked balances for existing operational quantity readers.

Only publication-covered items enter this path. Never silently fall back after
a publication, including when flags are disabled. Replay original evidence
and verify the frozen history before accepting subsequent movements.
"""
from collections import defaultdict
from decimal import Decimal
import frappe
from frappe.utils import get_datetime
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON
from qcmc_logic.physical_count_checkpoint_v2 import _hash
from qcmc_logic.physical_count_session_v2 import _table
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_tracked_publication_v2 as pub

def freeze_history(evidence):
    out={}
    times=[]
    for source,idfield,timefield in (("facts","ledger","posting_datetime"),("allocations","name","completed_at"),("transfers","name","transferred_at")):
        rows={}
        for r in evidence[source]:
            if not r[idfield] or r[idfield] in rows or not r[timefield]:
                raise ValueError("Invalid tracked history identity or timestamp")
            rows[r[idfield]]={"sha256":_hash(r),"time":str(get_datetime(r[timefield]))}
            times.append(get_datetime(r[timefield]))
        out[source]=rows
    out["cutoff"]=str(max(times)) if times else None
    out["uom"]=evidence["uom"];out["flags"]=evidence["flags"]
    out["audited_cancelled_allocations"]=sorted(evidence.get("audited_cancelled_allocations",[]))
    if evidence.get("audited_cancelled_transfers"):out["audited_cancelled_transfers"]=sorted(evidence["audited_cancelled_transfers"])
    return out

def verify_history(frozen,current,checkpoint_at=None):
    if frozen["uom"]!=current["uom"] or frozen["flags"]!=current["flags"]:
        raise ValueError("Tracked publication item identity changed")
    if not set(frozen["audited_cancelled_allocations"]).issubset(current["audited_cancelled_allocations"]):
        raise ValueError("Tracked cancellation evidence disappeared")
    if not set(frozen.get("audited_cancelled_transfers",[])).issubset(current.get("audited_cancelled_transfers",[])):
        raise ValueError("Tracked cancelled transfer evidence disappeared")
    cutoff=max((get_datetime(v) for v in (frozen["cutoff"],checkpoint_at) if v),default=None)
    additions=0
    for source in ("facts","allocations","transfers"):
        old,new=frozen[source],current[source]
        if any(new.get(k)!=v for k,v in old.items()):
            raise ValueError("Published tracked movement history changed")
        for k in set(new)-set(old):
            if cutoff and get_datetime(new[k]["time"])<=cutoff:
                raise ValueError("Backdated or ambiguous post-publication movement")
            additions+=1
    return additions

def covered(warehouse,item=None):
    if not pub.schema_ready():return []
    # Lock warehouse before publication rows; same order as closing and replay.
    registry._lock_warehouse(warehouse)
    sql="select name,item from "+_table(pub.PUBLICATION)+" where warehouse=%s"
    args=[warehouse]
    if item is not None:sql+=" and item=%s";args.append(item)
    rows=frappe.db.sql(sql+" order by name limit 1001 for update",args,as_dict=True)
    if len(rows)>1000:raise ValueError("Tracked operational publication limit exceeded")
    return rows

def generation_chain(item,warehouse):
    publications=covered(warehouse,item)
    if not publications:return []
    records={}
    for row in publications:
        p,sha=pub._load(pub.PUBLICATION,row.name)
        if (p["item"],p["warehouse"])!=(item,warehouse):raise ValueError("Tracked publication scope mismatch")
        restoration,rsha=(pub._load(pub.RESTORATION,row.name) if pub.checked_exists(pub.RESTORATION,row.name) else (None,None))
        if p.get("persistent"):
            from qcmc_logic.physical_count_tracked_persistent_v2 import assert_released
            from qcmc_logic.physical_count_tracked_journal_v2 import _row
            assert_released(_row(p["session_id"],warehouse),p,sha)
        if restoration:
            if restoration["publication_sha256"]!=sha or restoration["restored"]!=p["before"]:
                raise ValueError("Tracked generation restoration mismatch")
        else:pub.validate_publication(p)
        records[row.name]=(p,sha,restoration,rsha)
    roots=[key for key,(p,*_) in records.items() if not p.get("predecessor")]
    if len(roots)!=1:raise ValueError("Tracked publication chain root mismatch")
    children={}
    for key,(p,*_) in records.items():
        link=p.get("predecessor")
        if not link:continue
        parent=link["session_id"]
        if parent not in records or parent in children:raise ValueError("Tracked publication chain missing or forked")
        old,sha,r,rsha=records[parent]
        if not p.get("persistent") or not old.get("persistent") or link!={"session_id":parent,"publication_sha256":sha,"restoration_sha256":rsha}:
            raise ValueError("Tracked publication predecessor checksum mismatch")
        history=old["before_history"] if r else old["after_history"]
        cutoff=r["checkpoint_at"] if r else old["checkpoint_at"]
        verify_history(history,p["before_history"],cutoff)
        if get_datetime(p["checkpoint_at"])<=get_datetime(cutoff):raise ValueError("Tracked publication generation timing mismatch")
        children[parent]=key
    chain=[];key=roots[0]
    while key:
        if key in chain:raise ValueError("Tracked publication chain cycle")
        chain.append(key);key=children.get(key)
    if len(chain)!=len(records):raise ValueError("Disconnected tracked publication chain")
    return [records[k] for k in chain]

def predecessor(item,warehouse):
    chain=generation_chain(item,warehouse)
    if not chain:return None
    p,sha,r,rsha=chain[-1]
    if not p.get("persistent"):raise ValueError("Only persistent tracked publications may be superseded")
    read(item,warehouse)
    return {"session_id":p["session_id"],"publication_sha256":sha,"restoration_sha256":rsha}

def read(item,warehouse):
    chain=generation_chain(item,warehouse)
    if not chain:return None
    p,sha,restoration,rsha=chain[-1]
    restored=restoration is not None
    if restored:
        excluded=pub.excluded_allocations(item,warehouse)
        if p.get("kind") not in ("shortage","redistribution","mixed") and p["footprint"]["allocation_row"] not in excluded:
            raise ValueError("Tracked restoration not verified")
        restoration,_=pub._load(pub.RESTORATION,p["session_id"])
        expected=p["before"];history=p["before_history"];cutoff=restoration["checkpoint_at"]
    else:
        pub.validate_publication(p)
        expected=p["after"];history=p["after_history"];cutoff=p["checkpoint_at"]
    from qcmc_logic.physical_count_tracked_location_v2 import inspect
    state=inspect(item,warehouse,include_evidence=True)
    current=freeze_history(state.pop("movement_evidence"))
    additions=verify_history(history,current,cutoff)
    def balances(rows):return {(r["batch"],r["serial"],r["location"]):quantity(r["quantity"]) for r in rows}
    if not additions and (balances(state["identity_balances"])!=balances(expected["identity_balances"]) or quantity(state["warehouse_qty"])!=quantity(expected["warehouse_qty"])):
        raise ValueError("Tracked publication checkpoint mismatch")
    return {**state,"stock_uom":current["uom"],"batch_required":current["flags"]["batch_required"],
        "serial_required":current["flags"]["serial_required"],"publication":sha,
        "publication_state":"Restored" if restored else "Published","subsequent_evidence_rows":additions,"generation":len(chain)}

def locations(state,batch=None,serial=None):
    if batch and not state["batch_required"] or serial and not state["serial_required"]:
        raise ValueError("Tracked balance filter does not match item tracking")
    result=defaultdict(Decimal)
    for r in state["identity_balances"]:
        if batch and r["batch"]!=batch or serial and r["serial"]!=serial:continue
        result[r["location"]]+=quantity(r["quantity"])
    return dict(result)

def all_states(warehouse):
    return {item:read(item,warehouse) for item in sorted({r.item for r in covered(warehouse)})}

def overlay_capacity(warehouse,legacy):
    states=all_states(warehouse)
    if not states:return legacy
    result={k:v for k,v in legacy.items() if k[0] not in states}
    for item,state in states.items():
        result.update({(item,l,state["stock_uom"]):float(q) for l,q in locations(state).items() if q>EPSILON})
    return result

def overlay_report(warehouse,legacy):
    states=all_states(warehouse)
    if not states:return legacy
    result=[r for r in legacy if r.item_code not in states]
    for item,state in states.items():
        name=frappe.db.get_value("Item",item,"item_name") or item
        result.extend(frappe._dict(item_code=item,item_name=name,stock_uom=state["stock_uom"],warehouse=warehouse,location=l,quantity=float(q))
            for l,q in locations(state).items() if q>EPSILON)
    return sorted(result,key=lambda r:(r.item_name or r.item_code,r.item_code,r.location))
