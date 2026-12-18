"""Expose existing Warehouse Transfer item references in native Connections."""
from frappe import _


def get_data(data):
    data.setdefault("non_standard_fieldnames", {})["Warehouse Transfer"] = "material_request"
    groups = data.setdefault("transactions", [])
    if not any("Warehouse Transfer" in group.get("items", []) for group in groups):
        groups.append({"label": _("Stock"), "items": ["Warehouse Transfer"]})
    return data
