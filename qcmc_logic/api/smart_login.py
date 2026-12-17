"""Return only the authenticated user's own saved-profile metadata."""
import frappe


@frappe.whitelist(methods=["GET"])
def current_profile():
    if frappe.local.site != "erp.qcstyro.local":
        frappe.throw("Not available", frappe.PermissionError)
    user = frappe.session.user
    if not user or user == "Guest":
        frappe.throw("Sign in required", frappe.PermissionError)
    row = frappe.db.get_value(
        "User", user, ["name", "full_name", "user_image", "email", "username", "enabled"], as_dict=True
    )
    if not row or not row.enabled:
        frappe.throw("Sign in required", frappe.PermissionError)
    # Prefer actual identity fields over a full_name that is merely the login ID.
    name = (row.full_name or "").strip()
    if not name or name.casefold() == row.name.casefold() or "@" in name:
        parts = frappe.db.get_value("User", user, ["first_name", "last_name"], as_dict=True) or {}
        candidate = " ".join(
            part.strip() for part in (parts.get("first_name"), parts.get("last_name"))
            if part and "@" not in part
        ).strip()
        if candidate and candidate.casefold() != row.name.casefold():
            name = candidate
        elif frappe.db.exists("DocType", "Employee"):
            employees = frappe.get_all(
                "Employee", filters={"user_id": user, "status": "Active"},
                fields=["employee_name"], limit_page_length=2,
            )
            if len(employees) == 1 and employees[0].employee_name:
                name = employees[0].employee_name.strip()
    return {
        "id": row.name,
        "name": name or row.name,
        "image": row.user_image or "",
        "aliases": [row.name, row.email, row.username],
    }
