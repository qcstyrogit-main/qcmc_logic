"""Versioned mobile API for the ERP-Local V2 pilot. No legacy fallback."""
import frappe
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic.api.stock_reconciliation import _authenticate_request_user
from qcmc_logic.utils import ensure_scanner_warehouse_access


def _auth(reconciliation,mobile_token,*,read_only_retry=False):
    if frappe.local.site!="erp.qcstyro.local":
        raise frappe.PermissionError("V2 scanner pilot is local only")
    registry._require_enabled()
    actor=_authenticate_request_user(mobile_token)
    if not actor or actor=="Guest":
        raise frappe.AuthenticationError("Scanner session expired")
    sessions._actor("Stock User")
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    ensure_scanner_warehouse_access(actor,[doc.set_warehouse],require_transact=True)
    doc.check_permission("read" if read_only_retry else "write")
    return doc,actor


def _json(value):
    return frappe.parse_json(value) if isinstance(value,str) else value


@frappe.whitelist(allow_guest=True,methods=["POST"])
def open_count(reconciliation,session_id,device_id,mobile_token=None):
    doc,actor=_auth(reconciliation,mobile_token)
    sid=sessions.open_session(doc.name,doc.set_warehouse,session_id,device_id)
    session=sessions._own_session(doc.name,sid,actor)
    return {"protocol":2,"site":frappe.local.site,"reconciliation":doc.name,
            "warehouse":doc.set_warehouse,"actor":actor,"session_id":sid,
            "state":session.session_state}


@frappe.whitelist(allow_guest=True,methods=["POST"])
def sync(reconciliation,session_id,entries,pending,mobile_token=None):
    doc,actor=_auth(reconciliation,mobile_token)
    result=sessions.sync_events(doc.name,doc.set_warehouse,session_id,_json(entries),_json(pending))
    return {"protocol":2,"session_id":session_id,**result}


@frappe.whitelist(allow_guest=True,methods=["POST"])
def finalize(reconciliation,session_id,manifest,pending,mobile_token=None):
    doc,actor=_auth(reconciliation,mobile_token,read_only_retry=True)
    sid=sessions.finalize_session(doc.name,doc.set_warehouse,session_id,_json(manifest),_json(pending))
    return {"protocol":2,"session_id":sid,"state":"Finalized"}
