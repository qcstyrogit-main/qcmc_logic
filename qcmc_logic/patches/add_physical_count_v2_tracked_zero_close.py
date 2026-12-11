"""Separate no-movement audit, not a stock publication generation."""
import frappe
from qcmc_logic.patches.add_physical_count_v2_tracked_journal import SESSION
CLOSE="QCMC PC V2 Tracked Zero Close"
CANCEL="QCMC PC V2 Tracked Zero Cancel"

def execute():
    for name in (CLOSE,CANCEL):
        fields=[("capture_session","Link",SESSION),("warehouse","Link","Warehouse"),("item","Link","Item"),
                ("payload_json","Long Text",None),("payload_sha256","Data",None),("actor","Link","User"),("recorded_at","Datetime",None)]
        if not frappe.db.exists("DocType",name):
            frappe.get_doc({"doctype":"DocType","name":name,"module":"QCMC Logics","custom":1,
                "autoname":"field:capture_session","track_changes":1,
                "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"read_only":1,"reqd":1,
                    **({"options":o} if o else {}),**({"unique":1} if n=="capture_session" else {})} for n,t,o in fields],
                "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
        if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(name).fields}):
            raise RuntimeError("Incomplete zero closing schema")
    return {"schema_ready":True,"doctypes":[CLOSE,CANCEL]}
