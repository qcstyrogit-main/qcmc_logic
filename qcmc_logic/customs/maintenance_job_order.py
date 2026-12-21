"""Section-routed Maintenance Job Order workflow and immutable work history."""
from types import MethodType

import frappe
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.utils import get_datetime, getdate, now_datetime

DOCTYPE = "Maintenance Job Order"
BREAKDOWN_LIST_DOCTYPE = "Breakdown List"
JOB_REPORT_DOCTYPE = "Job Report"
JOB_REPORT_DEPENDENCY = 'eval:!doc.__islocal && ["Active", "Completed", "VOS"].includes(doc.workflow_state)'
WORKFLOW_NAME = "Maintenance Job Order Approval"
MAINTENANCE_ROLES = {"SMB": "Maintenance - SMB", "STCLA": "Maintenance - STCLA", "MC": "Maintenance - MC"}
# location, initial state, creator role, Submitted role
SECTION_ROUTES = {
    "GUYONG - PRODUCTION": ("SMB", "Draft", "Production - SMB", "Production Foreman - SMB"),
    "STA CLARA - PRODUCTION": ("STCLA", "Draft", "Production - STCLA", "Production Foreman - STCLA"),
    "MC - PRODUCTION": ("MC", "Draft", "Production - MC", "Production Foreman - MC"),
    "MC - RM": ("MC", "Submitted", "RM - MC", "RM - MC"),
    "GUYONG - RM": ("SMB", "Submitted", "RM - SMB", "RM - SMB"),
    "STA CLARA - RM": ("STCLA", "Submitted", "RM - STCLA", "RM - STCLA"),
    "MC - MOTORPOOL": ("MC", "Submitted", "Motorpool_PR_MC_lv1", "Motorpool_PR_MC_lv1"),
    "GUYONG - MOTORPOOL": ("SMB", "Submitted", "Motorpool_PR_QC_lv1", "Motorpool_PR_QC_lv1"),
    "STA CLARA - MOTORPOOL": ("STCLA", "Submitted", "Motorpool_PR_QC_lv1", "Motorpool_PR_QC_lv1"),
}
STATES = ("Draft", "Submitted", "Active", "Completed", "VOS")
TERMINAL_STATES = {"Completed", "VOS"}
ACTIONS = {"Submit": ("Draft", "Submitted"), "Tag as Active": ("Submitted", "Active"),
           "Complete": ("Active", "Completed"), "VOS": ("Active", "VOS")}
ACTIVE_FIELDS = {"work_instruction", "breakdown_code", "job_report"}
SYSTEM_FIELDS = {"completed_by", "completed_on"}
LAYOUT_FIELDS = {"Section Break", "Column Break", "Tab Break", "HTML", "Button"}


def route_for(section):
    section = (section or "").strip().upper()
    if section not in SECTION_ROUTES:
        frappe.throw("Select a supported Maintenance Job Order section.", frappe.PermissionError)
    return SECTION_ROUTES[section]


def state_roles(section):
    location, initial, creator, submitted = route_for(section)
    maintenance = MAINTENANCE_ROLES[location]
    return {"Draft": creator if initial == "Draft" else None, "Submitted": submitted,
            "Active": maintenance, "Completed": maintenance, "VOS": maintenance}


def _requestor_location_keys(user=None):
    user = user or frappe.session.user
    locations = {value for value in frappe.get_all(
        "Employee", filters={"user_id": user, "status": "Active"}, pluck="custom_location"
    ) if value}
    if not locations:
        location = frappe.db.get_value("User", user, "location")
        locations = {location} if location else set()
    return {"".join(c for c in value.upper() if c.isalnum()) for value in locations}


def _is_edsa_requestor(user=None):
    keys = _requestor_location_keys(user)
    return bool(keys) and keys <= {"EDSA", "QCEDSA", "MOTORPOOLEDSA"}


