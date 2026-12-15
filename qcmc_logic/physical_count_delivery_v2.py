"""Exact single-row outbound Delivery Note attribution for published inventory.

Reject ambiguous picks, unsupported returns/reversals and mismatched identities
rather than falling back to warehouse-only quantity or a suggested location.
"""
import json
import frappe
from frappe.utils import now_datetime
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.patches.add_physical_count_v2_delivery_evidence import DOCTYPE
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_tracked_native_movement_v2 import identity_map,serial_list
from qcmc_logic.physical_count_movement_guard_v2 import _check_cutoff,_posting_timestamp
from qcmc_logic.physical_count_tracked_operational_v2 import covered,read
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation,shortage_contract,verify_issue
from qcmc_logic.physical_count_session_v2 import _table

BLOCKER="Published tracked delivery requires an exact verified single-row Pick List"

def fail():
    frappe.throw(BLOCKER,exc=frappe.ValidationError)

def scopes(doc):
    from qcmc_logic.physical_count_movement_guard_v2 import document_touches
    touches=document_touches(doc,"before_submit")
    return {(w,i,l) for w,i,l in sorted(touches,key=lambda x:(x[0] or "",x[1] or "",x[2] or "")) if covered(w,i)}

def proof(doc,*,submitting=False):
    if doc.is_return or len(doc.items)!=1 or doc.get("packed_items"):fail()
    row=doc.items[0]
    q=quantity(row.stock_qty)
    if q<=0 or not row.against_pick_list or not row.pick_list_item:fail()
    pick=frappe.get_doc("Pick List",row.against_pick_list)
    if pick.docstatus!=1 or pick.purpose!="Delivery" or pick.company!=doc.company or pick.customer!=doc.customer or len(pick.locations)!=1:fail()
    p=pick.locations[0]
    if (p.name,p.item_code,p.warehouse,p.stock_uom,p.sales_order_item or "")!=(row.pick_list_item,row.item_code,row.warehouse,row.stock_uom,row.so_detail or "") or not p.location or quantity(p.picked_qty)!=q:fail()
    if not frappe.db.exists("Storage Location",{"name":p.location,"custom_warehouse":row.warehouse,"disabled":0,"is_group":0}):fail()
    if not p.serial_and_batch_bundle:fail()
    b=frappe.get_doc("Serial and Batch Bundle",p.serial_and_batch_bundle)
    if (b.docstatus,b.item_code,b.warehouse,b.voucher_type,b.voucher_no,b.voucher_detail_no)!=(1,row.item_code,row.warehouse,"Pick List",pick.name,p.name) or b.is_cancelled or len(b.entries)!=1:fail()
    e=b.entries[0];batch=e.batch_no or "";serial=e.serial_no or ""
    if e.is_cancelled or abs(quantity(e.qty))!=q or not (batch or serial) or serial and q!=1:fail()
    if (row.batch_no or "")!=batch or serial_list(row.serial_no)!=([serial] if serial else []):fail()
    # A mere unrelated draft cannot invalidate the history of an already
    # posted delivery. Reject draft reuse at submission, posted reuse on replay.
    condition="d.docstatus!=2" if submitting else "d.docstatus=1"
    if frappe.db.sql("select i.name from "+_table("Delivery Note Item")+" i join "+_table("Delivery Note")+" d on d.name=i.parent where i.against_pick_list=%s and d.name!=%s and "+condition+" limit 1 for update",(pick.name,doc.name)):fail()
    return {"pick":pick.name,"pick_row":p.name,"bundle":b.name,"entry":e.name,"item":row.item_code,"warehouse":row.warehouse,"location":p.location,"batch":batch,"serial":serial,"quantity":str(q),"source_row":row.name}

def prepare(doc):
    touched=scopes(doc)
    if not touched:return
    _check_cutoff(touched,_posting_timestamp(doc))
    if not frappe.db.exists("DocType",DOCTYPE):fail()
    p=proof(doc,submitting=True)
    if len(touched)!=1 or not doc.items[0].use_serial_batch_fields:fail()
    s=read(p["item"],p["warehouse"]);v=valuation(p["item"],p["warehouse"])
    q=quantity(p["quantity"])
    balances={(x["batch"],x["serial"],x["location"]):x["quantity"] for x in s["identity_balances"]}
    k=(p["batch"],p["serial"],p["location"])
    if balances.get(k,0)<q:fail()
    balances[k]-=q
    from qcmc_logic.physical_count_tracked_persistent_v2 import _pending_repost
    _pending_repost(frappe._dict(item=p["item"],warehouse=p["warehouse"]),"delivery")
    doc.flags.pcv2_delivery={"proof":p,"before":v,"contract":shortage_contract(v,p["batch"],p["serial"],q),"publication":s["publication"],"locations":[[b,n,l,q] for (b,n,l),q in sorted(balances.items()) if q]}

def verify_fact(fact,item,warehouse):
    d=frappe.get_doc("Delivery Note",fact["voucher_no"])
    if d.docstatus!=1:fail()
    p=proof(d)
    if (p["item"],p["warehouse"],p["source_row"])!=(item,warehouse,fact["source_row"]) or quantity(fact["actual_qty"])!=-quantity(p["quantity"]) or identity_map(fact)!={(p["batch"],p["serial"]):quantity(p["quantity"])} or fact["location"] and fact["location"]!=p["location"]:fail()
    if not frappe.db.exists("DocType",DOCTYPE):fail()
    audit=frappe.db.get_value(DOCTYPE,d.name,["delivery_note","pick_list","item","warehouse","actor","payload_json","payload_sha256"],as_dict=True)
    if not audit or _digest(audit.payload_json)!=audit.payload_sha256:raise ValueError("Delivery evidence checksum or audit missing")
    body=json.loads(audit.payload_json)
    if (audit.delivery_note,audit.pick_list,audit.item,audit.warehouse,audit.actor)!=(d.name,p["pick"],item,warehouse,body["actor"]) or body["proof"]!=p or body["ledger"]!=fact["ledger"]:raise ValueError("Delivery evidence changed")
    return p

def finish(doc):
    plan=doc.flags.get("pcv2_delivery")
    if not plan:return
    p=plan["proof"]
    if proof(doc)!=p:fail()
    rows=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Delivery Note","voucher_no":doc.name,"is_cancelled":0},fields=["name","stock_value_difference"],limit_page_length=2)
    if len(rows)!=1:fail()
    body=_serialize({"proof":p,"actor":frappe.session.user,"ledger":rows[0].name})
    frappe.get_doc({"doctype":DOCTYPE,"delivery_note":doc.name,"pick_list":p["pick"],"item":p["item"],"warehouse":p["warehouse"],"actor":frappe.session.user,"payload_json":body,"payload_sha256":_digest(body),"recorded_at":now_datetime()}).insert(ignore_permissions=True)
    s=read(p["item"],p["warehouse"]);v=valuation(p["item"],p["warehouse"])
    verify_issue(plan["before"],plan["contract"],v,rows[0].stock_value_difference)
    if s["publication"]!=plan["publication"] or [[r["batch"],r["serial"],r["location"],r["quantity"]] for r in s["identity_balances"]]!=plan["locations"]:raise ValueError("Published delivery physical balance mismatch")

def guard_cancel(doc):
    touched=scopes(doc)
    if touched:
        _check_cutoff(touched,_posting_timestamp(doc))
        frappe.throw("Published tracked delivery cancellation requires verified identity reversal review",exc=frappe.ValidationError)
