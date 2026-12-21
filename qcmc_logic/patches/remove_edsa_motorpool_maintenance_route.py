import frappe

from qcmc_logic.customs.maintenance_job_order import ensure_maintenance_job_order


def execute():
    ensure_maintenance_job_order()
    # Retire only the role introduced for the subsequently cancelled EDSA route.
    # Native link checks protect any unexpected user/profile assignments.
    if frappe.db.exists("Role", "Maintenance - EDSA"):
        frappe.delete_doc("Role", "Maintenance - EDSA", ignore_permissions=True)
    frappe.clear_cache()
