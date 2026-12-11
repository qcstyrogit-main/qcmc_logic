"""Authenticated Desk adapter for tracked count lifecycle.
Read/preview is separate from the opt-in mutation routes. All posting services
revalidate their evidence under the warehouse lock; no client-supplied plan.
"""
import frappe
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic import physical_count_tracked_persistent_v2 as persistent
from qcmc_logic import physical_count_tracked_publication_v2 as pub
from qcmc_logic import physical_count_tracked_operational_v2 as op
from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
from qcmc_logic import physical_count_unknown_persistent_v2 as unknown
from qcmc_logic import physical_count_identity_acquisition_v2 as acquisition
from qcmc_logic import physical_count_identity_investigation_v2 as investigation
from qcmc_logic.physical_count_baseline_v2 import _digest,_serialize
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic import physical_count_tracked_zero_close_v2 as zero

def enabled():
    return journal.enabled() and frappe.conf.get("qcmc_physical_count_v2_tracked_desk") in (True,1)

def posting_enabled():
    return enabled() and persistent.enabled() and frappe.conf.get("qcmc_physical_count_v2_tracked_desk_posting") in (True,1)

def _manager(warehouse,session_id=None):
    if not enabled():raise frappe.PermissionError("Tracked Desk disabled")
    actor=journal._access(warehouse,"Stock Manager")
    if session_id is None:return actor
    s=journal._row(session_id,warehouse)
    if s.actor==actor:raise frappe.PermissionError("Independent tracked count manager required")
    if not frappe.has_permission("Item",ptype="read",doc=s.item):raise frappe.PermissionError("Item read permission required")
    return actor,s

def _permission(route,cancel=False):
    docs={"shortage":["Stock Entry","Pick List"],"receipt":["Stock Entry","Storage Allocation"],"redistribution":["Stock Entry","Location Transfer"],
        "mixed":["Stock Entry","Pick List","Storage Allocation","Location Transfer"],"unknown":["Stock Entry","Storage Allocation"],"zero":[]}
    return all(frappe.has_permission(dt,ptype=p) for dt in docs[route] for p in (("cancel",) if cancel else ("create","submit")))

def _identity_create_permission(approval):
    batch,serial=approval.get("batch"),approval.get("serial")
    if bool(batch)==bool(serial):return False
    return bool(frappe.has_permission("Batch" if batch else "Serial No",ptype="create"))

@frappe.whitelist()
def available():
    return bool(enabled() and "Stock Manager" in frappe.get_roles())

@frappe.whitelist(methods=["POST"])
def sessions(item,warehouse):
    actor=_manager(warehouse)
    if not frappe.has_permission("Item",ptype="read",doc=item):raise frappe.PermissionError("Item read permission required")
    return frappe.get_all(journal.SESSION,filters={"item":item,"warehouse":warehouse,"actor":["!=",actor]},
        fields=["name","actor","capture_state","opened_at","sealed_at"],order_by="opened_at desc",limit_page_length=100)

