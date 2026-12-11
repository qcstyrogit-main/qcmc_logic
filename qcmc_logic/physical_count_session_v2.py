"""Internal V2 scanner session and workflow readiness service.

Source authentication at public endpoints is not wired yet. All operations
use the current authenticated Frappe actor and the warehouse mutex; no commits.
The final manifest is a client attestation, not evidence of unseen offline data.
"""
import json
from uuid import UUID, uuid4

import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic.patches.add_physical_count_v2_session import DOCTYPE


def _table(name):
    return chr(96)+"tab"+name+chr(96)


def _actor(role):
    user=frappe.session.user
    if not user or user=="Guest" or role not in frappe.get_roles(user):
        raise frappe.PermissionError("Physical Count requires "+role)
    return user


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError,TypeError,AttributeError) as exc:
        raise ValueError("Valid UUID required") from exc


def _pending(value):
    if isinstance(value,bool) or not isinstance(value,int) or value<0:
        raise ValueError("Pending count must be a nonnegative integer")
    return value


def _manifest(values):
    if not isinstance(values,(list,tuple)):
        raise ValueError("Manifest must be a list")
    ids=[_uuid(v) for v in values]
    if len(set(ids))!=len(ids):
        raise ValueError("Duplicate manifest event IDs")
    return set(ids)


def _context(reconciliation,warehouse, *, draft=True):
    registry._require_enabled()
    registry._lock_warehouse(warehouse)
    active=[r for r in registry._active_rows(warehouse) if r.reconciliation==reconciliation]
    if len(active)!=1:
        raise ValueError("Active reservation required")
    rows=frappe.db.sql("select docstatus,workflow_state,set_warehouse,custom_physical_count from "
        +_table("Stock Reconciliation")+" where name=%s for update",(reconciliation,),as_dict=True)
    if not rows or rows[0].docstatus!=0 or rows[0].set_warehouse!=warehouse or not rows[0].custom_physical_count:
        raise ValueError("Open matching Physical Count required")
    if draft and rows[0].workflow_state!="Draft":
        raise ValueError("Physical Count is no longer open for counting")
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    doc.check_permission("write")
    return doc


def _sessions(reconciliation):
    return frappe.db.sql("select name,scanner_user,device_id,session_state,reported_pending,"
        "acknowledged_json,last_sync_at,exception_reason,independent_count_reference from "
        +_table(DOCTYPE)+" where reconciliation=%s order by name for update",
        (reconciliation,),as_dict=True)


def _own_session(reconciliation,session_id,actor):
    matches=[r for r in _sessions(reconciliation) if r.name==_uuid(session_id)]
    if len(matches)!=1 or matches[0].scanner_user!=actor:
        raise frappe.PermissionError("Scanner session does not belong to actor")
    return matches[0]


def open_session(reconciliation,warehouse,session_id,device_id):
    actor=_actor("Stock User")
    _context(reconciliation,warehouse)
    session_id=_uuid(session_id)
    if not isinstance(device_id,str) or not device_id.strip() or len(device_id)>140:
        raise ValueError("Device identifier required")
    device_id=device_id.strip()
    for row in _sessions(reconciliation):
        if row.name==session_id:
            if row.scanner_user!=actor or row.device_id!=device_id:
                raise frappe.PermissionError("Session identity mismatch")
            return row.name
        if row.device_id==device_id and row.session_state=="Open":
            raise ValueError("Device already has an open session")
    frappe.get_doc({"doctype":DOCTYPE,"session_id":session_id,
        "reconciliation":reconciliation,"warehouse":warehouse,"scanner_user":actor,
        "device_id":device_id,"session_state":"Open","opened_at":now_datetime(),
        "reported_pending":0,"acknowledged_json":"[]"}).insert(ignore_permissions=True)
    return session_id


def sync_events(reconciliation,warehouse,session_id,entries,pending):
    actor=_actor("Stock User")
    pending=_pending(pending)
    savepoint="pcv2_sync_"+uuid4().hex
    frappe.db.savepoint(savepoint)
    try:
        _context(reconciliation,warehouse)
        session=_own_session(reconciliation,session_id,actor)
        if session.session_state!="Open":
            raise ValueError("Scanner session is sealed; late events require review")
        if not isinstance(entries,list) or len(entries)>500:
            raise ValueError("Invalid scanner event batch")
        ids=[_uuid(e["event"]["event_id"]) for e in entries]
        if any(e["event"].get("source")!="Scanner" for e in entries):
            raise ValueError("Scanner source required")
        own=set(json.loads(session.acknowledged_json or "[]"))
        others=set()
        for row in _sessions(reconciliation):
            if row.name!=session.name:
                others.update(json.loads(row.acknowledged_json or "[]"))
        if others.intersection(ids):
            raise ValueError("Event belongs to another scanner session")
        if any(i not in own and frappe.db.exists(journal.DOCTYPE,i) for i in ids):
            raise ValueError("Event already exists outside this scanner session")
        result=journal.record(reconciliation,warehouse,entries) if entries else {"outcomes":[]}
        own.update(ids)
        frappe.db.set_value(DOCTYPE,session.name,{"acknowledged_json":json.dumps(sorted(own)),
            "reported_pending":pending,"last_sync_at":now_datetime()})
        return {**result,"acknowledged_count":len(own),"reported_pending":pending}
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


