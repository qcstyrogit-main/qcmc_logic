"""Owner-only recovery under the existing warehouse/session lock.

Withdrawn unrecorded requests are durably fenced; recorded observations are
never removed. Superseded approvals are not altered or implicitly acknowledged.
"""
import json
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
from qcmc_logic import physical_count_identity_investigation_v2 as investigation
from qcmc_logic import physical_count_identity_acquisition_v2 as acquisition
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic import physical_count_unknown_persistent_v2 as unknown
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_tracked_review_plan_v2 import fmt
from qcmc_logic.patches.add_physical_count_v2_unknown_intent_recovery import DOCTYPE

def ready():
    return reserved.available_schema() and bool(frappe.db.exists("DocType",DOCTYPE))

def _context(session_id,warehouse,device_id,manifest):
    if not ready():raise ValueError("Tracked recovery schema required")
    s=journal._own(session_id,warehouse)
    if s.device_id!=device_id:raise frappe.PermissionError("Matching tracked device required")
    if s.capture_state!="Open" or frappe.db.get_value(reserved.DOCTYPE,s.name,"reservation_state")!="Active":
        raise ValueError("Open reserved count required")
    events=journal._events(s)
    if journal._manifest(manifest)!={journal._uuid(e["event_id"]) for e in events}:raise ValueError("Exact synchronized event manifest required")
    return s,events

def fenced(record_id):
    return ready() and bool(frappe.db.exists(DOCTYPE,journal._uuid(record_id)))

def recover_observation(session_id,warehouse,device_id,manifest,observation,confirm=False):
    s,events=_context(session_id,warehouse,device_id,manifest)
    if confirm not in (True,1,"1"):raise ValueError("Explicit intent recovery confirmation required")
    if not isinstance(observation,dict) or set(observation)!={"record_id","batch","serial","location","qty","reason"} or any(not isinstance(v,str) or len(v)>2000 for v in observation.values()):
        raise ValueError("Exact bounded observation intent required")
    rid=journal._uuid(observation["record_id"])
    obs,_=investigation._records(s)
    recorded=next((r for r in obs if r["record_id"]==rid),None)
    common={"protocol":"tracked-v2","session_id":s.name,"record_id":rid,"posting_authorized":False}
    if recorded:
        if any(recorded[k]!=observation[k] for k in ("batch","serial","location")) or recorded["qty"]!=fmt(observation["qty"]) or recorded["reason"]!=review._reason(observation["reason"]):
            raise ValueError("Recorded observation differs from local intent")
        return {**common,"outcome":"Recorded"}
    if frappe.db.exists(investigation.OBSERVATION,rid):raise ValueError("Observation UUID belongs to another session")
    p={"session_id":s.name,"item":s.item,"warehouse":warehouse,"counter":s.actor,"device_id":device_id,"observation":observation,
       "outcome":"Withdrawn","event_ids":sorted(e["event_id"] for e in events)}
    body=_serialize(p);sha=_digest(body)
    if fenced(rid):
        r=frappe.db.get_value(DOCTYPE,rid,["capture_session","counter","payload_json","payload_sha256"],as_dict=True)
        if r.capture_session!=s.name or r.counter!=s.actor or r.payload_sha256!=_digest(r.payload_json) or r.payload_json!=body:
            raise ValueError("Conflicting withdrawal retry")
    else:
        frappe.get_doc({"doctype":DOCTYPE,"record_id":rid,"capture_session":s.name,"counter":s.actor,"payload_json":body,
            "payload_sha256":sha,"recorded_at":now_datetime()}).insert(ignore_permissions=True)
    return {**common,"outcome":"Withdrawn","recovery_sha256":sha}

def recover_approval(session_id,warehouse,device_id,manifest,approval_id,expected_sha256,confirm=False):
    s,events=_context(session_id,warehouse,device_id,manifest)
    if not unknown.enabled() or confirm not in (True,1,"1"):raise frappe.PermissionError("Explicit enabled approval recovery required")
    rows=review._records(acquisition.DOCTYPE,s)
    aid=journal._uuid(approval_id)
    prior=next((p for p in rows if p["record_id"]==aid),None)
    if not prior or _digest(_serialize(prior))!=expected_sha256:raise ValueError("Exact historical approval required")
    latest=rows[-1]
    if latest["record_id"]!=aid:
        outcome="Superseded"
    else:
        obs,dec,_=investigation._status(s)
        if prior["events_sha256"]!=_digest(_serialize(events)) or prior["investigation_sha256"]!=_digest(_serialize({"observations":obs,"decisions":dec})):
            outcome="Stale"
        else:
            seal=_serialize(unknown._manifest(s,events,prior))
            outcome="Acknowledged" if s.manifest_json==seal and s.manifest_sha256==_digest(seal) else "Retry required"
    # Keep previous seal and all approval/decision evidence. A new approval
    # requires a new explicit acknowledgment, and old digests cannot close.
    return {"protocol":"tracked-v2","session_id":s.name,"approval_id":aid,"acquisition_sha256":expected_sha256,
            "outcome":outcome,"event_ids":sorted(e["event_id"] for e in events),"posting_authorized":False}
