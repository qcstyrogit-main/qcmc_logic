"""Immutable published location checkpoints, local pilot only."""
import frappe
DOCTYPE="QCMC PC V2 Published Balance"

def execute():
    fields=[("publication_id","Data",None,1),("reconciliation","Link","Stock Reconciliation",0),
        ("warehouse","Link","Warehouse",0),("item","Link","Item",0),
        ("published_at","Datetime",None,0),("payload_json","Long Text",None,0),
        ("payload_sha256","Data",None,0)]
    if not frappe.db.exists("DocType",DOCTYPE):
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics",
            "custom":1,"autoname":"field:publication_id","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"reqd":1,"read_only":1,
                **({"options":o} if o else {}),**({"unique":1} if u else {})} for n,t,o,u in fields],
            "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
    if not {r[0] for r in fields}.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete publication schema")
    frappe.db.add_index(DOCTYPE,["warehouse","item","published_at"],"qcmc_pcv2_publication_lookup")
    return {"doctype":DOCTYPE,"schema_ready":True}
