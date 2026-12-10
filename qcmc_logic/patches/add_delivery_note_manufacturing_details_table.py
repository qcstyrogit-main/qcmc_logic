import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields({"Delivery Note": [{
		"fieldname": "custom_manufacturing_details",
		"label": "Manufacturing Details",
		"fieldtype": "Table",
		"options": "Delivery Note Manufacturing Detail",
		"insert_after": "items",
		"hidden": 1,
	}]}, update=True)
	frappe.clear_cache(doctype="Delivery Note")
