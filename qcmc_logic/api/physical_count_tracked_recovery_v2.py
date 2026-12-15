"""Controlled recovery of an active tracked reservation without posting."""
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
from qcmc_logic import physical_count_reservation_v2 as registry

@frappe.whitelist(methods=["POST"])
def lost_device_preview(session_id,warehouse):
    from qcmc_logic.physical_count_lost_device_v2 import preview
    return preview(session_id,warehouse)

@frappe.whitelist(methods=["POST"])
def recover_lost_device(session_id,warehouse,expected_sha256,reason,confirm=False):
    from qcmc_logic.physical_count_lost_device_v2 import release
    return release(session_id,warehouse,expected_sha256,reason,confirm)

@frappe.whitelist(methods=["POST"])
def release_without_posting(session_id,warehouse,reason,confirm_discard_pending=False):
    # Remains available if the pilot or registry flag is turned off. No stock writes.
    if not reserved.available_schema():raise frappe.PermissionError("Local tracked recovery only")
    actor=journal._actor("Stock Manager")
    if not journal.check_warehouse_access(actor,warehouse,require_transact=True):
        raise frappe.PermissionError("Warehouse transaction access denied")
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:
        raise ValueError("Documented abandonment reason required")
    if confirm_discard_pending not in (True,1,"1"):
        raise ValueError("Explicit acknowledgment of potentially unsynchronized counts required")
    registry._lock_warehouse(warehouse)
    s=journal._row(session_id,warehouse)
    if s.actor==actor:raise frappe.PermissionError("Independent recovery manager required")
    from qcmc_logic import physical_count_tracked_zero_close_v2 as zero
    if zero.exists(s.name):raise ValueError("Zero closing audit requires controlled cancellation")
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    if pub.schema_ready() and frappe.db.exists(pub.PUBLICATION,s.name):
        p,_=pub._load(pub.PUBLICATION,s.name)
        if p.get("persistent"):raise ValueError("Published adjustment requires controlled cancellation")
    row=frappe.db.get_value(reserved.DOCTYPE,s.name,["reservation_state","release_reason","released_by"],as_dict=True)
    if not row:raise ValueError("Operational tracked reservation required")
    if row.reservation_state=="Released":
        if s.capture_state!="Abandoned" or row.release_reason!=reason.strip() or row.released_by!=actor:
            raise ValueError("Conflicting release retry")
        return {"session_id":s.name,"state":"Abandoned","replayed":True,"posting_authorized":False}
    if s.capture_state not in ("Open","Finalized"):raise ValueError("Invalid tracked recovery state")
    # Preserve all existing events, reviews and manifest.
    events=journal._events(s)
    if s.capture_state=="Finalized":journal._sealed(s,events)
    from uuid import uuid4
    sp="pcv2_tracked_recovery_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        frappe.db.set_value(journal.SESSION,s.name,{"capture_state":"Abandoned","abandon_reason":reason.strip(),
            "sealed_at":s.sealed_at or now_datetime()})
        if not reserved.release_abandoned(journal._row(s.name,warehouse),actor,reason.strip()):
            raise ValueError("Reservation release failed")
        return {"session_id":s.name,"state":"Abandoned","replayed":False,"posting_authorized":False}
    except Exception:
        frappe.db.rollback(save_point=sp);raise
