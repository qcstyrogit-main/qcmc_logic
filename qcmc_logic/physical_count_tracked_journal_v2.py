"""Persistent diagnostic tracked capture; never creates a posting plan.

Single open capture per item/warehouse, serialized under warehouse mutex.
Unlike operational Physical Count, no long-lived stock reservation is taken:
every sync and finalization must prove unchanged native evidence. No commit.
"""
import json
from uuid import uuid4
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic.physical_count_session_v2 import _actor,_uuid,_table,_manifest,_pending
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_tracked_capture_v2 import inspect_baseline,verify_current,verify_baseline,replay
from qcmc_logic.patches.add_physical_count_v2_tracked_journal import SESSION,EVENT
from qcmc_logic.utils import check_warehouse_access

def enabled():
    return frappe.local.site=="erp.qcstyro.local" and registry._enabled() and frappe.conf.get("qcmc_physical_count_v2_tracked_capture") in (True,1)

def _access(warehouse,role="Stock User"):
    if not enabled():raise frappe.PermissionError("Tracked diagnostic capture disabled")
    actor=_actor(role)
    if not check_warehouse_access(actor,warehouse,require_transact=True):
        raise frappe.PermissionError("Warehouse transaction access denied")
    registry._lock_warehouse(warehouse)
    return actor

def _row(session_id,warehouse):
    rows=frappe.db.sql("select * from "+_table(SESSION)+" where name=%s for update",(_uuid(session_id),),as_dict=True)
    if len(rows)!=1 or rows[0].warehouse!=warehouse:
        raise frappe.PermissionError("Matching tracked session required")
    return rows[0]

def _base(s):
    b={"payload":json.loads(s.baseline_json),"sha256":s.baseline_sha256}
    p=verify_baseline(b)
    if p["item"]!=s.item or p["warehouse"]!=s.warehouse or s.name!=s.session_id:
        raise ValueError("Tracked session baseline identity mismatch")
    return b

def _events(s):
    rows=frappe.db.sql("select name,event_id,sequence_no,event_json,event_sha256,actor from "+_table(EVENT)+
        " where capture_session=%s order by sequence_no for update",(s.name,),as_dict=True)
    result=[]
    for seq,r in enumerate(rows,1):
        if r.sequence_no!=seq or r.name!=r.event_id or r.actor!=s.actor or _digest(r.event_json)!=r.event_sha256:
            raise ValueError("Tracked journal sequence or checksum mismatch")
        e=json.loads(r.event_json)
        if _uuid(e["event_id"])!=r.name:raise ValueError("Tracked journal event identity mismatch")
        result.append(e)
    return result

def _locations(warehouse):
    return set(frappe.get_all("Storage Location",filters={"custom_warehouse":warehouse,"disabled":0,"is_group":0},
        pluck="name",limit_page_length=0))

def _own(session_id,warehouse):
    actor=_access(warehouse)
    row=_row(session_id,warehouse)
    if row.actor!=actor:raise frappe.PermissionError("Tracked session belongs to another counter")
    return row

def _reply(s):
    from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
    reservation_state=frappe.db.get_value(reserved.DOCTYPE,s.name,"reservation_state") if reserved.available_schema() else None
    return {"reservation_state":reservation_state,"protocol":"tracked-v2","site":frappe.local.site,"session_id":s.name,"actor":s.actor,
        "item":s.item,"warehouse":s.warehouse,"device_id":s.device_id,"state":s.capture_state,
        "baseline":_base(s),"locations":sorted(_locations(s.warehouse)),"posting_authorized":False}

