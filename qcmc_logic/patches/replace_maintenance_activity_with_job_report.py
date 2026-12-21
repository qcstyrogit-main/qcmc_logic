import frappe

from qcmc_logic.customs.maintenance_job_order import DOCTYPE, JOB_REPORT_DOCTYPE, ensure_maintenance_job_order


def execute():
    legacy = []
    if frappe.db.exists("DocType", "Maintenance Job Activity"):
        legacy = frappe.get_all(
            "Maintenance Job Activity", filters={"parenttype": DOCTYPE, "parentfield": "activity_log"},
            fields=["name", "parent", "idx", "activity", "logged_by", "logged_on", "creation", "owner", "docstatus"],
        )
    ensure_maintenance_job_order()
    for row in legacy:
        name = "mjo-activity-" + row.name
        if frappe.db.exists(JOB_REPORT_DOCTYPE, name):
            continue
        # Do not invent repair dates or an attending technician from an audit log.
        # Keep original rows archived; dates/attendee can be completed while Active.
        report = frappe.get_doc({
            "doctype": JOB_REPORT_DOCTYPE, "name": name, "parent": row.parent,
            "parenttype": DOCTYPE, "parentfield": "job_report", "idx": row.idx,
            "action_taken": row.activity,
            "remarks": f"Migrated Activity Log. Encoded by {row.logged_by or row.owner or ''} on {row.logged_on or row.creation or ''}. Repair dates and attendee were not recorded.",
            "owner": row.owner, "creation": row.creation, "docstatus": row.docstatus,
        })
        report.db_insert()
    frappe.clear_cache()
