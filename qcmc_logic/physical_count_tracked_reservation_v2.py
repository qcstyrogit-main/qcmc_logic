"""Local whole-item tracked movement lock, independent of posting enablement."""
import frappe
from frappe.utils import now_datetime
from qcmc_logic.patches.add_physical_count_v2_tracked_reservation import DOCTYPE
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector

def available_schema():
    return getattr(frappe.local,"site",None)=="erp.qcstyro.local" and bool(frappe.db.exists("DocType",DOCTYPE))

def enabled():
    return available_schema() and frappe.conf.get("qcmc_physical_count_v2_tracked_reservations") in (True,1)

def _table():
    return chr(96)+"tab"+DOCTYPE+chr(96)

def active(warehouse):
    """Caller holds warehouse mutex; read current rows even after flag disable."""
    if not available_schema():return []
    return frappe.db.sql("select name,capture_session,warehouse,item,baseline_sha256 from "+_table()+
        " where warehouse=%s and reservation_state='Active' order by name for update",(warehouse,),as_dict=True)

def conflicts(scope):
    return ["Tracked:"+r.capture_session for r in active(scope.warehouse)
        if scope.overlaps(CountScope(scope.warehouse,Mode.PARTIAL,(Selector(r.item),)))]

def movement_conflicts(warehouse,item=None):
    return ["Tracked:"+r.capture_session for r in active(warehouse) if not item or item==r.item]

def reserve(session):
    from qcmc_logic import physical_count_reservation_v2 as registry
    if not enabled() or not registry._enabled():raise ValueError("Tracked reservations disabled")
    registry._lock_warehouse(session.warehouse)
    if session.capture_state!="Open":raise ValueError("Only a new open tracked capture may reserve stock")
    if frappe.db.exists(DOCTYPE,session.name):raise ValueError("Tracked reservation cannot be replaced")
    if registry.movement_conflicts(session.warehouse,session.item):raise ValueError("Overlapping inventory reservation")
    frappe.get_doc({"doctype":DOCTYPE,"capture_session":session.name,"warehouse":session.warehouse,"item":session.item,
        "reservation_state":"Active","baseline_sha256":session.baseline_sha256,"reserved_by":session.actor,
        "reserved_at":now_datetime()}).insert(ignore_permissions=True)

def release_abandoned(session,actor,reason):
    if not available_schema():return False
    from qcmc_logic import physical_count_reservation_v2 as registry
    registry._lock_warehouse(session.warehouse)
    row=next((r for r in active(session.warehouse) if r.capture_session==session.name),None)
    if not row:return False
    if session.capture_state!="Abandoned" or row.item!=session.item or row.baseline_sha256!=session.baseline_sha256:
        raise ValueError("Matching abandoned capture required")
    frappe.db.set_value(DOCTYPE,row.name,{"reservation_state":"Released","released_at":now_datetime(),
        "released_by":actor,"release_reason":reason})
    return True
