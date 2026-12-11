"""Install Legacy EDI references on Stock Entry without replacing existing data."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


DOCTYPE = "Stock Entry"
LEGACY_JO = "custom_legacy_jo"
LEGACY_PC_FORM = "custom_legacy_pc_form"


def execute():
    create_custom_fields(
        {
            DOCTYPE: [
                {
                    "fieldname": LEGACY_PC_FORM,
                    "label": "Legacy PC Form",
                    "fieldtype": "Data",
                    "insert_after": "stock_entry_type",
                    "depends_on": "eval:doc.stock_entry_type == 'Manufacture'",
                    "reqd": 0,
                    "hidden": 0,
                    "read_only": 0,
                    "allow_on_submit": 0,
                },
                {
                    "fieldname": LEGACY_JO,
                    "label": "Legacy JO",
                    "fieldtype": "Data",
                    "insert_after": LEGACY_PC_FORM,
                    "depends_on": (
                        "eval:doc.stock_entry_type == 'Material Transfer for Manufacture'"
                        " || doc.stock_entry_type == 'Material Receipt'"
                        " || doc.stock_entry_type == 'Manufacture'"
                    ),
                    "reqd": 0,
                    "hidden": 0,
                    "read_only": 0,
                    "allow_on_submit": 0,
                },
            ],
        },
        update=True,
    )
    frappe.clear_cache(doctype=DOCTYPE)
