"""Explicit local schema setup. Never registered as migration or hook."""
from qcmc_logic.integrations.legacy_job_order_import import guard_site, QUEUE, unique_index

def execute():
    import frappe
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    guard_site(frappe)
    if frappe.session.user!="Administrator":
        frappe.throw("Local setup requires Administrator")
    fields=[
        dict(fieldname="source_key",label="Source Key",fieldtype="Data",reqd=1,unique=1),
        dict(fieldname="source_company",label="Source Company",fieldtype="Data",reqd=1),
        dict(fieldname="source_jo",label="Source Job Order",fieldtype="Data",reqd=1),
        dict(fieldname="source_snapshot",label="Source Snapshot",fieldtype="Long Text",reqd=1),
        dict(fieldname="source_created",label="Source Created",fieldtype="Datetime",reqd=1),
        dict(fieldname="source_revision",label="Source Revision",fieldtype="Data",reqd=1),
        dict(fieldname="import_status",label="Import Status",fieldtype="Select",options="Pending\nImported\nHold",default="Pending",reqd=1),
        dict(fieldname="work_order",label="Work Order",fieldtype="Link",options="Work Order"),
        dict(fieldname="last_error",label="Last Error",fieldtype="Small Text"),
    ]
    for f in fields:
        f["read_only"]=1
    if not frappe.db.exists("DocType",QUEUE):
        frappe.get_doc(dict(doctype="DocType",name=QUEUE,module="QCMC Logics",custom=1,autoname="field:source_key",fields=fields,permissions=[dict(role="System Manager",read=1)])).insert()
    else:
        meta=frappe.get_meta(QUEUE,cached=False)
        if any(not meta.get_field(f["fieldname"]) or meta.get_field(f["fieldname"]).fieldtype!=f["fieldtype"] for f in fields):
            frappe.throw("Existing queue schema differs")
    create_custom_fields({"Work Order":[
        dict(fieldname="custom_legacy_jo_no",label="Legacy Job Order No",fieldtype="Data",insert_after="production_item",read_only=1,no_copy=1),
        dict(fieldname="custom_legacy_jo_key",label="Legacy Job Order Key",fieldtype="Data",insert_after="custom_legacy_jo_no",read_only=1,no_copy=1,unique=1),
        dict(fieldname="custom_legacy_jo_revision",label="Legacy JO Revision",fieldtype="Data",insert_after="custom_legacy_jo_key",read_only=1,no_copy=1),
    ]},update=False)
    frappe.clear_cache(doctype="Work Order")
    frappe.clear_cache(doctype=QUEUE)
    if not unique_index(frappe,"tabWork Order","custom_legacy_jo_key") or not unique_index(frappe,"tabLegacy Job Order Import","source_key"):
        frappe.throw("Required database unique index missing")
    return {"site":frappe.local.site,"schema":"verified","worker_enabled":False}
