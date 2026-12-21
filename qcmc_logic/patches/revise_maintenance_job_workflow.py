import frappe

from qcmc_logic.customs.maintenance_job_order import DOCTYPE, SECTION_ROUTES, ensure_maintenance_job_order


def execute():
    ensure_maintenance_job_order()
    # Approved is removed. Preserve the approval gate by returning those jobs to
    # Submitted, so location Maintenance must explicitly activate them.
    for row in frappe.get_all(DOCTYPE, fields=["name", "section", "workflow_state"]):
        route = SECTION_ROUTES.get((row.section or "").strip().upper())
        if not route:
            continue
        target = None
        if row.workflow_state == "Approved":
            target = "Submitted"
        elif row.workflow_state == "Draft" and route[1] == "Submitted":
            target = "Submitted"
        if target:
            frappe.db.set_value(DOCTYPE, row.name, "workflow_state", target)
            frappe.get_doc(DOCTYPE, row.name).add_comment(
                "Workflow", f"Workflow migration: {row.workflow_state} → {target}"
            )
    frappe.clear_cache(doctype=DOCTYPE)