def motorpool_qc_section(user=None, *, strict=True):
    """Use the authenticated creator's work location, never a posted requester name."""
    keys = _requestor_location_keys(user)
    if keys and keys <= {"EDSA", "QCEDSA", "MOTORPOOLEDSA"}:
        if strict:
            frappe.throw("EDSA Motorpool requests use Machine Shop Job Request, section Edsa - Motorpool.", frappe.PermissionError)
        return None
    aliases = {"GUYONG": "GUYONG - MOTORPOOL", "SMB": "GUYONG - MOTORPOOL",
               "STACLARA": "STA CLARA - MOTORPOOL", "STCLA": "STA CLARA - MOTORPOOL"}
    sections = {aliases.get(key) for key in keys}
    if len(sections) == 1 and None not in sections:
        return sections.pop()
    if strict:
        frappe.throw("Motorpool QC requests require one requestor location: Guyong/SMB or Sta. Clara/STCLA. "
                     "Set the linked active Employee Location, or User Location if no employee location exists.",
                     frappe.PermissionError)
    return None


def autoname(doc, method=None):
    doc.name = make_autoname("MJO-.YY.-.####", doc=doc)


def before_validate(doc, method=None):
    # Frappe's default validator assumes every new document starts in the same
    # first workflow state. This custom DocType needs section-specific initial
    # states. Limit the exception to authorized new Submitted RM/Motorpool jobs.
    if doc.is_new() and not doc.get("section") and "Motorpool_PR_QC_lv1" in frappe.get_roles():
        doc.section = motorpool_qc_section()
    doc.validate_workflow = MethodType(_native_workflow_validation, doc)


def _native_workflow_validation(doc):
    if doc.is_new() and route_for(doc.section)[1] == "Submitted":
        if doc.workflow_state != "Submitted" or doc.docstatus != 0:
            frappe.throw("This section must start in Submitted with document status 0.", frappe.PermissionError)
        _require_role(route_for(doc.section)[2])
        return
    Document.validate_workflow(doc)


def _require_role(role):
    if not role or role not in frappe.get_roles():
        frappe.throw(f"Only users with role {role} may perform this action.", frappe.PermissionError)


def _value(value, fieldtype=None):
    if fieldtype == "Date":
        return str(getdate(value)) if value else None
    if fieldtype == "Datetime":
        return str(get_datetime(value)) if value else None
    return value if value not in (None, "") else None


def _changed_fields(doc, old):
    changed = set()
    for field in doc.meta.fields:
        if field.fieldtype in LAYOUT_FIELDS:
            continue
        if field.fieldtype in ("Table", "Table MultiSelect"):
            if field.fieldname == "job_report":
                continue  # Validated independently, including date and completion rules.
            def rows(value):
                return [{k: str(v) for k, v in row.as_dict().items()
                         if k not in {"modified", "modified_by"}} for row in (value or [])]
            before, after = rows(old.get(field.fieldname)), rows(doc.get(field.fieldname))
        else:
            before = _value(old.get(field.fieldname), field.fieldtype)
            after = _value(doc.get(field.fieldname), field.fieldtype)
        if before != after:
            changed.add(field.fieldname)
    for name in ("name", "owner", "creation", "idx"):
        kind = "Datetime" if name == "creation" else None
        if _value(old.get(name), kind) != _value(doc.get(name), kind):
            changed.add(name)
    return changed


def _report_values(rows):
    return [(row.get("name"), _value(row.get("date_started"), "Datetime"),
             _value(row.get("date_finished"), "Datetime"),
             _value(row.get("attended_by")), _value(row.get("action_taken")),
             _value(row.get("remarks"))) for row in (rows or [])]


