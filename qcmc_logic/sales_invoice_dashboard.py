"""Expose Collection Receipts through their existing invoice reference rows."""
from frappe import _


def get_data(data):
    data.setdefault("non_standard_fieldnames", {})["Collection Receipt"] = "reference_name"
    groups = data.setdefault("transactions", [])
    if not any("Collection Receipt" in group.get("items", []) for group in groups):
        payment = next((group for group in groups if "Payment Entry" in group.get("items", [])), None)
        if payment is None:
            groups.append({"label": _("Payment"), "items": ["Collection Receipt"]})
        else:
            payment["items"].insert(payment["items"].index("Payment Entry"), "Collection Receipt")
    return data