@frappe.whitelist(methods=["POST"])
def detail(session_id,warehouse):
    actor,s=_manager(warehouse,session_id)
    r=frappe.db.get_value(reserved.DOCTYPE,s.name,"reservation_state") if reserved.available_schema() else None
    out={"session_id":s.name,"item":s.item,"warehouse":warehouse,"counter":s.actor,"capture_state":s.capture_state,"reservation_state":r,"posting_enabled":posting_enabled(),"route":None,"blockers":[],"can_close":False,"can_cancel":False}
    if zero.exists(s.name):
        result=zero.read(s);audit=result["audit"]
        checkpoint={"warehouse_qty":audit["warehouse_qty"],"stock_value":audit["stock_value"]}
        out.update(route="zero",publication=result,before=checkpoint,after=checkpoint,latest_generation=None,operational_state="No stock movement",can_cancel=bool(result["state"]=="Closed" and posting_enabled() and zero.enabled()))
        return out
    if pub.schema_ready() and frappe.db.exists(pub.PUBLICATION,s.name):
        p,sha=pub._load(pub.PUBLICATION,s.name);persistent.assert_released(s,p,sha)
        chain=op.generation_chain(s.item,warehouse)
        state=op.read(s.item,warehouse)
        cancelled=bool(frappe.db.exists(pub.RESTORATION,s.name))
        route="unknown" if p.get("acquisition_sha256") else p["kind"]
        result=persistent._result(p,sha,"Cancelled" if cancelled else "Closed",False)
        out.update(route=route,publication=result,before=p["before"],after=p["after"],latest_generation=bool(chain and chain[-1][0]["session_id"]==s.name),operational_state=state["publication_state"])
        if not cancelled and posting_enabled() and _permission(route,True):
            try:persistent._dependencies(s,p)
            except ValueError as exc:out["blockers"].append(str(exc))
            else:out["can_cancel"]=True
        return out
    events=journal._events(s);base=journal._base(s)
    if s.capture_state=="Abandoned":return out
    if s.capture_state=="Open":
        current=journal.replay(base,events,active_locations=journal._locations(warehouse))
        out["progress"]={"event_count":len(events),"missing_count":current["missing_count"]}
        out["investigation"]=investigation.investigate(session_id,warehouse)
        rows=review._records(acquisition.DOCTYPE,s) if frappe.db.exists("DocType",acquisition.DOCTYPE) else []
        if rows:
            a=rows[-1];out["acquisition"]=a;out["acquisition_sha256"]=_digest(_serialize(a))
            out["route"]="unknown"
            try:
                p=acquisition.approved(session_id,warehouse,a["record_id"])
                body=_serialize(unknown._manifest(s,events,p))
                if s.manifest_json!=body or s.manifest_sha256!=_digest(body):raise ValueError("Counter acknowledgement required")
            except (ValueError,frappe.PermissionError) as exc:out["blockers"].append(str(exc))
            else:
                if not _identity_create_permission(a):
                    out["blockers"].append("Native Batch or Serial No creation permission required")
                try:persistent._pending_repost(s,"closing")
                except ValueError as exc:out["blockers"].append(str(exc))
                out["can_close"]=bool(posting_enabled() and unknown.enabled() and _permission("unknown") and not out["blockers"])
        return out
    r=review.review(session_id,warehouse);out["review"]=r
    plan=r["plan"];legs=plan["identity_adjustments"]
    kinds=[k for k in ("shortages","excesses","transfers") if legs[k]]
    route="mixed" if len(kinds)>1 else {"shortages":"shortage","excesses":"receipt","transfers":"redistribution"}.get(kinds[0]) if kinds else "zero"
    out["route"]=route
    if r["review_status"]!="Reviewed" or not r["baseline_current"]:out["blockers"].append("Current independently reviewed plan required")
    if out["reservation_state"]!="Active":out["blockers"].append("Active operational reservation required")
    if route=="zero":
        if not zero.schema_ready():out["blockers"].append("Zero closing audit schema required")
        try:zero.validate_review(r)
        except ValueError as exc:
            if str(exc) not in out["blockers"]:out["blockers"].append(str(exc))
    if not plan["valuation_preview"].get("evidence_sha256"):out["blockers"].append("Verified native valuation required")
    if frappe.db.get_value("Item",s.item,"valuation_method")!="FIFO":out["blockers"].append("Verified native FIFO required")
    if sum(len(legs[k]) for k in kinds)>100:out["blockers"].append("Native voucher limit exceeded")
    if route=="receipt" and (len(legs["excesses"])!=1 or any(x["serial"] or not x["batch"] for x in legs["excesses"])):out["blockers"].append("One existing batch excess at one location required")
    if route=="shortage" and any(sum(1 for x in legs["shortages"] if (x["batch"],x["serial"])==(z["batch"],z["serial"]))!=1 for z in legs["shortages"]):out["blockers"].append("One shortage location per identity required")
    if route in ("receipt","mixed"):
        from qcmc_logic.physical_count_tracked_excess_v2 import DOCTYPE
        approvals=review._records(DOCTYPE,s)
        if not approvals:out["blockers"].append("Exact valuation approval required")
        else:
            a=approvals[-1];out["approval"]=a
            try:
                if route=="receipt":
                    from qcmc_logic.physical_count_tracked_excess_v2 import approved
                else:
                    from qcmc_logic.physical_count_tracked_mixed_v2 import approved
                approved(session_id,warehouse,a["record_id"],r["plan_digest"])
            except (ValueError,frappe.PermissionError) as exc:out["blockers"].append(str(exc))
    if legs["transfers"]:
        from qcmc_logic.physical_count_tracked_redistribution_v2 import active_employee
        from qcmc_logic.api.warehouse_workflow import WorkflowError
        try:active_employee(actor)
        except WorkflowError:
            out["blockers"].append("An active Employee must be linked to the closing manager for Storage Location redistribution")
    if route and not _permission(route):out["blockers"].append("Native document creation and submission permission required")
    try:persistent._pending_repost(s,"closing")
    except ValueError as exc:out["blockers"].append(str(exc))
    out["can_close"]=bool(route and posting_enabled() and not out["blockers"] and _permission(route))
    return out