def _validate_job_reports(doc, old):
    previous = (old.get("job_report") or []) if old else []
    rows = doc.get("job_report") or []
    changed = _report_values(rows) != _report_values(previous)
    if changed and (not old or old.workflow_state != "Active"):
        frappe.throw("Job Reports can be encoded or changed only while the job is Active.", frappe.PermissionError)
    if changed:
        _require_role(state_roles(old.section)["Active"])
    for index, row in enumerate(rows, 1):
        start, finish = row.get("date_started"), row.get("date_finished")
        if finish and not start:
            frappe.throw(f"Job Report row {index}: enter Date Started before Date Finished.", frappe.ValidationError)
        if start and finish and get_datetime(finish) < get_datetime(start):
            frappe.throw(f"Job Report row {index}: Date Finished cannot be before Date Started.", frappe.ValidationError)
    if doc.workflow_state in TERMINAL_STATES:
        if not rows:
            frappe.throw("Encode at least one Job Report before marking Completed or VOS.", frappe.ValidationError)
        for index, row in enumerate(rows, 1):
            missing = [label for field, label in (
                ("date_started", "Date Started"), ("date_finished", "Date Finished"),
                ("attended_by", "Attended By"), ("action_taken", "Action Taken"),
            ) if not str(row.get(field) or "").strip()]
            if missing:
                frappe.throw(f"Job Report row {index}: complete {', '.join(missing)} before Completed or VOS.", frappe.ValidationError)


def validate(doc, method=None):
    old = doc.get_doc_before_save()
    route = route_for(old.section if old else doc.section)
    current = old.get("workflow_state") if old else None
    target = doc.get("workflow_state") or (current if old else route[1])
    if old and (old.section != doc.section or old.docstatus != doc.docstatus):
        frappe.throw("Section and document status cannot be changed.", frappe.PermissionError)
    if current in TERMINAL_STATES:
        frappe.throw("Completed and VOS jobs are read-only and cannot be reopened.", frappe.PermissionError)
    if target not in STATES or (old and current not in STATES):
        frappe.throw("Invalid maintenance workflow state.", frappe.PermissionError)
    if not old:
        if target != route[1] or doc.docstatus != 0:
            frappe.throw(f"This section must start in {route[1]}.", frappe.PermissionError)
        _require_role(route[2])
        if route[2] == "Motorpool_PR_QC_lv1" and (doc.section or "").strip().upper() != motorpool_qc_section():
            frappe.throw("Motorpool QC section must match the requestor's configured location.", frappe.PermissionError)
    elif current != target:
        valid = (current, target) in ACTIONS.values() and not (current == "Draft" and route[1] != "Draft")
        if not valid:
            frappe.throw("Only Submit, Tag as Active, Complete or VOS in the configured sequence is allowed.", frappe.PermissionError)
        _require_role(state_roles(old.section)[target])
    else:
        _require_role(state_roles(old.section)[current])
    if old:
        changed = _changed_fields(doc, old)
        if changed & SYSTEM_FIELDS:
            frappe.throw("Completion user and time are maintained by the server.", frappe.PermissionError)
        allowed = ACTIVE_FIELDS if current == "Active" else None
        if current != target:
            allowed = ACTIVE_FIELDS if current == "Active" else set()
        if allowed is not None and changed - allowed - {"workflow_state"}:
            frappe.throw("Save request details before advancing. Active jobs allow only work instructions, breakdown code and Job Reports.", frappe.PermissionError)
    elif any(doc.get(field) for field in SYSTEM_FIELDS):
        frappe.throw("Completion user and time are maintained by the server.", frappe.PermissionError)
    _validate_job_reports(doc, old)
    if target in TERMINAL_STATES:
        doc.completed_by = frappe.session.user
        doc.completed_on = now_datetime()
    doc.workflow_state = target
    if not old and not doc.document_date:
        doc.document_date = frappe.utils.today()


def record_transition(doc, method=None):
    old = doc.get_doc_before_save()
    source = old.get("workflow_state") if old else None
    if source != doc.workflow_state:
        doc.add_comment("Workflow", f"{source or 'New'} → {doc.workflow_state}")


