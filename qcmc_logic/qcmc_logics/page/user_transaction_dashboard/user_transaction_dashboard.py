"""Site-wide creation counts for the administrative transaction dashboard."""

from datetime import date, timedelta
import re

import frappe
from frappe import _
from frappe.query_builder.functions import Count, Date, Extract


@frappe.whitelist()
def get_data(date_from=None, date_to=None, action_type="created"):
    frappe.only_for("System Manager")
    action_type = _validate_action_type(action_type)
    start, end, stop = _date_bounds(date_from, date_to)

    doctype_records = _transaction_doctypes()
    doctypes = [record.name for record in doctype_records]
    doctype_modules = {record.name: record.module for record in doctype_records}
    employees = {}
    for employee in frappe.get_all(
        "Employee", filters={"user_id": ["is", "set"]},
        fields=["user_id", "employee_name", "department"], order_by="status asc, name asc",
    ):
        if employee.employee_name:
            employees.setdefault(employee.user_id, employee)
    rows = {}
    excluded_users = _lms_only_users()
    permission_groups = {}
    for user in frappe.get_all(
        "User", fields=["name", "full_name", "enabled", "user_type"], order_by="full_name, name"
    ):
        if user.name in excluded_users:
            continue
        monitored = bool(user.enabled and user.user_type == "System User")
        can_create = []
        if monitored and doctypes and action_type == "created":
            # DocType-level Create access depends on effective roles. Evaluate
            # each role set once; Administrator has an explicit Frappe bypass.
            role_key = (user.name == "Administrator", tuple(sorted(frappe.get_roles(user.name))))
            if role_key not in permission_groups:
                permission_groups[role_key] = [
                    dt for dt in doctypes
                    if frappe.has_permission(dt, "create", user=user.name)
                ]
            can_create = permission_groups[role_key]
        rows[user.name] = {
            "user": user.name,
            "employee_name": (employees[user.name].employee_name if user.name in employees else None) or user.full_name or user.name,
            "department": (employees[user.name].department if user.name in employees else None) or "",
            "enabled": bool(user.enabled),
            "user_type": user.user_type,
            "monitored": monitored,
            "can_create": can_create,
            "counts": dict.fromkeys(doctypes, 0),
            "total": 0,
        }
    if action_type != "created":
        action_permissions = {}
        metas = {dt: frappe.get_meta(dt) for dt in doctypes}
        permission_types = {"edited": ("write",), "submitted": ("submit",),
                            "cancelled": ("cancel",), "workflow": ("write", "submit", "cancel"),
                            "all": ("create", "write", "submit", "cancel")}[action_type]
        for row in rows.values():
            row["can_act"] = []
            if row["monitored"]:
                key = (row["user"] == "Administrator", tuple(sorted(frappe.get_roles(row["user"]))))
                if key not in action_permissions:
                    roles = set(key[1])
                    action_permissions[key] = list(doctypes) if key[0] else [
                        dt for dt, meta in metas.items()
                        if any(
                            perm.role in roles and not perm.permlevel
                            and any(perm.get(p) for p in permission_types)
                            for perm in meta.permissions
                        )
                    ]
                row["can_act"] = action_permissions[key]
    totals = dict.fromkeys(doctypes, 0)
    for doctype in (doctypes if action_type in ("created", "all") else []):
        table = frappe.qb.DocType(doctype)
        activity = (
            frappe.qb.from_(table)
            .select(table.owner, Count(table.name).as_("count"))
            .where(table.creation >= start)
            .where(table.creation < stop)
            .groupby(table.owner)
        ).run(as_dict=True)
        for entry in activity:
            if entry.owner in excluded_users:
                continue
            row = rows.get(entry.owner)
            if row is None:
                row = rows[entry.owner] = {
                    "user": entry.owner,
                    "employee_name": entry.owner or _("Unknown User"),
                    "department": "",
                    "enabled": False,
                    "user_type": None,
                    "monitored": False,
                    "can_create": [],
                    "counts": dict.fromkeys(doctypes, 0),
                    "total": 0,
                }
            row["counts"][doctype] = entry.count
            row["total"] += entry.count
            totals[doctype] += entry.count
    if action_type != "created":
        for dt, actor, timestamp, kind in _audit_events(start, stop, doctypes):
            if actor in excluded_users or (action_type != "all" and kind != action_type):
                continue
            if actor not in rows:
                rows[actor] = {
                    "user": actor, "employee_name": actor or _("Unknown User"), "department": "",
                    "enabled": False, "user_type": None, "monitored": False,
                    "can_create": [], "can_act": [], "counts": dict.fromkeys(doctypes, 0), "total": 0,
                }
            row = rows[actor]
            row["counts"][dt] += 1
            row["total"] += 1
            totals[dt] += 1
    ordered_rows = sorted(rows.values(), key=lambda row: (row["employee_name"].casefold(), row["user"]))
    total = sum(totals.values())
    return {
        "doctypes": doctypes,
        "doctype_modules": doctype_modules,
        "rows": ordered_rows,
        "totals": {"counts": totals, "total": total},
        "summary": {
            "documents": total,
            "active_users": sum(bool(row["total"]) for row in ordered_rows),
            "active_doctypes": sum(bool(value) for value in totals.values()),
        },
    }


