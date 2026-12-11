"""Independent abandonment of a lost scanner count; never transfers ownership.

Original token family must already be revoked by authorized administration.
A legacy unbound capture may also be recovered explicitly. The original
binding, events, manifests and investigation/review records remain intact.
"""
import json
from uuid import uuid4
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_tracked_publication_v2 as pub
from qcmc_logic import physical_count_tracked_zero_close_v2 as zero
from qcmc_logic.physical_count_session_v2 import _table,_uuid
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.patches.add_physical_count_v2_tracked_device_binding import DOCTYPE as BINDING
from qcmc_logic.patches.add_physical_count_v2_lost_device_recovery import DOCTYPE

def ready():
    return reserved.available_schema() and all(frappe.db.exists("DocType",d) for d in (BINDING,DOCTYPE))

def _context(session_id,warehouse):
    if not ready():raise frappe.PermissionError("Local lost device recovery schema required")
    actor=journal._actor("Stock Manager")
    if not journal.check_warehouse_access(actor,warehouse,require_transact=True):raise frappe.PermissionError("Warehouse transaction access denied")
    sid=_uuid(session_id)
    # Lock original family before warehouse, in the same order as scanner auth.
    first=frappe.db.get_value(BINDING,sid,"device_session")
    family=None
    if first:
        rows=frappe.db.sql("select name,user,revoked,revoked_at from "+_table("Mobile Device Session")+" where name=%s for update",(first,),as_dict=True)
        if len(rows)!=1:raise ValueError("Original device family evidence missing")
        family=rows[0]
    registry._lock_warehouse(warehouse)
    s=journal._row(sid,warehouse)
    if s.actor==actor:raise frappe.PermissionError("Independent recovery manager required")
    if not frappe.has_permission("Item",ptype="read",doc=s.item):raise frappe.PermissionError("Item read permission required")
    rows=frappe.db.sql("select name,capture_session,device_session,counter,device_label from "+_table(BINDING)+" where name=%s for update",(sid,),as_dict=True)
    binding=rows[0] if rows else None
    if binding and (binding.name,binding.capture_session,binding.device_session,binding.counter,binding.device_label)!=(sid,sid,first,s.actor,s.device_id) or bool(binding)!=bool(first) or family and family.user!=s.actor:
        raise ValueError("Original device binding changed; retry fresh transaction")
    return actor,s,binding,family

def _history(s):
    from qcmc_logic import physical_count_tracked_review_v2 as review
    from qcmc_logic import physical_count_identity_investigation_v2 as investigation
    from qcmc_logic import physical_count_identity_acquisition_v2 as acquisition
    from qcmc_logic import physical_count_tracked_excess_v2 as excess
    result={}
    for dt in (review.CORRECTION,review.DECISION,acquisition.DOCTYPE,excess.DOCTYPE):
        if frappe.db.exists("DocType",dt):result[dt]=_digest(_serialize(review._records(dt,s)))
    if investigation.schema_ready():
        obs,dec=investigation._records(s)
        result["investigation"]=_digest(_serialize({"observations":obs,"decisions":dec}))
    return result

def _evidence(s,binding,family):
    journal._base(s);events=journal._events(s)
    if s.capture_state=="Finalized":journal._sealed(s,events)
    if s.manifest_json and _digest(s.manifest_json)!=s.manifest_sha256:raise ValueError("Tracked manifest integrity mismatch")
    r=frappe.db.get_value(reserved.DOCTYPE,s.name,["capture_session","item","warehouse","baseline_sha256","reservation_state","reserved_by"],as_dict=True)
    if not r or (r.capture_session,r.item,r.warehouse,r.baseline_sha256,r.reserved_by)!=(s.name,s.item,s.warehouse,s.baseline_sha256,s.actor):raise ValueError("Matching operational reservation required")
    return {"session_id":s.name,"item":s.item,"warehouse":s.warehouse,"counter":s.actor,"device_label":s.device_id,
            "device_family":binding.device_session if binding else None,"device_revoked":bool(family.revoked) if family else None,
            "revoked_at":str(family.revoked_at) if family and family.revoked_at else None,
            "capture_state":s.capture_state,"reservation_state":r.reservation_state,"baseline_sha256":s.baseline_sha256,
            "event_ids":[e["event_id"] for e in events],"events_sha256":_digest(_serialize(events)),
            "manifest_sha256":s.manifest_sha256 or None,"history_sha256":_history(s)}