def protect_job_report(doc, method=None):
    # Job Report is shared with Asset Repair. Scope this guard to MJO rows,
    # including stored parents, so posting a different parent cannot bypass it.
    stored_parent = (frappe.db.get_value(doc.get("doctype") or JOB_REPORT_DOCTYPE, doc.name, "parenttype")
                     if doc.get("name") else None)
    if doc.get("parenttype") == DOCTYPE or stored_parent == DOCTYPE:
        frappe.throw("Update Job Reports through Maintenance Job Order.", frappe.PermissionError)


def block_cancel(doc, method=None):
    frappe.throw("Maintenance Job Order cancellation is not part of this workflow.", frappe.PermissionError)


@frappe.whitelist()
def get_form_config():
    if not frappe.has_permission(DOCTYPE, "read"):
        frappe.throw("Not permitted to read Maintenance Job Orders.", frappe.PermissionError)
    roles = frappe.get_roles()
    qc = "Motorpool_PR_QC_lv1" in roles
    qc_section = motorpool_qc_section(strict=False) if qc else None
    edsa = qc and not qc_section and _is_edsa_requestor()
    sections = [section for section, route in SECTION_ROUTES.items()
                if route[2] in roles and (route[2] != "Motorpool_PR_QC_lv1" or section == qc_section)]
    return {"routes": {section: {"initial": route[1], "creator": route[2], "roles": state_roles(section)}
                       for section, route in SECTION_ROUTES.items()},
            "sections": sections, "motorpool_qc_section": qc_section,
            "motorpool_location_required": qc and not qc_section and not edsa,
            "motorpool_use_machine_shop": edsa}



def _field(fieldname, label, fieldtype, **kwargs):
    return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype, **kwargs}


def _permission(role, *, create=0, delete=0, submit=0, cancel=0, amend=0):
    return {"role": role, "read": 1, "write": 1, "create": create, "delete": delete,
            "submit": submit, "cancel": cancel, "amend": amend, "select": 0,
            "import": 0, "print": 1, "email": 1, "report": 1, "export": 1, "share": 0}


def _ensure_job_report_doctype():
    # Keep these shared DocType fields optional. MJO validates complete reports
    # before its terminal transitions; unrelated Asset Repair rows are unchanged.
    fields = [
        _field("date_started", "Date Started", "Datetime", in_list_view=1),
        _field("date_finished", "Date Finished", "Datetime", in_list_view=1),
        _field("attended_by", "Attended By", "Data", in_list_view=1),
        _field("action_taken", "Action Taken", "Small Text", in_list_view=1),
        _field("remarks", "Remarks", "Small Text"),
    ]
    dt = (frappe.get_doc("DocType", JOB_REPORT_DOCTYPE) if frappe.db.exists("DocType", JOB_REPORT_DOCTYPE)
          else frappe.new_doc("DocType"))
    dt.update({"name": JOB_REPORT_DOCTYPE, "module": "Assets", "custom": 1, "istable": 1})
    dt.set("fields", fields)
    dt.save(ignore_permissions=True)


def ensure_job_report_layout(doctype):
    """Start a full-width section before the report grid, outside details_column."""
    if not any(row.fieldname == "job_report" for row in doctype.fields):
        return False
    before = [(row.fieldname, row.fieldtype, row.depends_on) for row in doctype.fields]
    section = next((row for row in doctype.fields if row.fieldname == "job_report_section"), None)
    if section is None:
        section = doctype.append("fields", _field("job_report_section", None, "Section Break"))
    section.fieldtype = "Section Break"
    report = next(row for row in doctype.fields if row.fieldname == "job_report")
    section.depends_on = JOB_REPORT_DEPENDENCY
    report.depends_on = JOB_REPORT_DEPENDENCY
    rows = [row for row in doctype.fields if row.fieldname not in {"job_report_section", "job_report"}]
    rows.extend([section, report])
    doctype.set("fields", rows)
    for index, row in enumerate(doctype.fields, 1):
        row.idx = index
    return before != [(row.fieldname, row.fieldtype, row.depends_on) for row in doctype.fields]


