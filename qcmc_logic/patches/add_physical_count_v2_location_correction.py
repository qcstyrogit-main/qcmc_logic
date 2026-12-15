"""Additive, immutable staging record for an approved book-location correction."""
import frappe
DOCTYPE="QCMC PC V2 Location Correction"
def execute():
    fields=[("proposal","Link","QCMC PC V2 Discrepancy Proposal",1),
            ("reconciliation","Link","Stock Reconciliation",0),("item","Link","Item",0),
            ("warehouse","Link","Warehouse",0),("payload_json","Long Text",None,0),
            ("payload_sha256","Data",None,0),("actor","Link","User",0),("recorded_at","Datetime",None,0)]
    if not frappe.db.exists("DocType",DOCTYPE):
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics",
            "custom":1,"autoname":"field:proposal","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,
                "reqd":1,"read_only":1,**({"options":o} if o else {}),
                **({"unique":1} if u else {})} for n,t,o,u in fields],
            "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
    if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete location correction schema")
    frappe.db.add_index(DOCTYPE,["reconciliation","item"],"qcmc_pcv2_loc_correction_scope")
    return {"doctype":DOCTYPE,"schema_ready":True}
