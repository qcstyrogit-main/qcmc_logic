"""Independent acquisition attestation for isolated unknown identity receipts.
Comparable receipt cost is not acquisition proof. External source verification
is attested by a separate reviewer; this module does not authorize posting.
"""
import frappe
from qcmc_logic import physical_count_identity_investigation_v2 as investigation
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
from qcmc_logic.physical_count_unknown_receipt_rehearsal_v2 import _absent,_reference
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.patches.add_physical_count_v2_identity_acquisition import DOCTYPE

def candidate(session_id,warehouse,observation_id,decision_id,expense_account,cost_center,acquisition_reference,acquisition_explanation):
    actor,s=investigation._manager(session_id,warehouse)
    _scope(s)
    if not frappe.db.exists("DocType",DOCTYPE) or s.capture_state!="Open":raise ValueError("Open quarantined count and acquisition schema required")
    base=journal._base(s);journal.verify_current(base)
    events=journal._events(s)
    counted=journal.replay(base,events,active_locations=journal._locations(warehouse))
    if counted["missing_count"] or any(quantity(r["variance"]) for r in counted["details"]):raise ValueError("Complete unchanged known count required")
    obs,dec,latest=investigation._status(s)
    p=next((r for r in obs if r["record_id"]==journal._uuid(observation_id)),None)
    if not p:raise ValueError("Unknown observation")
    d=latest.get(p["record_id"])
    if not d or d["record_id"]!=journal._uuid(decision_id) or d["decision"]!="Potential excess":raise ValueError("Latest potential excess decision required")
    if d["reviewer"]==actor:raise frappe.PermissionError("Independent acquisition approver distinct from investigator required")
    for row in obs:
        decision=latest.get(row["record_id"])
        if not decision or row!=p and decision["decision"]!="Erroneous observation":raise ValueError("Other unresolved identity observations")
        if _digest(_serialize(investigation.evidence(row)))!=decision["evidence_sha256"]:raise ValueError("Identity investigation evidence changed")
    if investigation.evidence(p)["status"]!="Unregistered identity" or bool(p["batch"])==bool(p["serial"]):raise ValueError("Only genuinely new batch-only or serial-only identity supported")
    _absent(p)
    company=frappe.db.get_value("Warehouse",warehouse,"company")
    if not frappe.db.exists("Account",{"name":expense_account,"company":company,"is_group":0,"root_type":"Expense","disabled":0}) or not frappe.db.exists("Cost Center",{"name":cost_center,"company":company,"is_group":0,"disabled":0}):raise ValueError("Valid adjustment account and cost center required")
    rate=_reference(p,d,company)
    ref=review._reason(acquisition_reference)
    if ref==d["source_reference"]:raise ValueError("Separate acquisition evidence reference required")
    explanation=review._reason(acquisition_explanation)
    from qcmc_logic.physical_count_tracked_valuation_v2 import inspect
    valuation=inspect(s.item,warehouse)
    cost=frappe.get_doc("Stock Ledger Entry",d["source_reference"])
    cost_evidence={"ledger":cost.name,"voucher":cost.voucher_no,"bundle":cost.serial_and_batch_bundle,"qty":str(quantity(cost.actual_qty)),"value":str(quantity(cost.stock_value_difference))}
    payload={"session_id":s.name,"reviewer":actor,"observation_id":p["record_id"],"decision_id":d["record_id"],"item":s.item,"warehouse":warehouse,
        "baseline_sha256":s.baseline_sha256,"events_sha256":_digest(_serialize(events)),"investigation_sha256":_digest(_serialize({"observations":obs,"decisions":dec})),
        "valuation_sha256":valuation["evidence_sha256"],"cost_evidence":cost_evidence,"rate":str(rate),"qty":p["qty"],
        "batch":p["batch"],"serial":p["serial"],"location":p["location"],"expense_account":expense_account,"cost_center":cost_center,
        "acquisition_reference":ref,"acquisition_explanation":explanation,"evidence_verification":"Independent external-document attestation only","posting_authorized":False}
    return s,payload

def approve(session_id,warehouse,record_id,observation_id,decision_id,expense_account,cost_center,acquisition_reference,acquisition_explanation):
    s,p=candidate(session_id,warehouse,observation_id,decision_id,expense_account,cost_center,acquisition_reference,acquisition_explanation)
    p["record_id"]=journal._uuid(record_id)
    rows=review._records(DOCTYPE,s)
    replayed=review._retry(rows,p)
    if not replayed:review._store(DOCTYPE,s,p,rows)
    return {"record_id":p["record_id"],"approval_sha256":_digest(_serialize(p)),"replayed":replayed,"posting_authorized":False}

def approved(session_id,warehouse,record_id):
    actor,s=investigation._manager(session_id,warehouse)
    rows=review._records(DOCTYPE,s)
    if not rows or rows[-1]["record_id"]!=journal._uuid(record_id):raise ValueError("Latest acquisition approval required")
    p=rows[-1]
    _,current=candidate(session_id,warehouse,p["observation_id"],p["decision_id"],p["expense_account"],p["cost_center"],p["acquisition_reference"],p["acquisition_explanation"])
    if {**current,"record_id":p["record_id"]}!=p:raise ValueError("Acquisition approval stale")
    return p

def rehearse_approved(session_id,warehouse,record_id,*,fail_after=None):
    p=approved(session_id,warehouse,record_id)
    from qcmc_logic.physical_count_unknown_receipt_rehearsal_v2 import rehearse
    return rehearse(session_id,warehouse,p["observation_id"],p["decision_id"],p["expense_account"],p["cost_center"],fail_after=fail_after,acquisition_approval=p)
