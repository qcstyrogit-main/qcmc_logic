"""Render multiple manufacturing rows on the three Delivery Receipt formats."""
import frappe

FORMATS = ("Delivery Receipt PR", "Delivery Receipt MC", "Deliver Receipt QC")
OLD_ROWS = '''  {% for item in doc.items %}
  <tr{% if not (item.custom_manufacture_date or item.custom_lot_number or item.custom_quantity) %} style="display: none;"{% endif %}>
    <td></td>
    <td></td>
    <td>{{ frappe.utils.formatdate(item.custom_manufacture_date) if item.custom_manufacture_date else '' }}</td>
    <td>
      <span style="display: inline-block; width: 65%;">{{ item.custom_lot_number or '' }}</span>
      <span>{{ item.custom_quantity or '' }}</span>
    </td>
  </tr>
  {% endfor %}'''
NEW_ROWS = '''  {% for item in doc.items %}
    {% set item_details = (doc.custom_manufacturing_details or []) | selectattr('delivery_note_item', 'equalto', item.name) | list %}
    {% if item_details %}
      {% for detail in item_details %}
        {% if detail.lot_no or detail.jo_no %}
  <tr>
    <td></td><td></td>
    <td>{{ frappe.utils.formatdate(detail.mfg_date) if detail.mfg_date else '' }}</td>
    <td><span style="display: inline-block; width: 65%;">{{ detail.lot_no or detail.jo_no }}</span><span>{{ detail.qty if detail.qty is not none else '' }}</span></td>
  </tr>
        {% endif %}
      {% endfor %}
    {% endif %}
  {% endfor %}'''


def execute():
    for name in FORMATS:
        html = frappe.db.get_value("Print Format", name, "html") or ""
        if NEW_ROWS in html:
            continue
        if OLD_ROWS not in html:
            frappe.log_error(f"Expected manufacturing rows not found in {name}", "Delivery Receipt print update skipped")
            continue
        frappe.db.set_value("Print Format", name, "html", html.replace(OLD_ROWS, NEW_ROWS, 1), update_modified=False)
    frappe.clear_cache(doctype="Print Format")
