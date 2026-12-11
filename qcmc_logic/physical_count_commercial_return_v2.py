"""Narrow supplier return: one exact batch and original WRR location.

No guessed withdrawal or cancellation of the return. Native posting and
managed negative allocation must succeed together in the outer transaction.
"""
from decimal import Decimal
import frappe
from frappe.utils import get_datetime
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.physical_count_tracked_operational_v2 import read

BLOCKER="Published tracked receipt return requires verified identity withdrawal review"

def fail():
    frappe.throw(BLOCKER,exc=frappe.ValidationError)

def source(doc,row,allocation_row):
    from qcmc_logic.wrr_allocation import linked_allocations
    if not doc.is_return or not doc.return_against or len(doc.items)!=1:fail()
    d=frappe.get_doc("Purchase Receipt",doc.return_against)
    if d.docstatus!=1 or d.is_return or len(d.items)!=1 or (d.company,d.supplier)!=(doc.company,doc.supplier):fail()
    original=d.items[0]
    if (row.purchase_receipt_item,row.item_code,row.warehouse,row.stock_uom)!=(original.name,original.item_code,original.warehouse,original.stock_uom):fail()
    a=linked_allocations(d.name)
    if len(a)!=1 or a[0].docstatus!=1 or a[0].status!="Completed" or len(a[0].locations)!=1:fail()
    l=a[0].locations[0]
    if (l.name,l.source_doctype,l.source_document,l.source_row,l.item_code,a[0].warehouse,l.stock_uom,l.status)!=(allocation_row,"Purchase Receipt",d.name,original.name,row.item_code,row.warehouse,row.stock_uom,"VERIFIED") or not l.actual_location:fail()
    if quantity(l.actual_qty)!=quantity(original.stock_qty) or quantity(l.actual_qty)<=0:fail()
    sle=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Purchase Receipt","voucher_no":d.name,"voucher_detail_no":original.name,"is_cancelled":0},fields=["name","actual_qty","serial_and_batch_bundle","posting_datetime","item_code","warehouse"],limit_page_length=2)
    if len(sle)!=1 or (sle[0].item_code,sle[0].warehouse)!=(row.item_code,row.warehouse) or quantity(sle[0].actual_qty)!=quantity(l.actual_qty) or not sle[0].serial_and_batch_bundle:fail()
    b=frappe.get_doc("Serial and Batch Bundle",sle[0].serial_and_batch_bundle)
    if b.docstatus!=1 or b.is_cancelled or (b.item_code,b.warehouse,b.voucher_type,b.voucher_no,b.voucher_detail_no)!=(row.item_code,row.warehouse,"Purchase Receipt",d.name,original.name) or len(b.entries)!=1:fail()
    e=b.entries[0]
    if not e.batch_no or e.serial_no or e.is_cancelled or quantity(e.qty)!=quantity(l.actual_qty):fail()
    return {"receipt":d.name,"source_row":original.name,"allocation_row":l.name,"location":l.actual_location,"batch":e.batch_no,"qty":str(quantity(l.actual_qty)),"completed_at":str(get_datetime(a[0].completed_at)),"ledger":sle[0].name,"bundle":b.name}

def prepare(doc,rows,plans):
    if len(rows)!=1 or len(doc.items)!=1:fail()
    r=rows[0];item,wh=r.item_code,r.warehouse
    if not frappe.db.get_value("Item",item,"has_batch_no") or frappe.db.get_value("Item",item,"has_serial_no"):fail()
    matches=plans[(wh,r.name)]
    if len(matches)!=1:fail()
    l=matches[0];q=-quantity(r.stock_qty)
    if q<=0 or not l.return_against_allocation or l.status!="PENDING_VERIFICATION" or l.item_code!=item or l.stock_uom!=r.stock_uom or -quantity(l.suggested_qty)!=q:fail()
    proof=source(doc,r,l.return_against_allocation)
    if l.suggested_location!=proof["location"] or r.batch_no!=proof["batch"] or r.serial_no or not r.use_serial_batch_fields:fail()
    from qcmc_logic.physical_count_movement_guard_v2 import _posting_timestamp
    if get_datetime(_posting_timestamp(doc))<=get_datetime(proof["completed_at"]):fail()
    s=read(item,wh);v=valuation(item,wh)
    if sum(x["quantity"] for x in s["identity_balances"] if x["batch"]==proof["batch"] and x["location"]==proof["location"])<q:fail()
    from qcmc_logic.physical_count_tracked_valuation_v2 import shortage_contract
    contract=shortage_contract(v,proof["batch"],"",q)
    if contract["rate"]<=0:fail()
    from qcmc_logic.physical_count_tracked_persistent_v2 import _pending_repost
    _pending_repost(frappe._dict(item=item,warehouse=wh),"commercial receipt return")
    expected={(x["batch"],x["serial"],x["location"]):x["quantity"] for x in s["identity_balances"]}
    expected[(proof["batch"],"",proof["location"])]-=q
    return {"receipt":doc.name,"item":item,"warehouse":wh,"actor":frappe.session.user,"proof":proof,"before":v,"contract":contract,"expected_locations":[[b,n,k,v] for (b,n,k),v in sorted(expected.items()) if v],"publication":s["publication"]}

