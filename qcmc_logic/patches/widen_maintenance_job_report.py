import frappe

from qcmc_logic.customs.maintenance_job_order import DOCTYPE, ensure_job_report_layout


def execute():
    if not frappe.db.exists("DocType", DOCTYPE):
        return
    doctype = frappe.get_doc("DocType", DOCTYPE)
    if ensure_job_report_layout(doctype):
        doctype.save(ignore_permissions=True)
    frappe.clear_cache(doctype=DOCTYPE)
