"""Additive V2 count event journal. Existing scanner data is unchanged."""
import frappe

DOCTYPE = "QCMC Physical Count V2 Event"


def execute():
    if not frappe.db.exists("DocType", DOCTYPE):
        fields = [
            ("event_id","Data",None,1),
            ("reconciliation","Link","Stock Reconciliation",1),
            ("event_json","Long Text",None,1),
            ("event_sha256","Data",None,1),
            ("recorded_by","Link","User",1),
            ("recorded_at","Datetime",None,1),
            ("sequence_no","Int",None,1),
        ]
        frappe.get_doc({
            "doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics",
            "custom":1,"autoname":"field:event_id","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),
                       "fieldtype":t,"reqd":r,"read_only":1,
                       **({"options":o} if o else {}),
                       **({"unique":1} if n=="event_id" else {})}
                      for n,t,o,r in fields],
            "permissions":[{"role":"System Manager","read":1}],
        }).insert(ignore_permissions=True)
    expected={ "event_id","reconciliation","event_json","event_sha256",
               "recorded_by","recorded_at","sequence_no"}
    if not expected.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete count event schema")
    frappe.db.add_index(DOCTYPE,["reconciliation","sequence_no"],"qcmc_pcount_v2_event_seq")
    return {"doctype":DOCTYPE,"schema_ready":True}
