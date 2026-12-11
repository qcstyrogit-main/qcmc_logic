"""Read-only audit of verified subsequent native Purchase Receipt reversals."""
import frappe
DOCTYPE="QCMC PC V2 Commercial Reversal"
def execute():
    fields=[("receipt","Link","Purchase Receipt"),("item","Link","Item"),("warehouse","Link","Warehouse"),("actor","Link","User"),("payload_json","Long Text",None),("payload_sha256","Data",None),("recorded_at","Datetime",None)]
    if not frappe.db.exists("DocType",DOCTYPE):
        from qcmc_logic.patches.harden_physical_count_v2_audit_permissions import DENIED
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics","custom":1,"autoname":"field:receipt","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"read_only":1,"reqd":1,**({"options":o} if o else {}),**({"unique":1} if n=="receipt" else {})} for n,t,o in fields],
            "permissions":[{"role":"System Manager","read":1,**{k:0 for k in DENIED}}]}).insert(ignore_permissions=True)
    m=frappe.get_meta(DOCTYPE)
    if not {f[0] for f in fields}.issubset({f.fieldname for f in m.fields}):raise RuntimeError("Incomplete commercial reversal audit schema")
    from qcmc_logic.patches.harden_physical_count_v2_audit_permissions import DENIED
    if len(m.permissions)!=1 or m.permissions[0].role!="System Manager" or not m.permissions[0].read or any(m.permissions[0].get(k) for k in DENIED):raise RuntimeError("Commercial reversal audit permissions must be read-only")
    return {"schema_ready":True,"doctype":DOCTYPE}
