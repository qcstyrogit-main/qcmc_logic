"""Keep the Stock Entry header references in PC-first order and retire the unused header dimension."""
import frappe

def execute():
    from qcmc_logic.patches.add_stock_entry_legacy_reference_fields import execute as ensure_fields
    ensure_fields()
    dt = "Stock Entry"
    retired = "custom_inventory_dimension"
    # Preserve historical database values; remove only the header metadata.
    for name in frappe.get_all("Custom Field", filters={"dt": dt, "insert_after": retired}, pluck="name"):
        frappe.db.set_value("Custom Field", name, "insert_after", "custom_legacy_jo")
    for name in frappe.get_all("Property Setter", filters={"doc_type": dt, "field_name": retired}, pluck="name"):
        frappe.delete_doc("Property Setter", name, ignore_permissions=True)
    for name in frappe.get_all("Custom Field", filters={"dt": dt, "fieldname": retired}, pluck="name"):
        frappe.delete_doc("Custom Field", name, ignore_permissions=True)
    frappe.clear_cache(doctype=dt)