# A short-lived, session-scoped Desk heartbeat. Never persist input or page content.
_LIVE_TTL = 90
_LIVE_PREFIX = "qcmc:desk-presence:"


@frappe.whitelist(methods=["POST"])
def desk_presence_heartbeat():
    user = frappe.session.user
    if user == "Guest":
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    enabled, user_type = frappe.get_cached_value("User", user, ["enabled", "user_type"])
    if not enabled or user_type != "System User":
        return
    from time import time

    # Only the authenticated session can update its own presence.
    key = _LIVE_PREFIX + frappe.session.sid
    now = int(time())
    previous = frappe.cache.get_value(key)
    if previous is None or now - previous >= 20:
        frappe.cache.set_value(key, now, expires_in_sec=_LIVE_TTL)


@frappe.whitelist()
def get_live_activity():
    frappe.only_for("System Manager")
    from datetime import UTC, datetime
    from time import time
    from frappe.sessions import get_expired_threshold

    excluded = _lms_only_users()
    users = {
        row.name: row for row in frappe.get_all(
            "User", filters={"enabled": 1, "user_type": "System User"},
            fields=["name", "full_name"], order_by="full_name, name"
        ) if row.name not in excluded and row.name != "Guest"
    }
    result = {
        name: {"user": name, "name": row.full_name or name, "status": "offline"}
        for name, row in users.items()
    }
    now = int(time())
    if users:
        sessions = frappe.qb.DocType("Sessions")
        records = (
            frappe.qb.from_(sessions)
            .select(sessions.user, sessions.sid, sessions.sessiondata)
            .where(sessions.user.isin(list(users)))
            .where(sessions.lastupdate > get_expired_threshold())
        ).run(as_dict=True)
        for record in records:
            # Honor hard session expiry as well as the native inactivity cutoff.
            data = frappe.parse_json(record.sessiondata or "{}")
            if data.get("session_end") and datetime.now(UTC) > datetime.fromisoformat(data["session_end"]):
                continue
            row = result[record.user]
            if row["status"] == "offline":
                row["status"] = "signed_in"
            seen = frappe.cache.get_value(_LIVE_PREFIX + record.sid)
            if isinstance(seen, int) and 0 <= now - seen < _LIVE_TTL:
                row["status"] = "active"
                row["last_seen_seconds"] = min(row.get("last_seen_seconds", _LIVE_TTL), now - seen)
    return {"users": list(result.values()), "heartbeat_ttl": _LIVE_TTL}


_ACTION_TYPES = ("all", "created", "edited", "submitted", "cancelled", "workflow")


def _validate_action_type(action_type):
    if action_type not in _ACTION_TYPES:
        frappe.throw(_("Invalid action type."))
    return action_type


