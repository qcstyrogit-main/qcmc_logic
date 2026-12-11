"""Authenticated local operational actions. All mutation endpoints are POST.

The Desk never supplies warehouse balances or permission overrides. A close
must match the exact server-computed plan reviewed before confirmation.
All operations remain gated; no explicit database commit.
"""
import re
import frappe
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_lifecycle_v2 as lifecycle
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.api import physical_count_cost_review_v2 as review
from qcmc_logic.physical_count_session_v2 import _actor
from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE as AUDIT
from qcmc_logic.utils import check_warehouse_access

def _doc(reconciliation,role=None,permission="read"):
    lifecycle._local_only()
    actor=_actor(role) if role else frappe.session.user
    if not actor or actor=="Guest":
        raise frappe.PermissionError("Authenticated user required")
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    doc.check_permission(permission)
    if not doc.custom_physical_count or not doc.set_warehouse:
        raise ValueError("Saved Physical Count with warehouse required")
    if not check_warehouse_access(actor,doc.set_warehouse,require_transact=True):
        raise frappe.PermissionError("Warehouse transaction access denied")
    return doc

@frappe.whitelist()
def availability(reconciliation):
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled():
        return {"available":False}
    try:
        doc=_doc(reconciliation)
    except frappe.PermissionError:
        return {"available":False}
    roles=set(frappe.get_roles())
    if not roles.intersection({"Stock User","Stock Manager"}):
        return {"available":False}
    registry._lock_warehouse(doc.set_warehouse)
    doc.reload()
    reservation=frappe.db.get_value(registry.DOCTYPE,{"reconciliation":doc.name},
        ["reservation_state","count_mode","scope_json"],as_dict=True)
    active=bool(reservation and reservation.reservation_state=="Active")
    manager="Stock Manager" in roles
    worker="Stock User" in roles
    audit=frappe.db.get_value(AUDIT,{"reconciliation":doc.name},"close_state")
    independent=manager and (not active or frappe.session.user not in review._participants(doc.name))
    from qcmc_logic import physical_count_close_rehearsal_v2 as closing
    persistent=closing.persistence_enabled()
    legacy=bool(doc.get("custom_physical_count_results") or frappe.db.exists("Physical Count Submission",{"reconciliation":doc.name}))
    return {"available":True,"active":active,"mode":reservation.count_mode if reservation else None,
            "start":bool(worker and doc.docstatus==0 and doc.workflow_state=="Draft" and not reservation and not legacy and doc.has_permission("write")),
            "preview":bool(independent and active and doc.docstatus==0 and doc.workflow_state=="For Recon" and doc.has_permission("write")),
            "close":bool(persistent and independent and active and doc.docstatus==0 and doc.workflow_state=="For Recon" and doc.has_permission("submit")),
            "cancel":bool(persistent and manager and audit=="Closed" and doc.docstatus==1 and doc.has_permission("cancel")),
            "amend":bool(persistent and manager and worker and audit=="Cancelled" and doc.docstatus==2 and frappe.has_permission("Stock Reconciliation","create")),
            "persistent_enabled":persistent}

@frappe.whitelist(methods=["POST"])
def start_count(reconciliation,mode,selectors):
    doc=_doc(reconciliation,"Stock User","write")
    selectors=frappe.parse_json(selectors) if isinstance(selectors,str) else selectors
    return lifecycle.start(doc.name,doc.set_warehouse,mode,selectors)

@frappe.whitelist(methods=["POST"])
def preview_close(reconciliation):
    from qcmc_logic import physical_count_close_rehearsal_v2 as closing
    doc=_doc(reconciliation,"Stock Manager","write")
    result=lifecycle.close_preflight(doc.name)
    plan=result["plan"]
    candidate=result.get("multi_voucher_candidate")
    multi_blockers=list(result.get("multi_voucher_candidate_blockers",[]))
    if candidate:
        from qcmc_logic.inventory_balance_v2 import quantity
        for row in candidate["main_items"]:
            deltas=[quantity(v) for v in row["location_deltas"].values()]
            if (row["native_method"]=="Material Issue" and any(v>0 for v in deltas)) or (row["native_method"]=="Material Receipt" and any(v<0 for v in deltas)):
                multi_blockers.append({"item":row["item_code"],"code":"MIXED_DIRECTION_FIFO_ATTRIBUTION_REQUIRED"})
    multi_ready=bool(candidate and not multi_blockers and closing.multi_persistence_enabled() and doc.has_permission("submit"))
    return {"reconciliation":doc.name,"warehouse":doc.set_warehouse,"blockers":result["blockers"],
            "valuation_checks":result.get("valuation_checks",{}),
            "multi_voucher_candidate":candidate,
            "multi_voucher_candidate_blockers":multi_blockers,
            "multi_posting_enabled":multi_ready,
            "multi_plan_digest":baseline._digest(baseline._serialize(candidate)) if multi_ready else None,
            "plan":plan,"plan_digest":baseline._digest(baseline._serialize(plan)) if plan else None,
            "posting_enabled":closing.persistence_enabled()}

@frappe.whitelist(methods=["POST"])
def close_count(reconciliation,plan_digest):
    from qcmc_logic import physical_count_close_rehearsal_v2 as closing
    doc=_doc(reconciliation,"Stock Manager","submit")
    if not isinstance(plan_digest,str) or not re.fullmatch("[0-9a-f]{64}",plan_digest):
        raise ValueError("Valid reviewed close preview digest required")
    return closing.close_local(doc.name,expected_plan_digest=plan_digest)

@frappe.whitelist(methods=["POST"])
def close_multi_count(reconciliation,plan_digest):
    """Explicit separate route; cannot fall back to single-voucher posting."""
    from qcmc_logic import physical_count_close_rehearsal_v2 as closing
    doc=_doc(reconciliation,"Stock Manager","submit")
    if not isinstance(plan_digest,str) or not re.fullmatch("[0-9a-f]{64}",plan_digest):
        raise ValueError("Valid reviewed multi-voucher preview digest required")
    return closing.close_multi_local(doc.name,expected_plan_digest=plan_digest)

@frappe.whitelist(methods=["POST"])
def cancel_count(reconciliation,reason):
    from qcmc_logic import physical_count_cancel_rehearsal_v2 as cancellation
    doc=_doc(reconciliation,"Stock Manager","cancel")
    result=cancellation.cancel_local(doc.name,reason)
    return {"reconciliation":doc.name,"cancelled":True,"replayed":bool(result.get("replayed"))}

@frappe.whitelist(methods=["POST"])
def amend_count(reconciliation):
    from qcmc_logic import physical_count_amendment_v2 as amendment
    doc=_doc(reconciliation,"Stock Manager","read")
    return amendment.create(doc.name)
