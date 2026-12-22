"""Expose Collection Receipt invoice and Payment Entry links in native Connections."""

from frappe import _


def get_data(data):
    """Show documents already linked through Collection Receipt child rows."""
    internal_links = data.setdefault("internal_links", {})
    internal_links["Sales Invoice"] = ["references", "reference_name"]
    internal_links["Payment Entry"] = ["instruments", "payment_entry"]

    groups = data.setdefault("transactions", [])
    if not any(
        "Sales Invoice" in group.get("items", [])
        or "Payment Entry" in group.get("items", [])
        for group in groups
    ):
        groups.append({
            "label": _("Related Documents"),
            "items": ["Sales Invoice", "Payment Entry"],
        })
    else:
        related = next(
            (group for group in groups if group.get("label") == _("Related Documents")),
            None,
        )
        if related:
            for doctype in ("Sales Invoice", "Payment Entry"):
                if doctype not in related.get("items", []):
                    related.setdefault("items", []).append(doctype)
        else:
            for doctype in ("Sales Invoice", "Payment Entry"):
                if not any(doctype in group.get("items", []) for group in groups):
                    groups.append({"label": _("Related Documents"), "items": [doctype]})
    return data
