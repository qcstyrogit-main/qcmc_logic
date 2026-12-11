"""Additive schema for V2 count reservations. No existing stock is rewritten."""
import frappe

DOCTYPE = "QCMC Physical Count Reservation"


def execute():
    if not frappe.db.exists("DocType", DOCTYPE):
        fields = [
            ("reconciliation", "Link", "Stock Reconciliation", 1),
            ("warehouse", "Link", "Warehouse", 1),
            ("count_mode", "Select", "Full Warehouse\nPartial Count", 1),
            ("scope_json", "Long Text", None, 1),
            ("reservation_state", "Select", "Active\nReleased", 1),
            ("reserved_at", "Datetime", None, 1),
            ("reserved_by", "Link", "User", 1),
            ("released_at", "Datetime", None, 0),
            ("released_by", "Link", "User", 0),
            ("release_reason", "Small Text", None, 0),
        ]
        frappe.get_doc({
            "doctype": "DocType", "name": DOCTYPE, "module": "QCMC Logics",
            "custom": 1, "autoname": "field:reconciliation", "track_changes": 1,
            "fields": [
                {"fieldname": name, "label": name.replace("_", " ").title(),
                 "fieldtype": kind, "reqd": required, "read_only": 1,
                 **({"options": options} if options else {}),
                 **({"unique": 1} if name == "reconciliation" else {})}
                for name, kind, options, required in fields
            ],
            "permissions": [{"role": "System Manager", "read": 1}],
        }).insert(ignore_permissions=True)
    expected = {"reconciliation", "warehouse", "count_mode", "scope_json",
                "reservation_state", "reserved_at", "reserved_by", "released_at",
                "released_by", "release_reason"}
    if not expected.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete reservation schema")
    frappe.db.add_index(DOCTYPE, ["warehouse", "reservation_state"],
                        "qcmc_pcount_reservation_wh_state")
    return {"doctype": DOCTYPE, "schema_ready": True}
