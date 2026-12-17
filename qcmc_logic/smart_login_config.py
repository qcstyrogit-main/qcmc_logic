"""Smart Login feature policy. Opt in per site; no hostname assumptions."""
import frappe


def smart_login_enabled():
    value = frappe.conf.get("enable_smart_login", 0)
    return value is True or str(value).strip().lower() in ("1", "true")