def open_capture(session_id,item,warehouse,device_id,*,reserve_inventory=False):
    from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
    actor=_access(warehouse)
    if reserve_inventory and not reserved.enabled():
        raise frappe.PermissionError("Operational tracked reservations disabled")
    sid=_uuid(session_id)
    if not isinstance(device_id,str) or not device_id.strip() or len(device_id)>140:raise ValueError("Device identifier required")
    device_id=device_id.strip()
    if frappe.db.exists(SESSION,sid):
        s=_row(sid,warehouse)
        if s.actor!=actor or s.item!=item or s.device_id!=device_id:raise frappe.PermissionError("Tracked session identity mismatch")
        is_reserved=reserved.available_schema() and bool(frappe.db.exists(reserved.DOCTYPE,sid))
        if bool(reserve_inventory)!=is_reserved:
            raise ValueError("Tracked session mode cannot be changed")
        return _reply(s)
    if not frappe.db.exists("Item",{"name":item,"disabled":0,"is_stock_item":1}):raise ValueError("Active tracked stock item required")
    if frappe.db.sql("select name from "+_table(SESSION)+" where warehouse=%s and item=%s and capture_state='Open' for update",(warehouse,item)):
        raise ValueError("Item already has an open diagnostic tracked session")
    if registry.movement_conflicts(warehouse,item):
        raise ValueError("Item is reserved by an operational Physical Count")
    if reserve_inventory:
        from qcmc_logic.physical_count_tracked_operational_v2 import covered,predecessor
        if covered(warehouse,item):predecessor(item,warehouse)
    baseline=inspect_baseline(item,warehouse)
    if not baseline["payload"]["rows"]:raise ValueError("No verified native tracked inventory to capture")
    encoded=_serialize(baseline["payload"])
    if len(encoded.encode())>2*1024*1024:raise ValueError("Tracked baseline exceeds evidence limit")
    sp="pcv2_tracked_open_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        doc=frappe.get_doc({"doctype":SESSION,"session_id":sid,"item":item,"warehouse":warehouse,"actor":actor,
        "device_id":device_id,"capture_state":"Open","baseline_json":encoded,"baseline_sha256":baseline["sha256"],
        "opened_at":now_datetime()}).insert(ignore_permissions=True)
        if reserve_inventory:reserved.reserve(doc)
        return _reply(_row(sid,warehouse))
    except Exception:
        frappe.db.rollback(save_point=sp)
        raise

def sync_capture(session_id,warehouse,entries):
    s=_own(session_id,warehouse)
    if s.capture_state!="Open":raise ValueError("Tracked session is sealed")
    if not isinstance(entries,list) or not 1<=len(entries)<=500:raise ValueError("Expected 1–500 tracked events")
    base=_base(s);verify_current(base)
    old=_events(s)
    if len(old)+len(entries)>10500:raise ValueError("Tracked event limit exceeded")
    prior={_uuid(e["event_id"]) for e in old}
    fields={"event_id","baseline_sha256","item","warehouse","location","batch","serial","uom","quantity","expected_previous","action","reason"}
    if any(not isinstance(e,dict) or set(e)!=fields for e in entries):
        raise ValueError("Exact tracked event fields required")
    ids=[_uuid(e["event_id"]) for e in entries]
    if len(set(ids))!=len(ids):raise ValueError("Duplicate event IDs in sync batch")
    if len(prior|set(ids))>10000:raise ValueError("Tracked event limit exceeded")
    if any(i not in prior and frappe.db.exists(EVENT,i) for i in ids):raise ValueError("Tracked event belongs to another session")
    # Replay exact historical events; no mutation on rejected input.
    # Keep the replay budget bounded, including exact retries at capacity.
    # A retry is verified against its original canonical fingerprint.
    historical=replay(base,old,active_locations=_locations(warehouse))
    by_id={r["event_id"]:r for r in historical["outcomes"]}
    from qcmc_logic.inventory_balance_v2 import quantity
    for e in entries:
        uid=_uuid(e["event_id"])
        if uid in by_id:
            canonical={**e,"event_id":uid,"quantity":format(quantity(e["quantity"]).normalize(),"f"),
                "expected_previous":format(quantity(e["expected_previous"]).normalize(),"f"),"reason":e["reason"].strip()}
            if _digest(_serialize(canonical))!=by_id[uid]["fingerprint"]:
                raise ValueError("Tracked event UUID reused with different content")
    fresh=[e for e in entries if _uuid(e["event_id"]) not in prior]
    result=replay(base,old+fresh,active_locations=_locations(warehouse))
    fresh_out={r["event_id"]:r for r in result["outcomes"][len(old):]}
    outcomes=[{**by_id[_uuid(e["event_id"])],"replayed":True} if _uuid(e["event_id"]) in prior else fresh_out[_uuid(e["event_id"])] for e in entries]
    sp="pcv2_tracked_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        seq=len(old)
        for e,o in zip(entries,outcomes):
            if o["replayed"]:continue
            seq+=1
            encoded=_serialize(e)
            if len(encoded.encode())>8192:raise ValueError("Tracked event too large")
            frappe.get_doc({"doctype":EVENT,"event_id":o["event_id"],"capture_session":s.name,"sequence_no":seq,
                "event_json":encoded,"event_sha256":_digest(encoded),"actor":s.actor,"recorded_at":now_datetime()}).insert(ignore_permissions=True)
        return {"protocol":"tracked-v2","session_id":s.name,"outcomes":outcomes,"event_count":seq,"posting_authorized":False}
    except Exception:
        frappe.db.rollback(save_point=sp);raise

