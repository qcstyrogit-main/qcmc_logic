"""Immutable physical inspection of previously undocumented warehouse locations."""
import frappe
DOCTYPE="QCMC PC V2 Location Inspection"

def execute():
    fields=[("inspection_id","Data",None,1),("reconciliation","Link","Stock Reconciliation",0),
            ("warehouse","Link","Warehouse",0),("location","Link","Storage Location",0),
            ("sequence_no","Int",None,0),("payload_json","Long Text",None,0),
            ("payload_sha256","Data",None,0),("actor","Link","User",0),("recorded_at","Datetime",None,0)]
    if not frappe.db.exists("DocType",DOCTYPE):
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics","custom":1,
            "autoname":"field:inspection_id","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"reqd":1,"read_only":1,
                **({"options":o} if o else {}),**({"unique":1} if u else {})} for n,t,o,u in fields],
            "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
    if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete inspection schema")
    frappe.db.add_index(DOCTYPE,["reconciliation","sequence_no"],"qcmc_pcv2_inspection_seq")
    return {"doctype":DOCTYPE,"schema_ready":True}