@frappe.whitelist(methods=["POST"])
def approve_acquisition(session_id,warehouse,record_id,observation_id,decision_id,expense_account,cost_center,acquisition_reference,acquisition_explanation):
    _manager(warehouse,session_id)
    return acquisition.approve(session_id,warehouse,record_id,observation_id,decision_id,expense_account,cost_center,acquisition_reference,acquisition_explanation)

@frappe.whitelist(methods=["POST"])
def approve_mixed(session_id,warehouse,record_id,expected_digest,expense_account,cost_center,rates,reason):
    _manager(warehouse,session_id)
    from qcmc_logic.physical_count_tracked_mixed_v2 import approve
    return approve(session_id,warehouse,record_id,expected_digest,expense_account,cost_center,frappe.parse_json(rates) if isinstance(rates,str) else rates,reason)

@frappe.whitelist(methods=["POST"])
def close(session_id,warehouse,route,expected_digest,approval_id=None,expense_account=None,cost_center=None,confirm=False):
    if not posting_enabled() or confirm not in (True,1,"1"):raise frappe.PermissionError("Explicit tracked posting authorization required")
    _manager(warehouse,session_id)
    if route not in ("shortage","receipt","redistribution","mixed","unknown","zero") or not _permission(route):raise frappe.PermissionError("Native document creation and submission permission required")
    if route=="shortage":
        company=frappe.db.get_value("Warehouse",warehouse,"company")
        if not frappe.db.exists("Account",{"name":expense_account,"company":company,"root_type":"Expense","is_group":0,"disabled":0}) or not frappe.db.exists("Cost Center",{"name":cost_center,"company":company,"is_group":0,"disabled":0}):raise ValueError("Active expense account and cost center required")
        return persistent.close_local(session_id,warehouse,expected_digest,expense_account,cost_center)
    if route=="zero":return zero.close(session_id,warehouse,expected_digest)
    if route=="receipt":return persistent.close_excess_local(session_id,warehouse,approval_id,expected_digest)
    if route=="redistribution":return persistent.close_redistribution_local(session_id,warehouse,expected_digest)
    if route=="mixed":return persistent.close_mixed_local(session_id,warehouse,approval_id,expected_digest)
    # Exact historical retries do not create another master. Check the
    # independent approval for a new posting before entering native action.
    s=journal._row(session_id,warehouse)
    if not pub.checked_exists(pub.PUBLICATION,s.name):
        records=review._records(acquisition.DOCTYPE,s)
        if not records or not _identity_create_permission(records[-1]):
            raise frappe.PermissionError("Native Batch or Serial No creation permission required")
    return unknown.close_local(session_id,warehouse,approval_id,expected_digest)

@frappe.whitelist(methods=["POST"])
def cancel(session_id,warehouse,publication_sha256,reason,confirm=False):
    if not posting_enabled() or confirm not in (True,1,"1"):raise frappe.PermissionError("Explicit cancellation authorization required")
    actor,s=_manager(warehouse,session_id)
    if zero.exists(s.name):return zero.cancel(session_id,warehouse,publication_sha256,reason)
    p,sha=pub._load(pub.PUBLICATION,s.name)
    route="unknown" if p.get("acquisition_sha256") else p["kind"]
    if not _permission(route,True):raise frappe.PermissionError("Native cancellation permission required")
    return persistent.cancel_local(session_id,warehouse,publication_sha256,reason)
