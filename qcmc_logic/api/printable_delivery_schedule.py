"""C09: read-only printable delivery schedule, one row per operational schedule."""
from collections import defaultdict
from html import unescape
import frappe
from frappe import _
from frappe.utils import flt, getdate, strip_html
from qcmc_logic.api.delivery_schedule_collaboration_v2 import _validate_scope

ROLES = {"Sales Coordinator"}


def planning_quantities(row):
    """Never derive planning commitments from actual or draft DN quantities."""
    return (
        flt(row.current_total),
        flt(row.final_qty) if row.confirmation_status == "Finalized" and row.sales_confirmed_by and row.final_qty is not None else None,
        flt(row.logistics_committed_qty) if row.logistics_confirmed_by and row.logistics_committed_qty is not None else None,
    )


def _plain(value):
    value = value or ""
    for tag in ("<br>", "<br/>", "<br />", "</p>", "</div>", "</li>"):
        value = value.replace(tag, chr(10))
    return unescape(strip_html(value)).strip()


def _allowed(so, item, roles):
    if not frappe.has_permission("Sales Order", "read", doc=so):
        return False
    departments = []
    if "Sales Coordinator" in roles:
        departments.append("Sales")
    if frappe.session.user == "Administrator":
        departments.append("Sales")
    for department in departments:
        try:
            _validate_scope(so, item, department, transact=False)
            return True
        except frappe.PermissionError:
            continue
    return False


def _sql(statement, params):
    return frappe.db.sql(statement.replace("[[BT]]", chr(96)), params, as_dict=True)


def _references(schedules, company):
    refs = defaultdict(lambda: {"dr_numbers": set(), "si_numbers": set()})
    if not schedules:
        return refs
    sql = """SELECT dni.custom_so_delivery_schedule AS schedule, dn.name AS dn,
        dn.custom_dr_number AS dr_number, si.name AS si,
        si.custom_invoice_number AS invoice_number
        FROM [[BT]]tabDelivery Note Item[[BT]] dni
        JOIN [[BT]]tabDelivery Note[[BT]] dn ON dn.name = dni.parent
        LEFT JOIN [[BT]]tabSales Invoice Item[[BT]] sii ON sii.dn_detail = dni.name AND sii.delivery_note = dn.name
        LEFT JOIN [[BT]]tabSales Invoice[[BT]] si ON si.name = sii.parent AND si.company = dn.company
            AND si.docstatus IN (0,1) AND IFNULL(si.is_return,0) = 0
        WHERE dni.custom_so_delivery_schedule IN %(schedules)s
          AND dn.company = %(company)s AND dn.docstatus IN (0,1)
          AND IFNULL(dn.is_return,0) = 0"""
    dn_access, si_access = {}, {}
    for link in _sql(sql, {"schedules": tuple(schedules), "company": company}):
        if link.dn not in dn_access:
            dn_access[link.dn] = frappe.has_permission("Delivery Note", "read", doc=frappe.get_doc("Delivery Note", link.dn))
        if not dn_access[link.dn]:
            continue
        if link.dr_number:
            refs[link.schedule]["dr_numbers"].add(link.dr_number)
        if link.si:
            if link.si not in si_access:
                si_access[link.si] = frappe.has_permission("Sales Invoice", "read", doc=frappe.get_doc("Sales Invoice", link.si))
            if si_access[link.si] and link.invoice_number:
                refs[link.schedule]["si_numbers"].add(link.invoice_number)
    return refs


