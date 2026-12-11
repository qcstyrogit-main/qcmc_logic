"""Additive session registry for V2 physical counts."""
import frappe

DOCTYPE = "QCMC Physical Count V2 Session"

def execute():
    if not frappe.db.exists("DocType",DOCTYPE):
        fields=[
            ("session_id","Data",None,1),
            ("reconciliation","Link","Stock Reconciliation",1),
            ("warehouse","Link","Warehouse",1),
            ("scanner_user","Link","User",1),
            ("device_id","Data",None,1),
            ("session_state","Select","Open\nFinalized\nException",1),
            ("opened_at","Datetime",None,1),
            ("last_sync_at","Datetime",None,0),
            ("reported_pending","Int",None,0),
            ("acknowledged_json","Long Text",None,0),
            ("finished_at","Datetime",None,0),
            ("exception_reason","Small Text",None,0),
            ("independent_count_reference","Small Text",None,0),
            ("resolved_by","Link","User",0),
        ]
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics",
            "custom":1,"autoname":"field:session_id","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),
                "fieldtype":t,"reqd":r,"read_only":1,
                **({"options":o} if o else {}),**({"unique":1} if n=="session_id" else {})}
                for n,t,o,r in fields],
            "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
    expected={"session_id","reconciliation","warehouse","scanner_user","device_id",
        "session_state","opened_at","last_sync_at","reported_pending","acknowledged_json",
        "finished_at","exception_reason","independent_count_reference","resolved_by"}
    if not expected.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete session schema")
    frappe.db.add_index(DOCTYPE,["reconciliation","session_state"],"qcmc_pcv2_session_state")
    return {"doctype":DOCTYPE,"schema_ready":True}
