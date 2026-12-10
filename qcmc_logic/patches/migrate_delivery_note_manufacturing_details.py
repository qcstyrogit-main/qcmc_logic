"""Preserve legacy item manufacturing values before retiring their custom fields."""
import json

import frappe
from frappe.custom.doctype.custom_field.custom_field import delete_custom_fields


LEGACY_FIELDS = (
    "custom_manufacturing_details_section",
    "custom_manufacture_date",
    "custom_lot_number",
    "custom_quantity",
)


def execute():
    # A prior rollout may already have removed metadata. Do not rely on get_doc
    # for legacy values because metadata can hide columns that still hold data.
    if all(frappe.db.has_column("Delivery Note Item", field) for field in LEGACY_FIELDS[1:]):
        rows = frappe.db.sql("""
            SELECT dni.name, dni.parent, dni.idx, dni.item_code, dni.custom_manufacture_date,
                dni.custom_lot_number, dni.custom_quantity, dn.docstatus
            FROM `tabDelivery Note Item` dni
            JOIN `tabDelivery Note` dn ON dn.name = dni.parent
            WHERE (dni.custom_manufacture_date IS NOT NULL
                OR IFNULL(dni.custom_lot_number, '') != ''
                OR dni.custom_quantity IS NOT NULL)
              AND NOT EXISTS (
                  SELECT 1 FROM `tabDelivery Note Manufacturing Detail` detail
                  WHERE detail.parent = dni.parent AND detail.delivery_note_item = dni.name
              )
            ORDER BY dni.parent, dni.idx
        """, as_dict=True)
        for row in rows:
            detail = frappe.get_doc({
                "doctype": "Delivery Note Manufacturing Detail",
                "parent": row.parent,
                "parenttype": "Delivery Note",
                "parentfield": "custom_manufacturing_details",
                "idx": row.idx,
                "docstatus": row.docstatus,
                "delivery_note_item": row.name,
                "item": row.item_code,
                "mfg_date": row.custom_manufacture_date,
                "lot_no": row.custom_lot_number,
                "qty": row.custom_quantity,
            })
            detail.db_insert()
    _repair_field_order()
    if frappe.db.exists("Custom Field", "Delivery Note Item-custom_logistics_reason"):
        frappe.db.set_value("Custom Field", "Delivery Note Item-custom_logistics_reason",
            "insert_after", "batch_no", update_modified=False)
    delete_custom_fields({"Delivery Note Item": list(LEGACY_FIELDS)})
    frappe.clear_cache(doctype="Delivery Note Item")


def _repair_field_order():
    setter = frappe.db.get_value("Property Setter",
        {"doc_type": "Delivery Note Item", "property": "field_order"}, "name")
    if not setter:
        return
    value = frappe.db.get_value("Property Setter", setter, "value")
    try:
        fields = json.loads(value)
    except (TypeError, ValueError):
        return
    fields = [field for field in fields if field not in LEGACY_FIELDS]
    frappe.db.set_value("Property Setter", setter, "value", json.dumps(fields), update_modified=False)