def _version_action(raw):
    """Classify a native Version once; never infer an actor from modified_by."""
    import json
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    changes = [c for c in (data.get("changed") or []) if isinstance(c, (list, tuple)) and len(c) >= 3]
    # An amendment/rename comparison is not an ordinary edit of the same document.
    if any(c[0] == "name" for c in changes):
        return None
    for field, old, new, *_ in changes:
        if field == "docstatus":
            if str(old) == "0" and str(new) == "1":
                return "submitted"
            if str(old) == "1" and str(new) == "2":
                return "cancelled"
    if changes or any(data.get(key) for key in ("added", "removed", "row_changed")):
        return "edited"
    return None


def _audit_events(start, stop, doctypes, users=None):
    """Stream existing native audit evidence in bounded batches."""
    if not doctypes or users == []:
        return
    for source, field, extra in (
        ("Version", "ref_doctype", {}),
        ("Comment", "reference_doctype", {"comment_type": "Workflow"}),
    ):
        filters = {field: ["in", doctypes], **extra}
        if users is not None:
            filters["owner"] = ["in", users]
        cursor = None
        fields = ["name", "owner", "creation", field] + (["data"] if source == "Version" else [])
        while True:
            query_filters = [[source, "creation", ">=", start], [source, "creation", "<", stop]]
            query_filters.extend([source, key, value[0], value[1]] if isinstance(value, list)
                                 else [source, key, "=", value] for key, value in filters.items())
            if cursor is not None:
                query_filters.append([source, "name", ">", cursor])
            batch = frappe.get_all(source, filters=query_filters, fields=fields, order_by="name asc", limit_page_length=1000)
            if not batch:
                break
            for entry in batch:
                kind = _version_action(entry.data) if source == "Version" else "workflow"
                if kind and entry.owner:
                    yield entry[field], entry.owner, entry.creation, kind
            cursor = batch[-1].name
            if len(batch) < 1000:
                break


def _lms_only_users():
    lms_roles = {"LMS Student", "LMS User", "LMS Manager", "Course Creator", "Moderator", "Batch Evaluator"}
    automatic_roles = {"All", "Guest", "Desk User", "Administrator"}
    assigned = {}
    for entry in frappe.get_all("Has Role", filters={"parenttype": "User", "parentfield": "roles"}, fields=["parent", "role"]):
        assigned.setdefault(entry.parent, set()).add(entry.role)
    return {
        user for user, roles in assigned.items()
        if user != "Administrator" and roles & lms_roles
        and not (roles - lms_roles - automatic_roles)
    }


def _date_bounds(date_from, date_to):
    try:
        start = date.fromisoformat(date_from)
        end = date.fromisoformat(date_to)
        stop = end + timedelta(days=1)
    except (TypeError, ValueError, OverflowError):
        frappe.throw(_("Select valid Date From and Date To values."))
    if start > end:
        frappe.throw(_("Date From must be on or before Date To."))
    return start, end, stop


def _transaction_doctypes():
    return frappe.get_all(
        "DocType",
        filters={"is_submittable": 1, "istable": 0, "issingle": 0, "is_virtual": 0},
        fields=["name", "module"], order_by="name",
    )


