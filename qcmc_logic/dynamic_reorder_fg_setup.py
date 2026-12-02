"""Retire quarterly controls without deleting historical calculation records."""
import frappe
from qcmc_logic.dynamic_reorder_fg_quarter import SCOPE_FIELD, ENABLE_FIELD, TIME_FIELD, EFFECTIVE_FIELD, AUTO_FIELD


def install():
    schedule_dt = "Reorder Schedule Settings"
    mapping_dt = "Reorder Policy Mapping"
    for field in (ENABLE_FIELD, AUTO_FIELD):
        if frappe.get_meta(schedule_dt).has_field(field):
            frappe.db.set_single_value(schedule_dt, field, 0)
    if frappe.get_meta(mapping_dt).has_field(SCOPE_FIELD):
        for name in frappe.get_all(mapping_dt, filters={SCOPE_FIELD: 1}, pluck="name"):
            frappe.db.set_value(mapping_dt, name, SCOPE_FIELD, 0, update_modified=False)
    for dt, fields in ((schedule_dt, ("custom_fg_quarterly_section", ENABLE_FIELD, TIME_FIELD, EFFECTIVE_FIELD, AUTO_FIELD)),
                       (mapping_dt, (SCOPE_FIELD,))):
        for field in fields:
            name = frappe.db.get_value("Custom Field", {"dt": dt, "fieldname": field}, "name")
            if name:
                frappe.db.set_value("Custom Field", name, {"hidden": 1, "read_only": 1}, update_modified=False)
        frappe.clear_cache(doctype=dt)
    # Existing scheduled job records may survive hook changes until sync_jobs.
    if frappe.db.exists("DocType", "Scheduled Job Type"):
        for job in frappe.get_all("Scheduled Job Type", filters={"method": "qcmc_logic.dynamic_reorder_fg_quarter.scheduled"}, pluck="name"):
            frappe.db.set_value("Scheduled Job Type", job, "stopped", 1, update_modified=False)


def configure_local():
    frappe.throw("Quarterly FG calculations are retired; use Reorder Schedule Settings")