def _audit(s,binding,family):
    rows=frappe.db.sql("select capture_session,manager,payload_json,payload_sha256 from "+_table(DOCTYPE)+" where name=%s for update",(s.name,),as_dict=True)
    if not rows:return None
    r=rows[0]
    if _digest(r.payload_json)!=r.payload_sha256:raise ValueError("Lost device recovery checksum mismatch")
    p=json.loads(r.payload_json)
    if (r.capture_session,p["evidence"]["session_id"],p["evidence"]["item"],p["evidence"]["warehouse"],p["manager"])!=(s.name,s.name,s.item,s.warehouse,r.manager):raise ValueError("Lost device recovery scope mismatch")
    e=p["evidence"];events=journal._events(s);journal._base(s)
    if (e["device_family"],e["device_label"],e["counter"],e["device_revoked"])!=(binding.device_session if binding else None,s.device_id,s.actor,bool(family.revoked) if family else None):raise ValueError("Lost device recovery original binding mismatch")
    if p["evidence_sha256"]!=_digest(_serialize(e)) or e["events_sha256"]!=_digest(_serialize(events)) or e["event_ids"]!=[x["event_id"] for x in events] or e["baseline_sha256"]!=s.baseline_sha256 or e["manifest_sha256"]!=(s.manifest_sha256 or None) or e["history_sha256"]!=_history(s):
        raise ValueError("Lost device recovery historical evidence mismatch")
    release=frappe.db.get_value(reserved.DOCTYPE,s.name,["reservation_state","released_by","release_reason"],as_dict=True)
    if not release or (s.capture_state,release.reservation_state,release.released_by,release.release_reason)!=("Abandoned","Released",r.manager,p["reason"]):raise ValueError("Lost device recovery release mismatch")
    return {"audit":p,"audit_sha256":r.payload_sha256}

def preview(session_id,warehouse):
    actor,s,binding,family=_context(session_id,warehouse)
    prior=_audit(s,binding,family)
    if prior:return {**prior,"session_id":s.name,"can_recover":False,"posting_authorized":False}
    e=_evidence(s,binding,family)
    blocked=[]
    if s.capture_state not in ("Open","Finalized") or e["reservation_state"]!="Active":blocked.append("Active open or finalized reserved count required")
    if binding and not family.revoked:blocked.append("Original device family must be revoked by authorized administrator")
    if zero.exists(s.name) or pub.schema_ready() and frappe.db.exists(pub.PUBLICATION,s.name):blocked.append("Published count requires controlled cancellation")
    return {"session_id":s.name,"evidence":e,"evidence_sha256":_digest(_serialize(e)),"can_recover":not blocked,"blockers":blocked,"posting_authorized":False}