def ensure_maintenance_job_order():
    _ensure_job_report_doctype()
    _ensure_breakdown_list()
    roles = sorted({role for section in SECTION_ROUTES for role in state_roles(section).values() if role})
    creators = {route[2] for route in SECTION_ROUTES.values()}
    for role in roles:
        if not frappe.db.exists("Role", role):
            frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1, "is_custom": 1}).insert(ignore_permissions=True)
    permissions = [_permission(role, create=int(role in creators), submit=int(role in MAINTENANCE_ROLES.values()))
                   for role in sorted(set(roles) | {"System Manager"})]
    fields = [
        _field("naming_series", "Series", "Select", options="MJO-.YY.-.####", hidden=1),
        _field("section", "Section", "Select", options="\n" + "\n".join(SECTION_ROUTES), reqd=1, in_list_view=1),
        _field("document_date", "Document Date", "Date", read_only=1),
        _field("company", "Company", "Link", options="Company"),
        _field("item", "Item", "Link", options="Item"),
        _field("item_name", "Item Name", "Read Only", fetch_from="item.item_name"),
        _field("requested_by", "Requested By", "Data", reqd=1),
        _field("workflow_state", "Status", "Data", read_only=1, allow_on_submit=1, in_list_view=1),
        _field("details_column", None, "Column Break"),
        _field("failure_date", "Failure Date", "Datetime", reqd=1),
        _field("date_needed", "Date Needed", "Datetime", reqd=1),
        _field("breakdown_code", "Breakdown Code", "Link", options=BREAKDOWN_LIST_DOCTYPE, reqd=1, allow_on_submit=1),
        _field("work_instruction", "Work Instruction", "Text", allow_on_submit=1),
        _field("job_report_section", None, "Section Break"),
        _field("job_report", "Job Report", "Table", options=JOB_REPORT_DOCTYPE, allow_on_submit=1, description="Encode at least one complete report before Completed or VOS (Valid Out of Service)."),
        _field("completed_by", "Completed / VOS By", "Link", options="User", read_only=1, allow_on_submit=1, no_copy=1),
        _field("completed_on", "Completed / VOS On", "Datetime", read_only=1, allow_on_submit=1, no_copy=1),
        _field("amended_from", "Amended From", "Link", options=DOCTYPE, read_only=1, no_copy=1),
    ]
    if frappe.db.exists("DocType", DOCTYPE):
        dt = frappe.get_doc("DocType", DOCTYPE)
        dt.set("fields", [row for row in dt.fields if row.fieldname != "activity_log"])
        for field in fields:
            existing = next((row for row in dt.fields if row.fieldname == field["fieldname"]), None)
            if existing:
                existing.update(field)
            else:
                dt.append("fields", field)
    else:
        dt = frappe.new_doc("DocType")
        dt.update({"name": DOCTYPE, "module": "Assets", "custom": 1,
                   "autoname": "naming_series:", "is_submittable": 1, "track_changes": 1})
        dt.set("fields", fields)
    ensure_job_report_layout(dt)
    dt.track_changes = 1
    dt.set("permissions", [dict(permission) for permission in permissions])
    dt.save(ignore_permissions=True)
    # Custom DocPerm overrides replace base DocPerm completely. Reconcile both.
    for name in frappe.get_all("Custom DocPerm", filters={"parent": DOCTYPE}, pluck="name"):
        frappe.delete_doc("Custom DocPerm", name, ignore_permissions=True)
    for permission in permissions:
        frappe.get_doc({"doctype": "Custom DocPerm", "parent": DOCTYPE, "parenttype": "DocType",
                        "parentfield": "permissions", "permlevel": 0, **permission}).insert(ignore_permissions=True)
    breakdown = frappe.get_doc("DocType", BREAKDOWN_LIST_DOCTYPE)
    for role in roles:
        breakdown.append("permissions", {"role": role, "read": 1, "select": 1})
    breakdown.save(ignore_permissions=True)
    _ensure_workflow()
    frappe.clear_cache(doctype=DOCTYPE)
    frappe.clear_cache(doctype=BREAKDOWN_LIST_DOCTYPE)


