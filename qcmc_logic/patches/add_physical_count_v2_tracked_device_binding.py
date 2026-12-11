"""Immutable mobile token-family binding for tracked scanner counts."""
import frappe
from qcmc_logic.patches.add_physical_count_v2_tracked_journal import SESSION
DOCTYPE="QCMC PC V2 Tracked Device Binding"

def execute():
    fields=[("capture_session","Link",SESSION),("device_session","Link","Mobile Device Session"),("counter","Link","User"),("device_label","Data",None),("recorded_at","Datetime",None)]
    if not frappe.db.exists("DocType",DOCTYPE):
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics","custom":1,"autoname":"field:capture_session","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"read_only":1,"reqd":1,**({"options":o} if o else {}),**({"unique":1} if n=="capture_session" else {})} for n,t,o in fields],
            "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
    if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):raise RuntimeError("Incomplete tracked device binding schema")
    return {"schema_ready":True,"doctype":DOCTYPE}
