"""Separate whole-item tracked reservation; never promote diagnostic sessions."""
import frappe
from qcmc_logic.patches.add_physical_count_v2_tracked_journal import SESSION
DOCTYPE="QCMC PC V2 Tracked Reservation"

def execute():
    fields=[("capture_session","Link",SESSION,1),("warehouse","Link","Warehouse",0),("item","Link","Item",0),
        ("reservation_state","Select","Active\nReleased",0),("baseline_sha256","Data",None,0),
        ("reserved_by","Link","User",0),("reserved_at","Datetime",None,0),("released_by","Link","User",0),
        ("released_at","Datetime",None,0),("release_reason","Small Text",None,0)]
    if not frappe.db.exists("DocType",DOCTYPE):
        frappe.get_doc({"doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics","custom":1,
            "autoname":"field:capture_session","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"read_only":1,
                **({"options":o} if o else {}),**({"unique":1} if u else {})} for n,t,o,u in fields],
            "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
    if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete tracked reservation schema")
    frappe.db.add_index(DOCTYPE,["warehouse","reservation_state","item"],"pcv2_tracked_reservation_scope")
    return {"schema_ready":True,"doctype":DOCTYPE}
