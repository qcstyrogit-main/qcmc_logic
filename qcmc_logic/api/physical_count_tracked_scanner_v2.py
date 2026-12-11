"""Authenticated mobile API for diagnostic tracked capture, separate protocol."""
import frappe
from qcmc_logic.physical_count_tracked_journal_v2 import enabled,open_capture,sync_capture,finalize_capture,abandon_capture
from qcmc_logic.api.stock_reconciliation import _authenticate_request_user

def _auth(token):
    if not enabled():raise frappe.PermissionError("Tracked diagnostic capture disabled")
    from qcmc_logic.api.mobile_auth import extract_mobile_token,_locked_token_and_family,_validate_family_user,MobileAuthError
    raw=extract_mobile_token(token)
    try:
        record,family=_locked_token_and_family(raw)
        _validate_family_user(record,family)
        if record.status not in ("Active","Grace"):raise MobileAuthError("MOBILE_TOKEN_INVALID","Invalid token state")
    except MobileAuthError:
        raise frappe.AuthenticationError("Valid scanner device token required")
    if frappe.session.user not in ("Guest",family.user):raise frappe.PermissionError("Scanner credential identity mismatch")
    actor=_authenticate_request_user(raw)
    if not actor or actor!=family.user or actor!=frappe.session.user:raise frappe.AuthenticationError("Scanner session expired")
    return family

def _binding_ready():
    from qcmc_logic.patches.add_physical_count_v2_tracked_device_binding import DOCTYPE
    if not frappe.db.exists("DocType",DOCTYPE):raise frappe.PermissionError("Tracked device binding schema required")
    return DOCTYPE

def _bound(session_id,warehouse,family):
    from qcmc_logic import physical_count_tracked_journal_v2 as journal
    from qcmc_logic.physical_count_session_v2 import _table
    dt=_binding_ready()
    s=journal._own(session_id,warehouse)
    rows=frappe.db.sql("select name,capture_session,device_session,counter,device_label from "+_table(dt)+" where name=%s for update",(s.name,),as_dict=True)
    if len(rows)!=1 or (rows[0].name,rows[0].capture_session,rows[0].device_session,rows[0].counter,rows[0].device_label)!=(s.name,s.name,family.name,s.actor,s.device_id) or family.user!=s.actor:
        raise frappe.PermissionError("Tracked count belongs to another device session or requires independent recovery")
    return s

def _open(session_id,item,warehouse,device_id,family,reserved=False):
    from qcmc_logic import physical_count_tracked_journal_v2 as journal
    from qcmc_logic.physical_count_session_v2 import _table,_uuid
    from frappe.utils import now_datetime
    dt=_binding_ready()
    actor=journal._access(warehouse)
    if actor!=family.user:raise frappe.PermissionError("Matching scanner device user required")
    sid=_uuid(session_id)
    existing=frappe.db.sql("select name from "+_table(journal.SESSION)+" where name=%s for update",(sid,))
    if existing:
        _bound(sid,warehouse,family)
        return open_capture(sid,item,warehouse,device_id,reserve_inventory=reserved)
    result=open_capture(sid,item,warehouse,device_id,reserve_inventory=reserved)
    frappe.get_doc({"doctype":dt,"capture_session":sid,"device_session":family.name,"counter":actor,"device_label":result["device_id"],"recorded_at":now_datetime()}).insert(ignore_permissions=True)
    _bound(sid,warehouse,family)
    return result

from functools import wraps

class TrackedRequestError(frappe.ValidationError,ValueError):
    http_status_code=400

# Only known caller-input mistakes are normalized. Evidence integrity,
# configuration and database faults retain their original error handling.
_INPUT_ERRORS=frozenset((
    "Valid UUID required","Valid event UUID required","Device identifier required",
    "Expected 1–500 tracked events","Exact tracked event fields required",
    "Duplicate event IDs in sync batch","Tracked event too large",
    "Pending count must be a nonnegative integer","Manifest must be a list",
    "Duplicate manifest event IDs","Pending tracked events must be synchronized",
    "Tracked manifest does not match acknowledged events",
    "Explicit count or zero required for every baseline identity",
    "Abandonment reason required","Invalid tracked quantity/action/reason",
    "Serial count must be zero or one in stock UOM","Invalid resulting tracked count",
    "Exact displayed acquisition approval required","Exact historical approval required",
    "Exact synchronized event manifest required","Explicit intent recovery confirmation required",
    "Exact bounded observation intent required","Exact single identity required",
    "Invalid observed identity, quantity or location",
))