def _sealed(s,events):
    ids=sorted(_uuid(e["event_id"]) for e in events)
    from qcmc_logic.physical_count_identity_investigation_v2 import seal_manifest
    if s.capture_state!="Finalized" or not s.sealed_at or _digest(s.manifest_json or "")!=s.manifest_sha256:
        raise ValueError("Tracked sealed manifest integrity mismatch")
    manifest=json.loads(s.manifest_json)
    if isinstance(manifest,dict) and "acquisition_id" in manifest:
        from qcmc_logic.physical_count_unknown_persistent_v2 import verify_seal
        verify_seal(s,events,manifest)
    elif manifest!=seal_manifest(s,ids):raise ValueError("Tracked sealed manifest integrity mismatch")
    return ids

def finalize_capture(session_id,warehouse,manifest,pending):
    s=_own(session_id,warehouse)
    if _pending(pending)!=0:raise ValueError("Pending tracked events must be synchronized")
    ids=_manifest(manifest);events=_events(s)
    if ids!={_uuid(e["event_id"]) for e in events}:raise ValueError("Tracked manifest does not match acknowledged events")
    if s.capture_state=="Finalized":
        _sealed(s,events)
        return {"protocol":"tracked-v2","session_id":s.name,"state":"Finalized","replayed":True}
    if s.capture_state!="Open":raise ValueError("Tracked session is not open")
    base=_base(s);verify_current(base)
    result=replay(base,events,active_locations=_locations(warehouse))
    if result["missing_count"]:raise ValueError("Explicit count or zero required for every baseline identity")
    from qcmc_logic.physical_count_identity_investigation_v2 import seal_manifest
    body=_serialize(seal_manifest(s,ids,validate_current=True))
    frappe.db.set_value(SESSION,s.name,{"capture_state":"Finalized","sealed_at":now_datetime(),"manifest_json":body,"manifest_sha256":_digest(body)})
    return {"protocol":"tracked-v2","session_id":s.name,"state":"Finalized","replayed":False}

def review_capture(session_id,warehouse):
    actor=_access(warehouse,"Stock Manager");s=_row(session_id,warehouse)
    if s.actor==actor:raise frappe.PermissionError("Independent tracked count reviewer required")
    events=_events(s);_sealed(s,events)
    base=_base(s)
    # Historical review stays available if subsequent movements changed evidence.
    old_locations={r["location"] for r in base["payload"]["rows"]}|{e["location"] for e in events}
    result=replay(base,events,active_locations=old_locations)
    try:verify_current(base);current=True
    except ValueError:current=False
    return {"session_id":s.name,"item":s.item,"warehouse":s.warehouse,"actor":s.actor,
        "baseline_current":current,"details":result["details"],"event_count":len(events),"posting_authorized":False}

def abandon_capture(session_id,warehouse,reason):
    s=_own(session_id,warehouse)
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:raise ValueError("Abandonment reason required")
    if s.capture_state!="Open":raise ValueError("Only open diagnostic captures may be abandoned")
    from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
    if reserved.available_schema() and frappe.db.exists(reserved.DOCTYPE,s.name):
        raise frappe.PermissionError("Reserved capture requires independent manager recovery")
    sp="pcv2_tracked_abandon_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        frappe.db.set_value(SESSION,s.name,{"capture_state":"Abandoned","abandon_reason":reason.strip(),"sealed_at":now_datetime()})
        reserved.release_abandoned(_row(s.name,warehouse),s.actor,reason.strip())
        return {"session_id":s.name,"state":"Abandoned"}
    except Exception:
        frappe.db.rollback(save_point=sp)
        raise