def release(session_id,warehouse,expected_sha256,reason,confirm=False):
    if confirm not in (True,1,"1"):raise frappe.PermissionError("Explicit acknowledgment of lost unsynchronized events required")
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:raise ValueError("Documented lost device reason required")
    reason=reason.strip()
    actor,s,binding,family=_context(session_id,warehouse)
    prior=_audit(s,binding,family)
    if prior:
        p=prior["audit"]
        if (p["manager"],p["reason"],p["evidence_sha256"])!=(actor,reason,expected_sha256):raise ValueError("Conflicting lost device recovery retry")
        return {**prior,"session_id":s.name,"state":"Abandoned","replayed":True,"posting_authorized":False}
    e=_evidence(s,binding,family);sha=_digest(_serialize(e))
    if sha!=expected_sha256:raise ValueError("Lost device recovery evidence changed; refresh")
    if binding and not family.revoked:raise frappe.PermissionError("Original device family must be revoked")
    if s.capture_state not in ("Open","Finalized") or e["reservation_state"]!="Active":raise ValueError("Active reserved count required")
    if zero.schema_ready() and pub.checked_exists(zero.CLOSE,s.name) or pub.schema_ready() and pub.checked_exists(pub.PUBLICATION,s.name):raise ValueError("Published count requires controlled cancellation")
    sp="pcv2_lost_device_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        from qcmc_logic.api.physical_count_tracked_recovery_v2 import release_without_posting
        result=release_without_posting(s.name,warehouse,reason,True)
        if result["replayed"]:raise ValueError("Unexpected recovery replay")
        p={"evidence":e,"evidence_sha256":sha,"manager":actor,"reason":reason,"unsynchronized_loss_acknowledged":True,"replacement_requires_new_count":True}
        body=_serialize(p);audit_sha=_digest(body)
        frappe.get_doc({"doctype":DOCTYPE,"capture_session":s.name,"manager":actor,"payload_json":body,"payload_sha256":audit_sha,"recorded_at":now_datetime()}).insert(ignore_permissions=True)
        return {**_audit(journal._row(s.name,warehouse),binding,family),"session_id":s.name,"state":"Abandoned","replayed":False,"posting_authorized":False}
    except Exception:
        frappe.db.rollback(save_point=sp);raise

def retirement_receipt(session_id,warehouse,item,device_id,family,expected_baseline_sha256=None):
    """Narrow proof of independently released reservation, never count access.

    Caller already holds the current authenticated family lock. The old
    family must be revoked (or absent for legacy records). Lock it before
    warehouse and session. No event, baseline or review data is returned.
    """
    if not ready():raise frappe.PermissionError("Lost device recovery unavailable")
    sid=_uuid(session_id)
    denied="Independent lost device release proof unavailable"
    original=frappe.db.get_value(BINDING,sid,"device_session")
    old=None
    if original:
        if original==family.name:raise frappe.PermissionError(denied)
        rows=frappe.db.sql("select name,user,revoked,revoked_at from "+_table("Mobile Device Session")+" where name=%s for update",(original,),as_dict=True)
        if len(rows)!=1 or not rows[0].revoked or rows[0].user!=family.user:raise frappe.PermissionError(denied)
        old=rows[0]
    s=journal._own(sid,warehouse)
    if (s.actor,s.item,s.device_id)!=(family.user,item,device_id) or s.capture_state!="Abandoned":raise frappe.PermissionError(denied)
    if expected_baseline_sha256 is not None and expected_baseline_sha256!=s.baseline_sha256:raise frappe.PermissionError(denied)
    rows=frappe.db.sql("select name,capture_session,device_session,counter,device_label from "+_table(BINDING)+" where name=%s for update",(sid,),as_dict=True)
    binding=rows[0] if rows else None
    if len(rows)>1 or bool(binding)!=bool(original) or binding and (binding.name,binding.capture_session,binding.device_session,binding.counter,binding.device_label)!=(sid,sid,original,s.actor,s.device_id):
        raise frappe.PermissionError(denied)
    a=_audit(s,binding,old)
    if not a:raise frappe.PermissionError(denied)
    p=a["audit"]
    if p["manager"]==s.actor or not p.get("unsynchronized_loss_acknowledged") or not p.get("replacement_requires_new_count"):
        raise frappe.PermissionError(denied)
    if zero.schema_ready() and pub.checked_exists(zero.CLOSE,s.name) or pub.schema_ready() and pub.checked_exists(pub.PUBLICATION,s.name):
        raise frappe.PermissionError(denied)
    return {"protocol":"tracked-v2","site":frappe.local.site,"session_id":sid,"item":item,"warehouse":warehouse,
            "device_id":device_id,"state":"Abandoned","reservation_state":"Released",
            "recovery_sha256":a["audit_sha256"],"retirement_authorized":True,"posting_authorized":False}
