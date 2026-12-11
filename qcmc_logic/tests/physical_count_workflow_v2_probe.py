"""Local workflow configuration probe; no writes."""
import frappe

def run():
    if frappe.local.site != "erp.qcstyro.local":
        raise RuntimeError("Local only")
    workflows=frappe.get_all("Workflow",filters={"document_type":"Stock Reconciliation","is_active":1},pluck="name")
    return [{"name":name,"states":[{"state":r.state,"role":r.allow_edit,"docstatus":r.doc_status} for r in frappe.get_doc("Workflow",name).states],
             "transitions":[{"state":r.state,"next_state":r.next_state,"action":r.action,"role":r.allowed} for r in frappe.get_doc("Workflow",name).transitions]} for name in workflows]