def verify_return_fact(fact,allocation,item,warehouse):
    """Validate submitted native receipt, return link and signed allocation."""
    doc=frappe.get_doc("Purchase Receipt",fact["voucher_no"])
    if doc.docstatus!=1 or len(doc.items)!=1:raise ValueError(BLOCKER)
    r=doc.items[0]
    if (r.name,r.item_code,r.warehouse)!=(fact["source_row"],item,warehouse):raise ValueError(BLOCKER)
    proof=source(doc,r,allocation["return_against_allocation"])
    q=-quantity(fact["actual_qty"]);entries=fact["entries"]
    if q<=0 or q!=-quantity(r.stock_qty) or q>quantity(proof["qty"]) or len(entries)!=1 or entries[0]["batch"]!=proof["batch"] or entries[0].get("serial") or quantity(entries[0]["qty"])!=-q or quantity(allocation["actual_qty"])!=-q or allocation["actual_location"]!=proof["location"] or fact["location"] or get_datetime(fact["posting_datetime"])<=get_datetime(proof["completed_at"]):raise ValueError(BLOCKER)
    if get_datetime(allocation["completed_at"])<get_datetime(fact["posting_datetime"]):raise ValueError(BLOCKER)
    from qcmc_logic.wrr_allocation import linked_allocations
    a=linked_allocations(doc.name)
    if len(a)!=1 or a[0].docstatus!=1 or a[0].status!="Completed" or len(a[0].locations)!=1 or a[0].locations[0].name!=allocation["name"]:raise ValueError(BLOCKER)
    bundle=frappe.db.get_value("Stock Ledger Entry",fact["ledger"],"serial_and_batch_bundle")
    if not bundle:raise ValueError(BLOCKER)
    # Bind cumulative submitted returns to the exact original allocation.
    rows=frappe.db.sql("select l.actual_qty from "+_table("Warehouse Allocation Location")+" l join "+_table("Storage Allocation")+" a on a.name=l.parent where l.return_against_allocation=%s and a.docstatus=1 and a.status='Completed' for update",(proof["allocation_row"],),as_dict=True)
    if any(quantity(x.actual_qty)>=0 for x in rows) or -sum((quantity(x.actual_qty) for x in rows),Decimal(0))>quantity(proof["qty"]):raise ValueError(BLOCKER)
    return proof

from qcmc_logic.physical_count_session_v2 import _table

def finish(doc,p):
    if not p:return
    if p["receipt"]!=doc.name or p["actor"]!=frappe.session.user:fail()
    s=read(p["item"],p["warehouse"]);v=valuation(p["item"],p["warehouse"])
    rows=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Purchase Receipt","voucher_no":doc.name,"is_cancelled":0},fields=["stock_value_difference"],limit_page_length=2)
    if len(rows)!=1:fail()
    from qcmc_logic.physical_count_tracked_valuation_v2 import verify_issue
    verify_issue(p["before"],p["contract"],v,rows[0].stock_value_difference)
    if s["publication"]!=p["publication"] or [[x["batch"],x["serial"],x["location"],x["quantity"]] for x in s["identity_balances"]]!=p["expected_locations"]:raise ValueError("Commercial return location balance mismatch")