def get_rows(filters):
    roles = set(frappe.get_roles())
    if frappe.session.user != "Administrator" and not roles.intersection(ROLES):
        frappe.throw(_("Delivery schedule report access is required."), frappe.PermissionError)
    company = filters.get("company")
    if not company or not frappe.has_permission("Company", "read", company):
        frappe.throw(_("Select an accessible company."), frappe.PermissionError)
    if not filters.get("delivery_date"):
        frappe.throw(_("Select a delivery date."))
    date = getdate(filters.delivery_date)
    candidates = _sql("""SELECT s.*
        FROM [[BT]]tabSO Delivery Schedule[[BT]] s
        JOIN [[BT]]tabSales Order[[BT]] so ON so.name = s.sales_order
        WHERE so.company = %(company)s AND so.docstatus = 1
          AND s.delivery_date = %(date)s AND s.endorsement_status = 'Endorsed'
          AND (s.current_total > 0 OR s.history_status = 'Unreconciled')
        ORDER BY so.owner, so.customer_name, so.name, s.item_code, s.name""",
        {"company": company, "date": date})
    result, orders = [], {}
    for schedule in candidates:
        if schedule.sales_order not in orders:
            orders[schedule.sales_order] = frappe.get_doc("Sales Order", schedule.sales_order)
        so = orders[schedule.sales_order]
        if filters.get("coordinator") and so.owner != filters.coordinator:
            continue
        item = next((i for i in so.items if i.name == schedule.sales_order_item), None)
        if not item or item.item_code != schedule.item_code or not _allowed(so, item, roles):
            continue
        if schedule.warehouse != item.warehouse:
            try:
                from qcmc_logic.api.delivery_confirmation_service import _validate_warehouse_access
                _validate_warehouse_access(schedule.warehouse, require_transact=False)
            except frappe.PermissionError:
                continue
        order_qty, served, committed = planning_quantities(schedule)
        remarks = chr(10).join(dict.fromkeys(_plain(schedule.get(k)) for k in
            ("remarks", "sales_remarks", "logistics_reason", "logistics_remarks") if schedule.get(k)))
        if schedule.history_status != "Verified":
            remarks = _("Unreconciled schedule") + (chr(10) + remarks if remarks else "")
        result.append(dict(schedule=schedule.name, coordinator=so.owner,
            sales_order=so.name, so_date=so.transaction_date, customer=so.customer,
            customer_name=so.customer_name, delivery_address=_plain(so.shipping_address),
            item_code=item.item_code, item_name=_plain(item.description or item.item_name),
            uom=schedule.uom, delivery_date=schedule.delivery_date, order_qty=order_qty,
            served_qty=served, committed_qty=committed, remarks=remarks,
            special_instructions=_plain(so.get("custom_other_instruction")),
            warehouse=schedule.warehouse, territory=so.territory,
            confirmation_status=schedule.confirmation_status))
    refs = _references([r["schedule"] for r in result], company)
    for row in result:
        row.update({k: ", ".join(sorted(v)) for k, v in refs[row["schedule"]].items()})
    return result


def columns():
    fields = [
        ("coordinator","Coordinator","Link",130,"User"),
        ("sales_order","SO No.","Link",135,"Sales Order"),
        ("so_date","SO Date","Date",100,None),
        ("customer","Cust Code","Link",110,"Customer"),
        ("customer_name","Customer Name","Data",180,None),
        ("delivery_address","Delivery Address","Data",220,None),
        ("item_code","Prod Code","Link",120,"Item"),
        ("item_name","Product Description","Data",200,None),
        ("uom","UOM","Data",60,None),
        ("delivery_date","Delivery Date","Date",100,None),
        ("order_qty","Order Qty","Float",95,None),
        ("served_qty","Served Qty","Float",95,None),
        ("committed_qty","Committed Qty","Float",105,None),
        ("remarks","Remarks","Data",180,None),
        ("dr_numbers","DR No.","Data",125,None),
        ("si_numbers","SI No.","Data",125,None),
        ("special_instructions","Special Instructions","Data",200,None),
        ("confirmation_status","Status","Data",100,None),
    ]
    return [dict(fieldname=f, label=_(l), fieldtype=t, width=w, **({"options": o} if o else {}))
            for f,l,t,w,o in fields]


@frappe.whitelist()
def get_print_template(layout):
    """Return only one of the two application-owned print templates."""
    from pathlib import Path

    names = {
        "form_view": "Delivery Schedule - Form View",
        "grouped_view": "Delivery Schedule - Grouped View",
    }
    if layout not in names:
        frappe.throw(_("Invalid delivery schedule print layout."))
    if frappe.session.user != "Administrator" and not set(frappe.get_roles()).intersection(ROLES):
        frappe.throw(_("Delivery schedule report access is required."), frappe.PermissionError)
    module = "delivery_schedule___" + layout
    path = Path(__file__).resolve().parents[1] / "qcmc_logics" / "report" / module / (module + ".html")
    return path.read_text(encoding="utf-8")


@frappe.whitelist()
def get_direct_print(layout, company, delivery_date):
    """Supply the accepted print layout directly to the Sales workbench."""
    template = get_print_template(layout)
    filters = frappe._dict(company=company, delivery_date=delivery_date)
    rows = get_rows(filters)
    return {"template": template, "rows": rows, "filters": dict(filters)}


def execute(filters=None):
    filters = frappe._dict(filters or {})
    if not filters.get("company") or not filters.get("delivery_date"):
        return columns(), []
    return columns(), get_rows(filters)
