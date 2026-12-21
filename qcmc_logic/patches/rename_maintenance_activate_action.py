import frappe

from qcmc_logic.customs.maintenance_job_order import DOCTYPE, WORKFLOW_NAME


def execute():
    if not frappe.db.exists("Workflow", WORKFLOW_NAME):
        return
    if not frappe.db.exists("Workflow Action Master", "Tag as Active"):
        frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": "Tag as Active"}).insert(ignore_permissions=True)
    workflow = frappe.get_doc("Workflow", WORKFLOW_NAME)
    changed = False
    for transition in workflow.transitions:
        if transition.state == "Submitted" and transition.next_state == "Active" and transition.action == "Activate":
            transition.action = "Tag as Active"
            changed = True
    if changed:
        workflow.save(ignore_permissions=True)
    frappe.clear_cache(doctype=DOCTYPE)
