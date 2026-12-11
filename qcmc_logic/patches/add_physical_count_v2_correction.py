"""Append-only Cost Accounting review records; no inventory posting."""
import frappe

DOCTYPE="QCMC Physical Count V2 Correction"

def execute():
    if not frappe.db.exists("DocType",DOCTYPE):
        fields=[
            ("correction_id","Data",None,1),
            ("reconciliation","Link","Stock Reconciliation",1),
            ("sequence_no","Int",None,1),
            ("correction_json","Long Text",None,1),
            ("correction_sha256","Data",None,1),
            ("reviewed_by","Link","User",1),
            ("reviewed_at","Datetime",None,1),
        ]
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics",
            "custom":1,"autoname":"field:correction_id","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),
                "fieldtype":t,"reqd":r,"read_only":1,
                **({"options":o} if o else {}),**({"unique":1} if n=="correction_id" else {})}
                for n,t,o,r in fields],
            "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
    expected={"correction_id","reconciliation","sequence_no","correction_json","correction_sha256","reviewed_by","reviewed_at"}
    if not expected.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete correction schema")
    frappe.db.add_index(DOCTYPE,["reconciliation","sequence_no"],"qcmc_pcv2_correction_seq")
    return {"doctype":DOCTYPE,"schema_ready":True}
