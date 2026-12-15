"""Additive storage for V2 close audit; never changes submitted stock."""
import frappe

DOCTYPE = "QCMC Physical Count Close Audit"


def execute():
    if not frappe.db.exists("DocType", DOCTYPE):
        fields = [
            ("reconciliation","Link","Stock Reconciliation",1),
            ("native_voucher","Link","Stock Reconciliation",0),
            ("warehouse","Link","Warehouse",1),
            ("closed_at","Datetime",None,1),
            ("closed_by","Link","User",1),
            ("plan_json","Long Text",None,1),
            ("plan_sha256","Data",None,1),
            ("close_state","Select","Closed\nCancelled",1),
            ("cancelled_at","Datetime",None,0),
            ("cancelled_by","Link","User",0),
            ("cancel_reason","Small Text",None,0),
        ]
        frappe.get_doc({
            "doctype":"DocType","name":DOCTYPE,"module":"QCMC Logics",
            "custom":1,"autoname":"field:reconciliation","track_changes":1,
            "fields":[{"fieldname":n,"label":n.replace("_"," ").title(),
                       "fieldtype":t,"reqd":r,"read_only":1,
                       **({"options":o} if o else {}),
                       **({"unique":1} if n=="reconciliation" else {})}
                      for n,t,o,r in fields],
            "permissions":[{"role":"System Manager","read":1}],
        }).insert(ignore_permissions=True)
    expected={"reconciliation","native_voucher","warehouse","closed_at","closed_by",
              "plan_json","plan_sha256","close_state","cancelled_at","cancelled_by","cancel_reason"}
    if not expected.issubset({f.fieldname for f in frappe.get_meta(DOCTYPE).fields}):
        raise RuntimeError("Incomplete close audit schema")
    return {"doctype":DOCTYPE,"schema_ready":True}
