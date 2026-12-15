"""Immutable tracked publication and cancellation evidence (local pilot)."""
import frappe
from qcmc_logic.patches.add_physical_count_v2_tracked_journal import SESSION
PUBLICATION="QCMC PC V2 Tracked Publication"
RESTORATION="QCMC PC V2 Tracked Restoration"
def execute():
    for name in (PUBLICATION,RESTORATION):
        fields=[("capture_session","Link",SESSION,1),("warehouse","Link","Warehouse",0),("item","Link","Item",0),
            ("payload_json","Long Text",None,0),("payload_sha256","Data",None,0),("actor","Link","User",0),("recorded_at","Datetime",None,0)]
        if not frappe.db.exists("DocType",name):
            frappe.get_doc({"doctype":"DocType","name":name,"module":"QCMC Logics","custom":1,
                "autoname":"field:capture_session","track_changes":1,
                "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"read_only":1,"reqd":1,
                    **({"options":o} if o else {}),**({"unique":1} if u else {})} for n,t,o,u in fields],
                "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
        if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(name).fields}):
            raise RuntimeError("Incomplete tracked publication schema")
        frappe.db.add_index(name,["warehouse","item"],"pcv2_tracked_publication_scope")
    return {"schema_ready":True,"doctypes":[PUBLICATION,RESTORATION]}
