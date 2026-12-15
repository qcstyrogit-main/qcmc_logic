"""Append-only fence for withdrawn unknown observation UUIDs."""
import frappe
from qcmc_logic.patches.add_physical_count_v2_tracked_journal import SESSION
DOCTYPE="QCMC PC V2 Unknown Intent Recovery"

def execute():
    fields=[("record_id","Data",None),("capture_session","Link",SESSION),("payload_json","Long Text",None),
            ("payload_sha256","Data",None),("counter","Link","User"),("recorded_at","Datetime",None)]
    if not frappe.db.exists("DocType",DOCTYPE):
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics","custom":1,
            "autoname":"field:record_id","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"read_only":1,"reqd":1,
                       **({"options":o} if o else {}),**({"unique":1} if n=="record_id" else {})} for n,t,o in fields],
            "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
    if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete unknown intent recovery schema")
    return {"schema_ready":True,"doctype":DOCTYPE}
