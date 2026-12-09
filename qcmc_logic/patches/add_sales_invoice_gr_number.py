from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
    create_custom_fields({"Sales Invoice": [{
        "fieldname": "custom_gr_number",
        "label": "GR Number",
        "fieldtype": "Data",
        "insert_after": "custom_delivery_number",
        "description": "Customer goods receipt reference printed on the QC Charge Invoice Receipt.",
    }]}, update=True)
