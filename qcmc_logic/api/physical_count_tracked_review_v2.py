"""Authenticated diagnostic tracked count review endpoints for Desk."""
import frappe
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_review_v2 as service

@frappe.whitelist()
def available():
    return bool(journal.enabled() and "Stock Manager" in frappe.get_roles())

@frappe.whitelist(methods=["POST"])
def sessions(item,warehouse):
    actor=journal._access(warehouse,"Stock Manager")
    return frappe.get_all(journal.SESSION,filters={"item":item,"warehouse":warehouse,"capture_state":"Finalized","actor":["!=",actor]},
        fields=["name","actor","sealed_at"],order_by="sealed_at desc",limit_page_length=100)

@frappe.whitelist(methods=["POST"])
def review(session_id,warehouse):
    return service.review(session_id,warehouse)

@frappe.whitelist(methods=["POST"])
def correct(session_id,warehouse,record_id,expected_digest,changes,reason):
    return service.correct(session_id,warehouse,record_id,expected_digest,frappe.parse_json(changes) if isinstance(changes,str) else changes,reason)

@frappe.whitelist(methods=["POST"])
def decide(session_id,warehouse,record_id,expected_digest,decision,reason):
    return service.decide(session_id,warehouse,record_id,expected_digest,decision,reason)

@frappe.whitelist(methods=["POST"])
def investigate_unknown_identities(session_id,warehouse):
    from qcmc_logic.physical_count_identity_investigation_v2 import investigate
    return investigate(session_id,warehouse)

@frappe.whitelist(methods=["POST"])
def decide_unknown_identity(session_id,warehouse,record_id,observation_id,expected_evidence_sha256,decision,reason,proposed_rate=None,source_reference=None):
    from qcmc_logic.physical_count_identity_investigation_v2 import decide
    return decide(session_id,warehouse,record_id,observation_id,expected_evidence_sha256,decision,reason,proposed_rate=proposed_rate,source_reference=source_reference)

@frappe.whitelist(methods=["POST"])
def approve_excess(session_id,warehouse,record_id,expected_digest,batch,rate,reason,expense_account,cost_center):
    from qcmc_logic.physical_count_tracked_excess_v2 import approve
    return approve(session_id,warehouse,record_id,expected_digest,batch,rate,reason,expense_account,cost_center)
