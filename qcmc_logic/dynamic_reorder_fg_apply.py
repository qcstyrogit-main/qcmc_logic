"""Explicit opt-in quarterly application; generic automatic approval stays forbidden."""
import frappe
from qcmc_logic.dynamic_reorder_calculation import number
from qcmc_logic.dynamic_reorder_fg_quarter import METHOD, SCOPE_FIELD, AUTO_FIELD, enabled
from qcmc_logic.dynamic_reorder_batch import BATCH, RESULT, refresh_counts
from qcmc_logic.dynamic_reorder_audit import HISTORY, key, record, apply_one


def candidate_reason(snapshot):
    """Return the reason to keep a row in manual review, or None."""
    policy=snapshot.get("policy_snapshot") or {}
    if snapshot.get("demand_period_method")!=METHOD:
        return "Not a quarterly recommendation"
    if not policy.get("automatic_update_enabled") or policy.get("approval_required"):
        return "Policy requires manual approval"
    if snapshot.get("status")!="Preview" or snapshot.get("reason"):
        return "Calculation requires manual review"
    if not snapshot.get("reorder_row") or snapshot.get("new_reorder_row") or snapshot.get("requires_initial_approval") or snapshot.get("legacy_reorder_rows"):
        return "Existing approved managed reorder row required"
    if snapshot.get("override"):
        return "Item override requires manual review"
    if snapshot.get("unclassified_out") is None or number(snapshot["unclassified_out"])!=0:
        return "Unclassified stock exits require manual review"
    if number(snapshot.get("total_dispatch") or 0)<=0:
        return "Positive quarterly consumption required"
    for field,limit in (("level_change_pct","increase_limit"),("qty_change_pct","increase_limit")):
        value=snapshot.get(field)
        if value is None or number(value)>number(policy.get(limit) or 0) or number(value)<-number(policy.get("decrease_limit") or 0):
            return "Reorder change exceeds policy limits"
    return None


def auto_enabled():
    from frappe.utils import cint
    return bool(enabled() and cint(frappe.db.get_single_value("Reorder Schedule Settings",AUTO_FIELD))
        and cint(frappe.db.get_single_value("Reorder Settings","enabled"))
        and not cint(frappe.db.get_single_value("Reorder Settings","preview_only"))
        and not cint(frappe.db.get_single_value("Reorder Settings","automatic_update_enabled"))
        and not cint(frappe.db.get_single_value("Stock Settings","auto_indent")))


def apply_batch(name):
    """Internal scheduler entry only. Preview and actual application share the batch transaction."""
    from qcmc_logic.dynamic_reorder_clock import business_date
    from frappe.utils import getdate
    counts=dict(applied=0,review=0,blocked=0)
    if not auto_enabled():
        return dict(counts,status="Disabled")
    if frappe.session.user!="Administrator" or getattr(frappe.local,"request",None):
        frappe.throw("Quarterly application requires scheduler Administrator context",frappe.PermissionError)
    batch=frappe.get_doc(BATCH,name,for_update=True)
    day=getdate(batch.calculation_date)
    if (batch.trigger_type!="FG Quarterly" or day!=business_date() or day.day!=7 or day.month not in (1,4,7,10)
        or name!=key("fg-quarter-v1",str(day),batch.mapping)
        or not frappe.db.get_value("Reorder Policy Mapping",batch.mapping,SCOPE_FIELD)
        or frappe.parse_json(batch.parameters or "{}").get("period_method")!=METHOD):
        frappe.throw("Not the current scheduled quarterly batch")
    for row_id in frappe.get_all(RESULT,filters={"batch":name,"status":"Pending Approval"},pluck="name",order_by="item_code asc"):
        if not auto_enabled():
            break
        row=frappe.get_doc(RESULT,row_id,for_update=True)
        if row.batch!=name or row.status!="Pending Approval":
            continue
        snapshot=frappe.parse_json(row.snapshot)
        if snapshot.get("item_code")!=row.item_code or snapshot.get("mapping")!=batch.mapping or snapshot.get("company")!=batch.company:
            frappe.throw("Quarterly batch scope mismatch")
        reason=candidate_reason(snapshot)
        if reason:
            counts["review"]+=1
            continue
        frappe.db.savepoint("fg_quarter_apply_item")
        try:
            history=record(snapshot,name,day)
            # Reuse the original guarded application (no general auto-apply bypass).
            apply_one(history)
            applied=frappe.get_doc(HISTORY,history)
            details=frappe.parse_json(applied.details)
            details["application_mode"]="FG Quarterly Automatic"
            frappe.db.set_value(HISTORY,history,"details",frappe.as_json(details))
            frappe.db.set_value(RESULT,row_id,dict(status="Approved",approval_history=history))
            counts["applied"]+=1
        except frappe.ValidationError as exc:
            frappe.db.rollback(save_point="fg_quarter_apply_item")
            frappe.clear_messages()
            frappe.db.set_value(RESULT,row_id,"reason","Automatic application blocked: "+str(exc)[:600])
            counts["blocked"]+=1
    refresh_counts(name)
    return dict(counts,status="Completed")
