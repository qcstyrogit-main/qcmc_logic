"""Install SRF-specific metadata without activating scheduling or guessing regions."""
import json
import frappe
from qcmc_logic.dynamic_reorder_srf import SETTINGS, HISTORY, REGIONS, DEFAULTS, WEEKDAYS
from qcmc_logic.dynamic_reorder_setup import field, check, link


def install():
    install_metadata()
    install_workspace()


def install_metadata():
    """Create SRF link targets before the base installer saves the workspace."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    create_custom_fields({"Warehouse": [
        dict(fieldname="custom_srf_region", label="SRF Region", fieldtype="Select",
             options="\n" + "\n".join(REGIONS), insert_after="custom_is_province",
             description="Explicit regional schedule for provincial FG replenishment. Blank is not scheduled.")
    ]}, update=True)
    config = [
        dict(check("enabled"), label="Enable Regional SRF Scheduling",
             description="Requires Automatic Draft mode and approved, automatic-enabled provincial transfer mappings."),
        dict(check("finalize_requests"), label="Finalize Newly Generated SRFs",
             description="Compatibility setting: Reorder Management now submits newly generated SRFs automatically. Existing drafts are never submitted."),
        dict(field("effective_from_iso"), read_only=1, label="Configuration Effective After (Manila)"),
    ]
    for region in REGIONS:
        prefix = region.lower()
        config.extend([
            dict(field(prefix + "_section", "Section Break"), label=region),
            field(prefix + "_weekday", "Select", "\n".join(WEEKDAYS), DEFAULTS[region], 1),
            dict(field(prefix + "_time", "Time", default="14:00:00", reqd=1),
                 description="Philippine time (Asia/Manila); scheduler checks every 15 minutes.")
        ])
    audit = [
        dict(field("execution_key", reqd=1), unique=1),
        field("region", "Select", "\n".join(REGIONS), reqd=1),
        field("scheduled_date", "Date", reqd=1), field("scheduled_time", "Time"),
        link("calculation", "Reorder Calculation History", 1),
        link("material_request", "Material Request"), field("status"), field("executed_at", "Datetime"),
        field("details", "Long Text")
    ]
    for name, fields, single in ((SETTINGS, config, True), (HISTORY, audit, False)):
        if not frappe.db.exists("DocType", name):
            if not single:
                fields = [dict(f, read_only=1, in_list_view=int(f["fieldname"] in
                    ("region", "scheduled_date", "status", "material_request"))) for f in fields]
            frappe.get_doc(dict(doctype="DocType", name=name, module="QCMC Logics",
                custom=1, issingle=int(single), autoname="" if single else "hash",
                track_changes=1, fields=fields, permissions=[dict(role="System Manager",
                    read=1, write=int(single), create=int(single), delete=0, export=1)])).insert()
            if single:
                # Persist disabled defaults; do not trigger activation.
                defaults = dict(enabled=0, finalize_requests=0)
                for region in REGIONS:
                    defaults[region.lower() + "_weekday"] = DEFAULTS[region]
                    defaults[region.lower() + "_time"] = "14:00:00"
                for key, value in defaults.items():
                    frappe.db.set_single_value(name, key, value)
            frappe.clear_cache(doctype=name)
    legacy = frappe.db.get_value("DocField", {"parent": SETTINGS, "fieldname": "finalize_requests"}, "name")
    if legacy:
        frappe.db.set_value("DocField", legacy, {"hidden":1,"read_only":1,
            "description":"Compatibility only: newly generated SRFs are submitted automatically."}, update_modified=False)
        frappe.clear_cache(doctype=SETTINGS)
    if not frappe.get_meta(HISTORY).get_field("execution_key").unique:
        frappe.throw("SRF audit uniqueness is missing; review metadata")


def install_workspace():
    # Rebuild the shared guided navigation after SRF metadata is available.
    from qcmc_logic.dynamic_reorder_setup import organize_schedule_workspace
    if frappe.db.exists("Workspace", "Reorder Management"):
        organize_schedule_workspace()
