from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
    create_custom_fields({"Selling Settings": [{
        "fieldname": "custom_delivery_planning_so_cutoff_date",
        "label": "Delivery Planning Sales Order Cutoff Date",
        "fieldtype": "Date",
        "insert_after": "custom_delivery_note_item_threshold",
        "description": "Only Sales Orders created on or after this date appear in the Sales Order Delivery Scheduling Workbench.",
        "default": "2026-12-01",
    }]}, update=True)
