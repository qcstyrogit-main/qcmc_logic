"""Local opt-in unknown receipt close. Caller owns the transaction.
Counter explicitly acknowledges the acquisition approval and all events.
No whitelisted posting endpoint; never commits.
"""
import json
from uuid import uuid4
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_identity_acquisition_v2 as acquisition
from qcmc_logic import physical_count_identity_investigation_v2 as investigation
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic import physical_count_tracked_persistent_v2 as persistent
from qcmc_logic import physical_count_tracked_publication_v2 as pub
from qcmc_logic import physical_count_tracked_operational_v2 as op
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest

def enabled():
    return persistent.enabled() and frappe.conf.get("qcmc_physical_count_v2_unknown_persistent_close") in (True,1)

def _manifest(s,events,p):
    obs,dec,_=investigation._status(s)
    if p["events_sha256"]!=_digest(_serialize(events)) or p["investigation_sha256"]!=_digest(_serialize({"observations":obs,"decisions":dec})) or p["baseline_sha256"]!=s.baseline_sha256:
        raise ValueError("Unknown identity acquisition evidence changed")
    return {"event_ids":sorted(journal._uuid(e["event_id"]) for e in events),"identity_investigation_sha256":p["investigation_sha256"],
        "acquisition_id":p["record_id"],"acquisition_sha256":_digest(_serialize(p))}

def _approval_record(s,approval_id):
    rows=review._records(acquisition.DOCTYPE,s)
    if not rows or rows[-1]["record_id"]!=journal._uuid(approval_id):raise ValueError("Latest acquisition approval required")
    return rows[-1]

def acknowledge(session_id,warehouse,approval_id,manifest,pending):
    if not enabled():raise frappe.PermissionError("Persistent unknown identity close disabled")
    s=journal._own(session_id,warehouse)
    if s.capture_state!="Open" or journal._pending(pending)!=0:raise ValueError("Open count with no pending events required")
    events=journal._events(s)
    if journal._manifest(manifest)!={journal._uuid(e["event_id"]) for e in events}:raise ValueError("Acknowledged event manifest mismatch")
    p=_approval_record(s,approval_id)
    body=_serialize(_manifest(s,events,p))
    replayed=s.manifest_json==body and s.manifest_sha256==_digest(body)
    frappe.db.set_value(journal.SESSION,s.name,{"manifest_json":body,"manifest_sha256":_digest(body)})
    return {"session_id":s.name,"acquisition_sha256":_digest(_serialize(p)),"replayed":replayed,"posting_authorized":False}

def verify_seal(s,events,manifest):
    p=_approval_record(s,manifest["acquisition_id"])
    if manifest!=_manifest(s,events,p):raise ValueError("Unknown receipt sealed manifest mismatch")
    return p

def verify_publication(s,p):
    events=journal._events(s)
    manifest=json.loads(s.manifest_json or "{}")
    if not isinstance(manifest,dict) or "acquisition_id" not in manifest:raise ValueError("Missing acquisition seal")
    if s.capture_state!="Finalized" or not s.sealed_at or _digest(s.manifest_json)!=s.manifest_sha256:raise ValueError("Invalid acquisition seal")
    approval=verify_seal(s,events,manifest)
    if p["approval_id"]!=approval["record_id"] or p["acquisition_sha256"]!=_digest(_serialize(approval)) or p["review_digest"]!=p["acquisition_sha256"] or p["actor"]!=approval["reviewer"]:raise ValueError("Unknown receipt acquisition binding mismatch")
    f=p["footprint"]
    from qcmc_logic.inventory_balance_v2 import quantity
    if any(f[k]!=approval[k] for k in ("item","warehouse","batch","serial","location","expense_account","cost_center")) or any(quantity(f[k])!=quantity(approval[k]) for k in ("qty","rate")):raise ValueError("Unknown receipt approved footprint mismatch")

def close_local(session_id,warehouse,approval_id,expected_sha):
    if not enabled():raise frappe.PermissionError("Persistent unknown identity close disabled")
    actor,s=investigation._manager(session_id,warehouse)
    approval_id=journal._uuid(approval_id)
    if pub.checked_exists(pub.PUBLICATION,s.name):
        p,sha=pub._load(pub.PUBLICATION,s.name);persistent.assert_released(s,p,sha)
        if not p.get("acquisition_sha256") or p["approval_id"]!=approval_id or p["actor"]!=actor or p["acquisition_sha256"]!=expected_sha:raise ValueError("Conflicting unknown receipt retry")
        if pub.checked_exists(pub.RESTORATION,s.name):raise ValueError("Cancelled unknown receipt cannot be reposted")
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Unknown receipt checkpoint missing")
        return persistent._result(p,sha,"Closed",True)
    p=acquisition.approved(session_id,warehouse,approval_id)
    if _digest(_serialize(p))!=expected_sha:raise ValueError("Exact acquisition approval checksum required")
    events=journal._events(s)
    body=_serialize(_manifest(s,events,p))
    if s.manifest_json!=body or s.manifest_sha256!=_digest(body):raise ValueError("Counter acknowledgement required")
    persistent._pending_repost(s,"closing")
    sp="pcv2_unknown_close_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        from qcmc_logic.physical_count_unknown_receipt_rehearsal_v2 import rehearse
        rehearse(session_id,warehouse,p["observation_id"],p["decision_id"],p["expense_account"],p["cost_center"],acquisition_approval=p,persistent_close=True)
        publication,sha=pub._load(pub.PUBLICATION,s.name);persistent.assert_released(journal._row(s.name,warehouse),publication,sha)
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Unknown receipt checkpoint missing")
        return persistent._result(publication,sha,"Closed",False)
    except Exception:
        frappe.db.rollback(save_point=sp);raise
