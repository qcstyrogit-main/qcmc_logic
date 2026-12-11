"""Additive explicit identity evidence on allocation rows, no legacy change."""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
FIELD="custom_pcv2_identity_json"
def execute():
    create_custom_fields({"Warehouse Allocation Location":[{"fieldname":FIELD,
        "label":"V2 Tracked Identity Evidence","fieldtype":"Long Text","insert_after":"actual_qty",
        "read_only":1,"no_copy":1,"description":"Exact native batch/serial quantities allocated to this row. Reserved for controlled V2 capture."}]},update=True)
    frappe.clear_cache(doctype="Warehouse Allocation Location")
    if not frappe.get_meta("Warehouse Allocation Location").has_field(FIELD):
        raise RuntimeError("Tracked allocation schema unavailable")
    return {"field":FIELD,"schema_ready":True}
