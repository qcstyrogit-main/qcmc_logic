"""Native unique-key identity claim for unknown-receipt rehearsal.
No separate registry can guarantee uniqueness against native ERPNext writers.
Insert the actual native master; duplicate-key errors abort the transaction.
"""
import frappe

def claim_new(p):
    if frappe.local.site!="erp.qcstyro.local":raise frappe.PermissionError("Local identity claim only")
    batch,serial=p["batch"],p["serial"]
    if bool(batch)==bool(serial):raise ValueError("Exact batch-only or serial-only identity required")
    if serial:
        doc=frappe.get_doc({"doctype":"Serial No","serial_no":serial,"item_code":p["item"]})
        expected=serial
    else:
        doc=frappe.get_doc({"doctype":"Batch","batch_id":batch,"item":p["item"]})
        expected=batch
    # Do not use ignore_if_duplicate or reuse an existing master.
    doc.insert()
    if doc.name!=expected:raise ValueError("Native identity claim changed")
    return doc
