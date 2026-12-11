"""Explicitly remove default mutation grants from V2 audit DocTypes only.

Frappe custom DocType permission defaults can enable write/create/delete
when a patch supplies only read=1. Apply after all V2 schema patches.
No transaction, role membership or business document mutation.
"""
import frappe

AUDIT_TYPES=(
    "QCMC Physical Count Reservation","QCMC Physical Count Baseline","QCMC Physical Count Close Audit",
    "QCMC Physical Count V2 Event","QCMC Physical Count V2 Session","QCMC Physical Count V2 Correction",
    "QCMC PC V2 Discrepancy Proposal","QCMC PC V2 Discrepancy Decision","QCMC PC V2 Location Correction",
    "QCMC PC V2 Location Inspection","QCMC PC V2 Published Balance","QCMC PC V2 Balance Restoration",
    "QCMC PC V2 Native Voucher","QCMC PC V2 FIFO Rate Approval","QCMC PC V2 Tracked Session",
    "QCMC PC V2 Tracked Event","QCMC PC V2 Tracked Correction","QCMC PC V2 Tracked Decision",
    "QCMC PC V2 Tracked Reservation","QCMC PC V2 Tracked Excess Approval","QCMC PC V2 Tracked Publication",
    "QCMC PC V2 Tracked Restoration","QCMC PC V2 Identity Observation","QCMC PC V2 Identity Decision",
    "QCMC PC V2 Identity Acquisition","QCMC PC V2 Tracked Zero Close","QCMC PC V2 Tracked Zero Cancel",
    "QCMC PC V2 Unknown Intent Recovery","QCMC PC V2 Tracked Device Binding","QCMC PC V2 Lost Device Recovery",
)
DENIED=("write","create","delete","submit","cancel","amend","share","import","export","email","print","report")

def execute():
    # Reject unexpected permission configurations rather than silently
    # rewriting custom access rules. Standard role membership is unchanged.
    rows=[]
    for dt in AUDIT_TYPES:
        d=frappe.get_doc("DocType",dt)
        if not d.custom or d.module!="QCMC Logics" or not all(f.read_only for f in d.fields):
            raise RuntimeError("Unexpected V2 audit schema: "+dt)
        if len(d.permissions)!=1 or d.permissions[0].role!="System Manager" or d.permissions[0].permlevel!=0:
            raise RuntimeError("Unexpected V2 audit permissions: "+dt)
        if frappe.db.exists("Custom DocPerm",{"parent":dt}):
            raise RuntimeError("Independent custom permission review required: "+dt)
        rows.append((dt,d.permissions[0]))
    changed=0
    for dt,p in rows:
        values={field:0 for field in DENIED if p.meta.has_field(field)}
        values["read"]=1
        if any(p.get(k)!=v for k,v in values.items()):
            frappe.db.set_value("DocPerm",p.name,values,update_modified=False)
            changed+=1
        frappe.clear_cache(doctype=dt)
    return {"schema_ready":True,"doctypes":len(rows),"permission_rows_changed":changed}
