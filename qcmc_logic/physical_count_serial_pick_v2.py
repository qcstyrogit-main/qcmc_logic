"""Serialize submitted Pick List claims on publication-covered serial stock.

Warehouse locks are shared with the physical count and stock movement
guards. This checks native submitted identity bundles, never draft guesses.
"""
import frappe
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_session_v2 import _table
from qcmc_logic.physical_count_tracked_operational_v2 import covered
from qcmc_logic import physical_count_reservation_v2 as registry

BLOCKER="Serial identity is already claimed by an outstanding submitted Pick List"
INVALID="Published serial picking requires exact native serial identity evidence"

def scopes(doc):
    candidates={(r.warehouse,r.item_code) for r in doc.get("locations") or []
        if r.warehouse and r.item_code and quantity(r.get("picked_qty") or 0)>0
        and frappe.db.get_value("Item",r.item_code,"has_serial_no")}
    for wh in sorted({w for w,i in candidates}):registry._lock_warehouse(wh)
    return {(w,i) for w,i in sorted(candidates) if covered(w,i)}

def lock_pick(doc,method=None):
    scopes(doc)

def identities(row,pick):
    if not row.get("serial_and_batch_bundle"):frappe.throw(INVALID)
    b=frappe.db.sql("select name,docstatus,is_cancelled,item_code,warehouse,voucher_type,voucher_no,voucher_detail_no from "+_table("Serial and Batch Bundle")+" where name=%s for update",(row.serial_and_batch_bundle,),as_dict=True)
    if len(b)!=1 or (b[0].docstatus,b[0].is_cancelled,b[0].item_code,b[0].warehouse,b[0].voucher_type,b[0].voucher_no,b[0].voucher_detail_no)!=(1,0,row.item_code,row.warehouse,"Pick List",pick,row.name):frappe.throw(INVALID)
    entries=frappe.db.sql("select serial_no,qty,is_cancelled from "+_table("Serial and Batch Entry")+" where parent=%s for update",(b[0].name,),as_dict=True)
    serials={e.serial_no for e in entries}
    if not entries or None in serials or "" in serials or len(serials)!=len(entries) or len(entries)!=quantity(row.picked_qty) or any(e.is_cancelled or abs(quantity(e.qty))!=1 for e in entries):frappe.throw(INVALID)
    return serials

def guard_pick(doc,method=None):
    affected=scopes(doc)
    if not affected:return
    for wh,item in sorted(affected):
        current=set()
        for row in doc.locations:
            if (row.warehouse,row.item_code)!=(wh,item) or quantity(row.picked_qty or 0)<=0:continue
            serials=identities(row,doc.name)
            if current&serials:frappe.throw(BLOCKER)
            current.update(serials)
        # A partially fulfilled serial bundle is ambiguous; reserve all
        # identities in that row until it is fully issued or cancelled.
        rows=frappe.db.sql("select l.name,l.parent,l.item_code,l.warehouse,l.picked_qty,l.serial_and_batch_bundle from "+_table("Pick List Item")+" l join "+_table("Pick List")+" p on p.name=l.parent where p.docstatus=1 and p.name!=%s and l.warehouse=%s and l.item_code=%s and coalesce(l.picked_qty,0)>coalesce(l.delivered_qty,0) order by l.name for update",(doc.name,wh,item),as_dict=True)
        for row in rows:
            if current&identities(row,row.parent):frappe.throw(BLOCKER)
