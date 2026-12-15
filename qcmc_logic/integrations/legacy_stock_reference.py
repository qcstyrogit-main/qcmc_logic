"""Read-only Stock Entry reference lookups; separate from the legacy JO importer."""
import json
import re
import subprocess
import sys
from pathlib import Path
import frappe

TYPES = ("Material Transfer for Manufacture", "Material Receipt", "Manufacture")
COMPANIES = {"QC Styropackaging Corporation": "QC", "Multiplast Corporation": "MC"}
from .legacy_sql_provider import JO_SQL

def route(entry_type, kinds):
    kinds = set(kinds)
    if entry_type not in TYPES:
        raise ValueError("Unsupported Stock Entry type")
    if entry_type == "Manufacture":
        if kinds == {"FG"}:
            return ("FG",)
        if kinds == {"RMFS"}:
            return ("ROLL",)
        raise ValueError("Select an unambiguous FG or RMFS target warehouse")
    if "FG" in kinds and len(kinds) > 1:
        raise ValueError("Mixed FG and non-FG source warehouses are not supported")
    return ("FG",) if kinds == {"FG"} else ("FG", "ROLL")

def classify(warehouse_type, warehouse_name):
    if warehouse_type == "Finished Goods":
        return "FG"
    if warehouse_type == "RMFS":
        return "RMFS"
    if not warehouse_type:
        prefix = (warehouse_name or "").split(" - ", 1)[0].strip().upper()
        if prefix in ("FG", "RMFS"):
            return prefix
    return "OTHER"

def context(company, entry_type, warehouses):
    if frappe.session.user == "Guest" or not frappe.has_permission("Stock Entry", "create"):
        frappe.throw("Stock Entry creation permission required", frappe.PermissionError)
    if company not in COMPANIES or not frappe.get_list("Company", filters={"name": company}, pluck="name"):
        frappe.throw("Company not permitted", frappe.PermissionError)
    warehouses = frappe.parse_json(warehouses) if isinstance(warehouses, str) else warehouses
    if not isinstance(warehouses, list) or len(warehouses) > 30 or any(not isinstance(w, str) or len(w)>140 for w in warehouses):
        frappe.throw("Invalid warehouses")
    kinds = []
    for name in set(warehouses):
        if not name:
            continue
        rows = frappe.get_list("Warehouse", filters={"name": name, "company": company, "disabled": 0, "is_group": 0},
                              fields=["warehouse_type", "warehouse_name"], limit_page_length=1)
        if not rows:
            frappe.throw("Warehouse not permitted", frappe.PermissionError)
        kinds.append(classify(rows[0].warehouse_type, rows[0].warehouse_name))
    if not kinds and entry_type != "Material Receipt":
        frappe.throw("Select the relevant warehouse first")
    try:
        sources = route(entry_type, kinds)
    except ValueError as exc:
        frappe.throw(str(exc))
    return COMPANIES[company], sources

def term(value, exact=False):
    value = (value or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9-]{1,10}", value):
        frappe.throw("Enter a valid Job Order number or prefix")
    return value if exact else value + "%"

def fetch(query, args):
    if (frappe.conf.get("legacy_stock_reference") or {}).get("enabled") is not True:
        frappe.throw("Legacy SQL reference lookup is not enabled")
    worker = Path(__file__).with_name("legacy_sql_provider.py")
    result = subprocess.run([sys.executable, str(worker)],
                            input=json.dumps({"query": query, "args": list(args)}),
                            text=True, capture_output=True, timeout=18, check=True)
    return json.loads(result.stdout)

def jo_rows(code, sources, prefix):
    rows = []
    for source in sources:
        for row in fetch(source, (code, prefix)):
            rows.append(dict(jo=row[0], item=row[1], description=row[2], machine=row[3],
                             qty=str(row[4]), status=row[5], date=str(row[6]), source=source))
    return rows

def guarded(call):
    try:
        return call()
    except (frappe.ValidationError, frappe.PermissionError):
        raise
    except Exception:
        frappe.throw("Legacy SQL lookup unavailable. Contact MIS.")

def page_bounds(page):
    try:
        page = int(page or 0)
        if not 0 <= page < 10000:
            raise ValueError()
    except (TypeError, ValueError):
        frappe.throw("Invalid lookup page")
    return page * 50, (page + 1) * 50

def posting_day(value):
    from datetime import date
    try:
        return date.fromisoformat(value).strftime("%Y%m%d")
    except (TypeError, ValueError):
        frappe.throw("Select a valid posting date")

@frappe.whitelist(methods=["POST"])
def search_job_orders(company, entry_type, warehouses, search="", page=0, posting_date=None, pc=None):
    code, sources = context(company, entry_type, warehouses)
    bounds = page_bounds(page)
    if entry_type == "Manufacture":
        day = posting_day(posting_date)
        pc = (pc or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9-]{1,12}", pc):
            frappe.throw("Select a Legacy PC Form first")
        return guarded(lambda: [
            dict(jo=r[0], item=r[1], description=r[2], machine=r[3], source=source)
            for source in sources
            for r in fetch(source + "_PC_JOS", (day, day, pc, code, *bounds))
        ])
    prefix = term(search) if (search or "").strip() else "%"
    return guarded(lambda: [
        dict(jo=r[0], item=r[1], description=r[2], machine=r[3], qty=str(r[4]),
             status=r[5], date=str(r[6]), source=source)
        for source in sources
        for r in fetch(source + "_ACTIVE", (code, prefix, *bounds))
    ])

@frappe.whitelist(methods=["POST"])
def search_pc_forms(company, entry_type, warehouses, posting_date, search="", page=0):
    code, sources = context(company, entry_type, warehouses)
    if entry_type != "Manufacture":
        frappe.throw("PC Form lookup is available for Manufacture only")
    day = posting_day(posting_date)
    search = (search or "").strip().upper()
    if search and not re.fullmatch(r"[A-Z0-9-]{1,12}", search):
        frappe.throw("Invalid PC Form prefix")
    bounds = page_bounds(page)
    return guarded(lambda: [
        dict(pc=r[0], machine=r[1], shift=r[2], location=r[3], date=posting_date, jo=r[4], item=r[5], description=r[6])
        for source in sources
        for r in fetch(source + "_PC_DAY", (day, day, search + "%", code, *bounds))
    ])
