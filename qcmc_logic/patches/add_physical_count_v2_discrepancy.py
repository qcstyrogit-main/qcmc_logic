"""Additive append-only discrepancy proposal and decision records."""
import frappe

PROPOSAL="QCMC PC V2 Discrepancy Proposal"
DECISION="QCMC PC V2 Discrepancy Decision"

def execute():
    common=[("reconciliation","Link","Stock Reconciliation",1,0),
            ("item","Link","Item",1,0),("warehouse","Link","Warehouse",1,0),
            ("payload_json","Long Text",None,1,0),("payload_sha256","Data",None,1,0),
            ("actor","Link","User",1,0),("recorded_at","Datetime",None,1,0)]
    for name,fields,autoname in (
        (PROPOSAL,[("proposal_id","Data",None,1,1)]+common,"field:proposal_id"),
        (DECISION,[("proposal","Link",PROPOSAL,1,1)]+common,"field:proposal")):
        if not frappe.db.exists("DocType",name):
            frappe.get_doc({"doctype":"DocType","name":name,"module":"QCMC Logics","custom":1,
                "autoname":autoname,"track_changes":1,"fields":[
                {"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"reqd":r,"read_only":1,
                 **({"options":o} if o else {}),**({"unique":1} if u else {})} for n,t,o,r,u in fields],
                "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
        if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(name).fields}):
            raise RuntimeError("Incomplete discrepancy schema")
        frappe.db.add_index(name,["reconciliation","item"],"qcmc_pcv2_discrepancy_scope")
    return {"proposal":PROPOSAL,"decision":DECISION,"schema_ready":True}
