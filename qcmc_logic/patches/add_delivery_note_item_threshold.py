from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
    create_custom_fields({"Selling Settings": [{
        "fieldname": "custom_delivery_note_item_threshold",
        "label": "Delivery Note Item Threshold",
        "fieldtype": "Int",
        "insert_after": "maintain_same_sales_rate",
        "description": "Suggest splitting a draft Delivery Note when its item count exceeds this number. Zero disables the suggestion.",
        "default": "0",
    }]}, update=True)
