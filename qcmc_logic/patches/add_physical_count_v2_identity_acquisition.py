"""Append-only independent unknown identity acquisition approval."""
import frappe
from qcmc_logic.patches.add_physical_count_v2_tracked_journal import SESSION
DOCTYPE="QCMC PC V2 Identity Acquisition"
def execute():
    fields=[("record_id","Data",None,1),("capture_session","Link",SESSION,0),("sequence_no","Int",None,0),
        ("payload_json","Long Text",None,0),("payload_sha256","Data",None,0),("reviewer","Link","User",0),("recorded_at","Datetime",None,0)]
    if not frappe.db.exists("DocType",DOCTYPE):
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics","custom":1,
            "autoname":"field:record_id","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"read_only":1,"reqd":1,
                **({"options":o} if o else {}),**({"unique":1} if u else {})} for n,t,o,u in fields],
            "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
    if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):raise RuntimeError("Incomplete identity acquisition approval schema")
    frappe.db.add_index(DOCTYPE,["capture_session","sequence_no"],"pcv2_identity_acquisition_seq")
    return {"schema_ready":True,"doctype":DOCTYPE}