def _ensure_breakdown_list():
    fields = [
        _field("breakdown_code", "Breakdown Code", "Data", reqd=1, unique=1,
               in_list_view=1),
        _field("description", "Description", "Data", in_list_view=1),
        _field("category", "Category", "Link", options="Breakdown Class"),
        _field("measure", "Measure", "Select", options="Day\nHour"),
        _field("duration", "Duration", "Int"),
        _field("status", "Status", "Select", options="Active\nInactive"),
    ]
    permissions = [
        _permission(
            "System Manager", create=1, delete=1, submit=0, cancel=0, amend=0
        )
    ]

    if frappe.db.exists("DocType", BREAKDOWN_LIST_DOCTYPE):
        doctype = frappe.get_doc("DocType", BREAKDOWN_LIST_DOCTYPE)
    else:
        doctype = frappe.new_doc("DocType")
        doctype.name = BREAKDOWN_LIST_DOCTYPE
    doctype.update({
        "module": "Assets",
        "custom": 1,
        "autoname": "field:breakdown_code",
        "naming_rule": "By fieldname",
        "title_field": "description",
        "show_title_field_in_link": 1,
    })
    doctype.set("fields", fields)
    doctype.set("permissions", permissions)
    doctype.save(ignore_permissions=True)
    frappe.clear_cache(doctype=BREAKDOWN_LIST_DOCTYPE)


def _ensure_workflow():
    for doctype, fieldname, names in (
        ("Workflow State", "workflow_state_name", STATES),
        ("Workflow Action Master", "workflow_action_name", ACTIONS),
    ):
        for name in names:
            if not frappe.db.exists(doctype, name):
                frappe.get_doc({"doctype": doctype, fieldname: name}).insert(ignore_permissions=True)
    workflow = (frappe.get_doc("Workflow", WORKFLOW_NAME) if frappe.db.exists("Workflow", WORKFLOW_NAME)
                else frappe.new_doc("Workflow"))
    workflow.update({"workflow_name": WORKFLOW_NAME, "document_type": DOCTYPE,
                     "workflow_state_field": "workflow_state", "is_active": 1,
                     "override_status": 0, "send_email_alert": 0, "workflow_data": None})
    workflow.set("states", [])
    workflow.set("transitions", [])
    for section, route in SECTION_ROUTES.items():
        roles = state_roles(section)
        for state, role in roles.items():
            if role and not any(row.state == state and row.allow_edit == role for row in workflow.states):
                workflow.append("states", {"state": state, "doc_status": "0", "allow_edit": role})
        # The actor entering a state is allowed to execute the native action.
        for action, (source, target) in ACTIONS.items():
            if source == "Draft" and route[1] != "Draft":
                continue
            workflow.append("transitions", {"state": source, "action": action,
                "next_state": target, "allowed": roles[target], "allow_self_approval": 1,
                "condition": "doc.section.strip().upper() == " + repr(section)})
    workflow.save(ignore_permissions=True)


def apply_workflow(doc, action):
    if action == "Activate":  # Keep existing API callers compatible with the caption change.
        action = "Tag as Active"
    data = frappe.parse_json(doc) if isinstance(doc, str) else doc
    current = frappe.get_doc(DOCTYPE, data.get("name"))
    current.check_permission("read")
    current.check_permission("write")
    if action not in ACTIONS or current.workflow_state != ACTIONS[action][0]:
        frappe.throw("This workflow action is not available at the current status.", frappe.PermissionError)
    target = ACTIONS[action][1]
    _require_role(state_roles(current.section)[target])
    current.workflow_state = target
    current.save()
    return current
