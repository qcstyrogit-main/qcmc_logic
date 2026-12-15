"""Isolated tracked diagnostic journal schema. No Stock Reconciliation links."""
import frappe
SESSION="QCMC PC V2 Tracked Session"
EVENT="QCMC PC V2 Tracked Event"
def execute():
    specs={
        SESSION:[("session_id","Data",None,1),("item","Link","Item",0),("warehouse","Link","Warehouse",0),
            ("actor","Link","User",0),("device_id","Data",None,0),("capture_state","Select","Open\nFinalized\nAbandoned",0),
            ("baseline_json","Long Text",None,0),("baseline_sha256","Data",None,0),
            ("opened_at","Datetime",None,0),("sealed_at","Datetime",None,0),
            ("manifest_json","Long Text",None,0),("manifest_sha256","Data",None,0),
            ("abandon_reason","Small Text",None,0)],
        EVENT:[("event_id","Data",None,1),("capture_session","Link",SESSION,0),("sequence_no","Int",None,0),
            ("event_json","Long Text",None,0),("event_sha256","Data",None,0),
            ("actor","Link","User",0),("recorded_at","Datetime",None,0)]}
    for name,fields in specs.items():
        if not frappe.db.exists("DocType",name):
            frappe.get_doc({"doctype":"DocType","name":name,"module":"QCMC Logics","custom":1,
                "autoname":"field:"+fields[0][0],"track_changes":1,
                "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),"fieldtype":t,"read_only":1,
                    **({"options":o} if o else {}),**({"unique":1} if u else {})} for n,t,o,u in fields],
                "permissions":[{"role":"System Manager","read":1}]}).insert(ignore_permissions=True)
        if not {f[0] for f in fields}.issubset({f.fieldname for f in frappe.get_meta(name).fields}):
            raise RuntimeError("Incomplete tracked journal schema")
    frappe.db.add_index(SESSION,["warehouse","item","capture_state"],"pcv2_tracked_open")
    frappe.db.add_index(EVENT,["capture_session","sequence_no"],"pcv2_tracked_seq")
    return {"schema_ready":True,"doctypes":[SESSION,EVENT]}