def finalize_session(reconciliation,warehouse,session_id,manifest,pending):
    actor=_actor("Stock User")
    # Finalization acknowledgments may be lost after the server has sealed
    # the session. Permit only an exact read-only retry after workflow advance.
    registry._require_enabled()
    registry._lock_warehouse(warehouse)
    rows=frappe.db.sql("select docstatus,workflow_state,set_warehouse,custom_physical_count from "
        +_table("Stock Reconciliation")+" where name=%s for update",(reconciliation,),as_dict=True)
    if len(rows)!=1 or rows[0].set_warehouse!=warehouse or not rows[0].custom_physical_count:
        raise ValueError("Matching Physical Count required")
    row=rows[0]
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    doc.check_permission("read")
    session=_own_session(reconciliation,session_id,actor)
    if row.docstatus==0 and row.workflow_state=="Draft":
        _context(reconciliation,warehouse)
    elif not ((row.docstatus==0 and row.workflow_state=="For Recon")
            or (row.docstatus==1 and row.workflow_state=="Close Inventory")) or session.session_state!="Finalized":
        raise ValueError("Only finalized acknowledgment retries are allowed after forward")
    else:
        expected="Active" if row.docstatus==0 else "Released"
        reservation=frappe.db.get_value(registry.DOCTYPE,{"reconciliation":reconciliation,"warehouse":warehouse},"reservation_state")
        if reservation!=expected:
            raise ValueError("Matching reservation required for acknowledgment retry")
    if session.session_state=="Exception":
        raise ValueError("Exception session is sealed")
    if _pending(pending) or session.reported_pending:
        raise ValueError("Pending scanner events must be synchronized")
    acknowledged=set(json.loads(session.acknowledged_json or "[]"))
    if _manifest(manifest)!=acknowledged:
        raise ValueError("Final manifest does not match acknowledged events")
    if session.session_state=="Finalized":
        return session.name
    frappe.db.set_value(DOCTYPE,session.name,{"session_state":"Finalized",
        "finished_at":now_datetime(),"last_sync_at":now_datetime()})
    return session.name


def record_exception(reconciliation,warehouse,session_id,reason,independent_reference):
    actor=_actor("Stock Manager")
    _context(reconciliation,warehouse)
    matches=[r for r in _sessions(reconciliation) if r.name==_uuid(session_id)]
    if len(matches)!=1 or matches[0].session_state!="Open":
        raise ValueError("Open scanner session required")
    if matches[0].scanner_user==actor:
        raise frappe.PermissionError("Cannot approve own scanner exception")
    if any(not isinstance(v,str) or not v.strip() for v in (reason,independent_reference)):
        raise ValueError("Reason and independent count reference required")
    frappe.db.set_value(DOCTYPE,matches[0].name,{"session_state":"Exception",
        "exception_reason":reason.strip(),"independent_count_reference":independent_reference.strip(),
        "resolved_by":actor,"finished_at":now_datetime()})
    return matches[0].name


def readiness(sessions):
    blockers=[]
    for row in sessions:
        if row.get("session_state")=="Exception":
            # Evidence resolution is not integrated; fail closed.
            blockers.append({"session":row.get("name"),"code":"EXCEPTION_EVIDENCE_UNVERIFIED"})
        elif row.get("session_state")!="Finalized" or row.get("reported_pending"):
            blockers.append({"session":row.get("name"),"code":"SCANNER_NOT_FINALIZED"})
    return blockers


def guard_workflow(doc, method=None):
    """V2-only workflow guard. Legacy workflow configuration is unchanged."""
    if not registry._enabled() or not doc.get("custom_physical_count") or doc.is_new():
        return
    # Lock the persisted warehouse, not a potentially edited client field.
    persisted=frappe.db.get_value("Stock Reconciliation",doc.name,"set_warehouse")
    if not persisted:
        return
    registry._lock_warehouse(persisted)
    active=[r for r in registry._active_rows(persisted) if r.reconciliation==doc.name]
    if not active:
        return
    if doc.set_warehouse!=persisted:
        raise ValueError("Reserved warehouse cannot be changed")
    rows=frappe.db.sql("select workflow_state from "+_table("Stock Reconciliation")
        +" where name=%s for update",(doc.name,),as_dict=True)
    previous=rows[0].workflow_state
    target=doc.workflow_state
    if doc.get("custom_physical_count_results"):
        raise ValueError("Legacy detail rows cannot be mixed with V2 journal")
    sessions=_sessions(doc.name)
    participants={r.scanner_user for r in sessions}
    participants.update(frappe.get_all(journal.DOCTYPE,filters={"reconciliation":doc.name},pluck="recorded_by"))
    from qcmc_logic.physical_count_location_inspection_v2 import participants as inspection_participants
    participants.update(inspection_participants(doc.name))
    blockers=readiness(sessions)
    pending=frappe.db.sql("select name from "+_table("Physical Count Submission")
        +" where reconciliation=%s and coalesce(status,'') not in ('SUCCESS','COMPLETED') for update",(doc.name,))
    if pending:
        blockers.append({"code":"LEGACY_SUBMISSION_UNRESOLVED"})
    validate_transition(previous,target,frappe.get_roles(frappe.session.user),
                        frappe.session.user,participants,blockers)
    if target=="Close Inventory" or doc.docstatus==1:
        from qcmc_logic.physical_count_close_rehearsal_v2 import authorized
        if not authorized(doc,method):
            raise ValueError("V2 Close Inventory posting integration is not enabled")


def validate_transition(previous,target,roles,actor,participants,blockers):
    if previous==target:
        return
    if (previous,target)==("Draft","For Recon"):
        if "Stock User" not in roles:
            raise frappe.PermissionError("Stock User required to forward count")
        if blockers:
            raise ValueError("Scanner synchronization or exception review incomplete")
    elif (previous,target)==("For Recon","Close Inventory"):
        if "Stock Manager" not in roles or actor in participants:
            raise frappe.PermissionError("Independent Stock Manager required to close count")
        if blockers:
            raise ValueError("Scanner synchronization or exception review incomplete")
    else:
        raise ValueError("Invalid V2 Physical Count workflow transition")
