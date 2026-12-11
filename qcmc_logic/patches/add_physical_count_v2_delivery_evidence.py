"""Read-only audit of verified native Delivery Note pick attribution."""
import frappe
DOCTYPE="QCMC PC V2 Delivery Evidence"
def execute():
    fields=[("delivery_note","Link","Delivery Note"),("pick_list","Link","Pick List"),("item","Link","Item"),("warehouse","Link","Warehouse"),("actor","Link","User"),("payload_json","Long Text",None),("payload_sha256","Data",None),("recorded_at","Datetime",None)]
    if not frappe.db.exists("DocType",DOCTYPE):
        from qcmc_logic.patches.harden_physical_count_v2_audit_permissions import DENIED
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics","custom":1,"autoname":"field:delivery_note","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"read_only":1,"reqd":1,**({"options":o} if o else {}),**({"unique":1} if n=="delivery_note" else {})} for n,t,o in fields],
            "permissions":[{"role":"System Manager","read":1,**{k:0 for k in DENIED}}]}).insert(ignore_permissions=True)
    m=frappe.get_meta(DOCTYPE)
    if not {f[0] for f in fields}.issubset({f.fieldname for f in m.fields}):raise RuntimeError("Incomplete delivery evidence audit schema")
    from qcmc_logic.patches.harden_physical_count_v2_audit_permissions import DENIED
    if len(m.permissions)!=1 or m.permissions[0].role!="System Manager" or not m.permissions[0].read or any(m.permissions[0].get(k) for k in DENIED):raise RuntimeError("Delivery evidence audit permissions must be read-only")
    return {"schema_ready":True,"doctype":DOCTYPE}