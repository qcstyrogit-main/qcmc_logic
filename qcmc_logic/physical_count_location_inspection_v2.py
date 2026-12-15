"""Append-only physical inspection for locations with no captured item history.

No inferred emptiness. Confirmations bind the exact effective count map and
baseline digest. Any later changed count invalidates the confirmation.
No inventory posting or publication.
"""
import json
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.patches.add_physical_count_v2_location_inspection import DOCTYPE
from qcmc_logic.utils import check_warehouse_access

def count_map(effective,location):
    return {item:format(quantity(q).normalize(),"f")
            for (item,loc),q in sorted(effective.items()) if loc==location}

def _valid_state(state,counts):
    if state not in ("Empty","Counted"):
        raise ValueError("Inspection must confirm Empty or Counted")
    if any(quantity(q)<0 for q in counts.values()):
        raise ValueError("Negative physical count cannot be confirmed")
    positive=any(quantity(q)>0 for q in counts.values())
    if (state=="Counted")!=positive:
        raise ValueError("Inspection state conflicts with recorded physical counts")

def _rows(reconciliation):
    # Locking reads share the warehouse mutex used by count writers.
    rows=frappe.db.sql("select name,warehouse,location,sequence_no,payload_json,payload_sha256,actor,recorded_at from "
        +sessions._table(DOCTYPE)+" where reconciliation=%s order by sequence_no for update",(reconciliation,),as_dict=True)
    latest={}; ids={}
    for seq,row in enumerate(rows,1):
        if row.sequence_no!=seq or baseline._digest(row.payload_json)!=row.payload_sha256:
            raise ValueError("Location inspection audit checksum or sequence mismatch")
        p=json.loads(row.payload_json)
        if any(p.get(k)!=v for k,v in {"inspection_id":row.name,"reconciliation":reconciliation,
                "warehouse":row.warehouse,"location":row.location,"actor":row.actor}.items()):
            raise ValueError("Location inspection audit identity mismatch")
        _valid_state(p["state"],p["counts"])
        latest[row.location]=p
        ids[row.name]=p
    return latest,ids

def participants(reconciliation):
    # Every original inspection actor remains a counting participant.
    return {r[0] for r in frappe.db.sql("select distinct actor from "+sessions._table(DOCTYPE)
        +" where reconciliation=%s for update",(reconciliation,))}

def record(reconciliation,location,inspection_id,state,reason):
    if frappe.local.site!="erp.qcstyro.local":
        raise frappe.PermissionError("Location inspection pilot is local only")
    actor=sessions._actor("Stock User")
    registry._require_enabled()
    wh=frappe.db.get_value("Stock Reconciliation",reconciliation,"set_warehouse")
    if not wh or not check_warehouse_access(actor,wh,require_transact=True):
        raise frappe.PermissionError("Warehouse transaction access denied")
    doc=sessions._context(reconciliation,wh)
    active=[r for r in registry._active_rows(wh) if r.reconciliation==doc.name]
    scope=registry._read_scope(active[0])
    base=frappe.db.get_value(baseline.DOCTYPE,{"reservation":active[0].name},
        ["reservation","warehouse","captured_at","snapshot_json","snapshot_sha256"],as_dict=True)
    if not base:
        raise ValueError("Full Warehouse baseline required")
    snapshot=baseline._verify(base)
    manifest=snapshot.get("full_warehouse_manifest")
    if scope.mode.value!="Full Warehouse" or not manifest or snapshot["reconciliation"]!=doc.name:
        raise ValueError("Full Warehouse baseline required")
    if location not in manifest["locations_without_item_history"] or not frappe.db.exists("Storage Location",
            {"name":location,"custom_warehouse":wh,"disabled":0,"is_group":0}):
        raise ValueError("Inspection requires a captured undocumented active leaf")
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:
        raise ValueError("Physical inspection evidence and reason required")
    from qcmc_logic.api import physical_count_cost_review_v2 as review
    effective,_=review._original(doc.name,scope)
    counts=count_map(effective,location)
    if set(counts)-set(manifest["items"]):
        raise ValueError("Uncaptured item requires investigation")
    _valid_state(state,counts)
    latest,ids=_rows(doc.name)
    inspection_id=sessions._uuid(inspection_id)
    p={"inspection_id":inspection_id,"reconciliation":doc.name,"warehouse":wh,"location":location,
        "actor":actor,"baseline_sha256":base.snapshot_sha256,"state":state,
        "counts":counts,"reason":reason.strip()}
    if inspection_id in ids:
        if ids[inspection_id]!=p:
            raise ValueError("Inspection ID reused with different content")
        return {"inspection_id":inspection_id,"replayed":True}
    encoded=baseline._serialize(p)
    frappe.get_doc({"doctype":DOCTYPE,"inspection_id":inspection_id,"reconciliation":doc.name,
        "warehouse":wh,"location":location,"sequence_no":len(ids)+1,"payload_json":encoded,
        "payload_sha256":baseline._digest(encoded),"actor":actor,"recorded_at":now_datetime()}).insert(ignore_permissions=True)
    return {"inspection_id":inspection_id,"replayed":False}

def evaluate(manifest,effective,inspections,baseline_sha):
    """Pure coverage test. A later correction cannot inherit a stale confirmation."""
    valid=[]; missing=[]; stale=[]
    for loc in manifest["locations_without_item_history"]:
        row=inspections.get(loc)
        if not row:
            missing.append(loc)
            continue
        counts=count_map(effective,loc)
        if row["baseline_sha256"]!=baseline_sha or row["counts"]!=counts or set(counts)-set(manifest["items"]):
            stale.append(loc)
            continue
        _valid_state(row["state"],counts)
        valid.append(loc)
    return {"confirmed":valid,"missing":missing,"stale":stale}

def inspect(snapshot,effective):
    latest,_=_rows(snapshot["reconciliation"])
    return evaluate(snapshot["full_warehouse_manifest"],effective,latest,
                    baseline._digest(baseline._serialize(snapshot)))
