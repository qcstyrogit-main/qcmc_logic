"""Additive, audit-only snapshot schema. No inventory history is rewritten."""
import frappe

DOCTYPE = "QCMC Physical Count Baseline"


def execute():
    if not frappe.db.exists("DocType", DOCTYPE):
        fields = [
            ("reservation", "Link", "QCMC Physical Count Reservation", 1),
            ("warehouse", "Link", "Warehouse", 1),
            ("captured_at", "Datetime", None, 1),
            ("captured_by", "Link", "User", 1),
            ("snapshot_json", "Long Text", None, 1),
            ("snapshot_sha256", "Data", None, 1),
        ]
        frappe.get_doc({
            "doctype": "DocType", "name": DOCTYPE, "module": "QCMC Logics",
            "custom": 1, "autoname": "field:reservation", "track_changes": 1,
            "fields": [
                {"fieldname": name, "label": name.replace("_", " ").title(),
                 "fieldtype": kind, "reqd": required, "read_only": 1,
                 **({"options": options} if options else {}),
                 **({"unique": 1} if name == "reservation" else {})}
                for name, kind, options, required in fields
            ],
            "permissions": [{"role": "System Manager", "read": 1}],
        }).insert(ignore_permissions=True)
    expected = {"reservation", "warehouse", "captured_at", "captured_by",
                "snapshot_json", "snapshot_sha256"}
    if not expected.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete baseline schema")
    return {"doctype": DOCTYPE, "schema_ready": True}
