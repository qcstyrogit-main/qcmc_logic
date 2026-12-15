"""Authenticated Desk endpoints; no posting or resolution application."""
import frappe
from qcmc_logic import physical_count_discrepancy_approval_v2 as service

@frappe.whitelist(methods=["POST"])
def preview(reconciliation,item,changes):
    return service.preview(reconciliation,item,frappe.parse_json(changes) if isinstance(changes,str) else changes)

@frappe.whitelist(methods=["POST"])
def record(reconciliation,item,proposal_id,changes,preview_digest):
    return service.record(reconciliation,item,proposal_id,
        frappe.parse_json(changes) if isinstance(changes,str) else changes,preview_digest)

@frappe.whitelist(methods=["POST"])
def decide(reconciliation,item,proposal_id,decision,reason):
    return service.decide(reconciliation,item,proposal_id,decision,reason)

@frappe.whitelist()
def status(reconciliation,item):
    return service.status(reconciliation,item)