def _validate_input(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        try:return fn(*args,**kwargs)
        except ValueError as exc:
            if str(exc) in _INPUT_ERRORS:raise TrackedRequestError(str(exc)) from exc
            raise
    return wrapped

def _json(v):
    if not isinstance(v,str):return v
    try:return frappe.parse_json(v)
    except (ValueError,TypeError) as exc:raise TrackedRequestError("Invalid JSON input") from exc

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def open_count(session_id,item,warehouse,device_id,mobile_token=None):
    return _open(session_id,item,warehouse,device_id,_auth(mobile_token))

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def open_reserved_count(session_id,item,warehouse,device_id,mobile_token=None):
    return _open(session_id,item,warehouse,device_id,_auth(mobile_token),True)

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def sync(session_id,warehouse,entries,mobile_token=None):
    _bound(session_id,warehouse,_auth(mobile_token))
    return sync_capture(session_id,warehouse,_json(entries))

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def finalize(session_id,warehouse,manifest,pending,mobile_token=None):
    _bound(session_id,warehouse,_auth(mobile_token))
    return finalize_capture(session_id,warehouse,_json(manifest),_json(pending))

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def abandon(session_id,warehouse,reason,mobile_token=None):
    _bound(session_id,warehouse,_auth(mobile_token))
    return abandon_capture(session_id,warehouse,reason)

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def report_unknown_identity(session_id,warehouse,record_id,batch,serial,location,qty,reason,mobile_token=None):
    _bound(session_id,warehouse,_auth(mobile_token))
    from qcmc_logic.physical_count_identity_investigation_v2 import observe
    return {**observe(session_id,warehouse,record_id,batch,serial,location,qty,reason),"protocol":"tracked-v2"}

def _acquisition_preview(session_id,warehouse):
    from qcmc_logic import physical_count_unknown_persistent_v2 as unknown
    from qcmc_logic import physical_count_tracked_journal_v2 as journal
    from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
    from qcmc_logic import physical_count_tracked_review_v2 as review
    from qcmc_logic import physical_count_identity_acquisition_v2 as acquisition
    from qcmc_logic.physical_count_baseline_v2 import _digest,_serialize
    if not unknown.enabled():raise frappe.PermissionError("Persistent unknown identity close disabled")
    s=journal._own(session_id,warehouse)
    if s.capture_state!="Open" or not reserved.available_schema() or frappe.db.get_value(reserved.DOCTYPE,s.name,"reservation_state")!="Active":
        raise ValueError("Open reserved count required")
    rows=review._records(acquisition.DOCTYPE,s)
    if not rows:return {"protocol":"tracked-v2","session_id":s.name,"approval":None,"posting_authorized":False}
    p=rows[-1]
    events=journal._events(s)
    seal=unknown._manifest(s,events,p)
    body=_serialize(seal)
    return {"protocol":"tracked-v2","session_id":s.name,"approval":{k:p[k] for k in ("record_id","batch","serial","location","qty","rate","acquisition_reference")},
        "acquisition_sha256":_digest(_serialize(p)),"event_ids":seal["event_ids"],
        "acknowledged":s.manifest_json==body and s.manifest_sha256==_digest(body),"posting_authorized":False}

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def acquisition_preview(session_id,warehouse,mobile_token=None):
    _bound(session_id,warehouse,_auth(mobile_token))
    return _acquisition_preview(session_id,warehouse)

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def acknowledge_acquisition(session_id,warehouse,approval_id,expected_sha256,manifest,pending,mobile_token=None):
    _bound(session_id,warehouse,_auth(mobile_token))
    preview=_acquisition_preview(session_id,warehouse)
    if not preview["approval"] or preview["approval"]["record_id"]!=approval_id or preview["acquisition_sha256"]!=expected_sha256:
        raise ValueError("Exact displayed acquisition approval required")
    from qcmc_logic.physical_count_unknown_persistent_v2 import acknowledge
    result=acknowledge(session_id,warehouse,approval_id,_json(manifest),_json(pending))
    return {**result,"protocol":"tracked-v2"}

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def session_status(session_id,warehouse,device_id,mobile_token=None):
    """Read authoritative owner-scoped lifecycle; never post or release stock."""
    _bound(session_id,warehouse,_auth(mobile_token))
    from qcmc_logic import physical_count_tracked_journal_v2 as journal
    from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic import physical_count_tracked_persistent_v2 as persistent
    s=journal._own(session_id,warehouse)
    if s.device_id!=device_id:raise frappe.PermissionError("Matching tracked device required")
    journal._base(s)
    events=journal._events(s)
    if s.capture_state=="Finalized":journal._sealed(s,events)
    reservation=frappe.db.get_value(reserved.DOCTYPE,s.name,"reservation_state") if reserved.available_schema() else None
    state=s.capture_state
    publication=None
    from qcmc_logic import physical_count_tracked_zero_close_v2 as zero
    if zero.exists(s.name):
        publication=zero.read(s);state=publication["state"]
    elif pub.schema_ready() and frappe.db.exists(pub.PUBLICATION,s.name):
        p,sha=pub._load(pub.PUBLICATION,s.name)
        persistent.assert_released(s,p,sha)
        if state!="Finalized":raise ValueError("Published count must be finalized")
        state="Closed"
        if frappe.db.exists(pub.RESTORATION,s.name):
            r,_=pub._load(pub.RESTORATION,s.name)
            if (r["session_id"],r["item"],r["warehouse"],r["publication_sha256"],r["restored"])!=(s.name,s.item,s.warehouse,sha,p["before"]):
                raise ValueError("Tracked restoration publication mismatch")
            state="Cancelled"
        publication=persistent._result(p,sha,state,False)
    elif reservation=="Released" and state!="Abandoned":
        raise ValueError("Released tracked count missing terminal evidence")
    if state=="Abandoned" and reservation=="Active":raise ValueError("Abandoned count retains reservation")
    return {"protocol":"tracked-v2","site":frappe.local.site,"session_id":s.name,"actor":s.actor,"item":s.item,"warehouse":s.warehouse,
        "device_id":s.device_id,"state":state,"reservation_state":reservation,"event_ids":[e["event_id"] for e in events],
        "publication":publication,"posting_authorized":False}

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def recover_unknown_intent(session_id,warehouse,device_id,manifest,observation,confirm=False,mobile_token=None):
    _bound(session_id,warehouse,_auth(mobile_token))
    from qcmc_logic.physical_count_tracked_recovery_v2 import recover_observation
    return recover_observation(session_id,warehouse,device_id,_json(manifest),_json(observation),confirm)

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def recover_acquisition_intent(session_id,warehouse,device_id,manifest,approval_id,expected_sha256,confirm=False,mobile_token=None):
    _bound(session_id,warehouse,_auth(mobile_token))
    from qcmc_logic.physical_count_tracked_recovery_v2 import recover_approval
    return recover_approval(session_id,warehouse,device_id,_json(manifest),approval_id,expected_sha256,confirm)

@frappe.whitelist(allow_guest=True,methods=["POST"])
@_validate_input
def retirement_receipt(session_id,warehouse,item,device_id,expected_baseline_sha256=None,mobile_token=None):
    from qcmc_logic.physical_count_lost_device_v2 import retirement_receipt as receipt
    return receipt(session_id,warehouse,item,device_id,_auth(mobile_token),expected_baseline_sha256)

@frappe.whitelist(methods=["POST"])
def review(session_id,warehouse):
    from qcmc_logic.physical_count_tracked_journal_v2 import review_capture
    return review_capture(session_id,warehouse)