def _json_value(value):
    try:
        return frappe.parse_json(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        frappe.throw(_("Invalid chart settings or selections."))


def _string_selection(value, limit):
    value = _json_value(value)
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > limit or any(
        not isinstance(item, str) or not item or len(item) > 140 for item in value
    ):
        frappe.throw(_("Select valid users and transaction DocTypes."))
    return list(dict.fromkeys(value))


@frappe.whitelist()
def get_creation_trend(date_from=None, date_to=None, doctypes=None, users=None, interval="month", action_type="created"):
    frappe.only_for("System Manager")
    action_type = _validate_action_type(action_type)
    start, end, stop = _date_bounds(date_from, date_to)
    if interval not in ("day", "month"):
        frappe.throw(_("Choose Day or Month for creation trends."))
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if (interval == "day" and (end - start).days >= 366) or (interval == "month" and months > 120):
        frappe.throw(_("Use up to 366 days for daily trends or 120 months for monthly trends."))
    selected = _string_selection(doctypes, 500)
    owners = _string_selection(users, 1000)
    available = {record.name for record in _transaction_doctypes()}
    if selected is not None and any(dt not in available for dt in selected):
        frappe.throw(_("Choose persisted transaction DocTypes for creation trends."))
    selected = sorted(available) if selected is None else selected
    if interval == "day":
        labels = [(start + timedelta(days=offset)).isoformat() for offset in range((end - start).days + 1)]
    else:
        first = start.year * 12 + start.month - 1
        labels = [f"{(first + offset) // 12:04d}-{(first + offset) % 12 + 1:02d}" for offset in range(months)]
    values = dict.fromkeys(labels, 0)
    excluded_users = sorted(_lms_only_users())
    for dt in (selected if action_type in ("created", "all") else []):
        table = frappe.qb.DocType(dt)
        query = frappe.qb.from_(table).where(table.creation >= start).where(table.creation < stop)
        if owners:
            query = query.where(table.owner.isin(owners))
        if excluded_users:
            query = query.where(table.owner.notin(excluded_users))
        if interval == "day":
            bucket = Date(table.creation)
            query = query.select(bucket.as_("bucket"), Count(table.name).as_("count")).groupby(bucket)
        else:
            year, month = Extract("YEAR", table.creation), Extract("MONTH", table.creation)
            query = query.select(year.as_("year"), month.as_("month"), Count(table.name).as_("count")).groupby(year, month)
        for row in query.run(as_dict=True):
            key = str(row.bucket) if interval == "day" else f"{row.year:04d}-{row.month:02d}"
            values[key] += row.count
    if action_type != "created":
        for dt, actor, timestamp, kind in _audit_events(start, stop, selected, owners):
            if actor in excluded_users or (action_type != "all" and action_type != kind):
                continue
            key = timestamp.strftime("%Y-%m-%d" if interval == "day" else "%Y-%m")
            if key in values:
                values[key] += 1
    return {"labels": labels, "values": list(values.values())}


def validate_chart_layout(charts):
    charts = _json_value(charts)
    if not isinstance(charts, list) or len(charts) > 12:
        frappe.throw(_("A layout can contain up to 12 charts."))
    result, identifiers = [], set()
    for chart in charts:
        if not isinstance(chart, dict):
            frappe.throw(_("Invalid chart configuration."))
        identifier, title = chart.get("id"), chart.get("title")
        kind, metric, group = chart.get("type"), chart.get("metric"), chart.get("group_by")
        top_n = chart.get("top_n")
        if (not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", identifier)
                or identifier in identifiers or not isinstance(title, str) or not title.strip() or len(title) > 120
                or kind not in ("bar", "stacked_bar", "line", "pie", "donut")
                or metric not in ("documents", "using", "not_using", "usage_rate", "adoption")
                or group not in ("module", "doctype", "user", "overall", "day", "month")
                or type(top_n) is not int or top_n not in (0, 5, 10)):
            frappe.throw(_("Choose a valid chart title, type, measure, grouping and Top N."))
        if ((group in ("day", "month") and (metric != "documents" or kind not in ("line", "bar")))
                or (kind == "line" and group not in ("day", "month"))
                or (kind == "stacked_bar" and metric != "adoption")
                or (kind in ("pie", "donut") and not (metric == "documents" or (metric == "adoption" and group == "overall")))):
            frappe.throw(_("Use line charts for creation trends, stacked bars for adoption, and pie/donut for transaction shares or overall adoption."))
        identifiers.add(identifier)
        result.append(dict(id=identifier, title=title.strip(), type=kind, metric=metric, group_by=group, top_n=top_n))
    return result


@frappe.whitelist()
def get_chart_layout():
    frappe.only_for("System Manager")
    from frappe.model.utils.user_settings import get_user_settings

    settings = frappe.parse_json(get_user_settings("Page")) or {}
    charts = settings.get("qcmc_transaction_charts")
    return {"charts": validate_chart_layout(charts) if charts is not None else None}


@frappe.whitelist()
def save_chart_layout(charts):
    frappe.only_for("System Manager")
    from frappe.model.utils.user_settings import update_user_settings

    validated = validate_chart_layout(charts)
    update_user_settings("Page", {"qcmc_transaction_charts": validated})
    return {"charts": validated}
