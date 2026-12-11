"""Narrow verified cancellation of a subsequent, single-batch WRR.

No inferred identity, no historical rewrite, no arbitrary cancellation
exclusion. The caller's native transaction must roll back on any failure.
"""
import json
from collections import defaultdict
from decimal import Decimal
import frappe
from frappe.utils import get_datetime,now_datetime
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_session_v2 import _table
from qcmc_logic.patches.add_physical_count_v2_commercial_reversal import DOCTYPE
from qcmc_logic import physical_count_tracked_operational_v2 as op
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation

BLOCKER="Published tracked receipt cancellation requires verified identity reversal review"

def fail():
    frappe.throw(BLOCKER,exc=frappe.ValidationError)

def _evidence(receipt):
    # Record the actual cancelled native footprints, not reconstructed rates.
    d=frappe.get_doc("Purchase Receipt",receipt)
    from qcmc_logic.wrr_allocation import linked_allocations
    a=linked_allocations(receipt)
    if d.docstatus!=2 or len(d.items)!=1 or len(a)!=1 or a[0].docstatus!=2 or a[0].status!="Cancelled" or len(a[0].locations)!=1:raise ValueError("Invalid commercial reversal pair")
    r=d.items[0];l=a[0].locations[0]
    if (l.source_doctype,l.source_document,l.source_row,l.item_code,a[0].warehouse,l.stock_uom,l.status)!=(d.doctype,d.name,r.name,r.item_code,r.warehouse,r.stock_uom,"VERIFIED") or quantity(l.actual_qty)!=quantity(r.stock_qty):raise ValueError("Commercial reversal allocation mismatch")
    rows=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":d.doctype,"voucher_no":d.name},fields=["name","item_code","warehouse","voucher_detail_no","actual_qty","serial_and_batch_bundle","is_cancelled","posting_datetime","stock_value_difference"],order_by="name")
    if not rows or any(not x.is_cancelled or (x.item_code,x.warehouse,x.voucher_detail_no)!=(r.item_code,r.warehouse,r.name) for x in rows):raise ValueError("Commercial reversal active or mismatched ledger")
    bundles=[]
    # ERPNext may clear the cancelled SLE's bundle link. Resolve the
    # retained native bundle by exact voucher and detail identity.
    names=set(frappe.get_all("Serial and Batch Bundle",filters={"voucher_type":d.doctype,"voucher_no":d.name,"voucher_detail_no":r.name},pluck="name"))
    names.update(x.serial_and_batch_bundle for x in rows if x.serial_and_batch_bundle)
    for name in sorted(names):
        b=frappe.get_doc("Serial and Batch Bundle",name)
        if (b.item_code,b.warehouse,b.voucher_type,b.voucher_no,b.voucher_detail_no,b.docstatus)!=(r.item_code,r.warehouse,d.doctype,d.name,r.name,2):raise ValueError("Commercial reversal bundle mismatch")
        bundles.append({"name":b.name,"docstatus":b.docstatus,"is_cancelled":b.is_cancelled,"entries":[{"name":e.name,"batch":e.batch_no,"serial":e.serial_no,"qty":e.qty,"value":e.stock_value_difference,"is_cancelled":e.is_cancelled} for e in b.entries]})
    if len(bundles)!=1:raise ValueError("Commercial reversal bundle missing or ambiguous")
    gl=frappe.get_all("GL Entry",filters={"voucher_type":d.doctype,"voucher_no":d.name},fields=["name","account","cost_center","debit","credit","is_cancelled"],order_by="name")
    totals=defaultdict(Decimal)
    for g in gl:
        if not g.is_cancelled:totals[(g.account,g.cost_center or "")]+=quantity(g.debit)-quantity(g.credit)
    if not gl or any(abs(v)>Decimal("0.01") for v in totals.values()):raise ValueError("Commercial reversal GL not restored")
    return {"receipt":d.name,"item":r.item_code,"warehouse":r.warehouse,"source_row":r.name,"allocation":a[0].name,"allocation_row":l.name,"location":l.actual_location,"quantity":str(quantity(l.actual_qty)),"completed_at":str(get_datetime(a[0].completed_at)),"ledger":rows,"bundles":bundles,"gl":gl}

def excluded(item,warehouse):
    if not frappe.db.exists("DocType",DOCTYPE):return set()
    rows=frappe.db.sql("select name,receipt,item,warehouse,actor,payload_json,payload_sha256 from "+_table(DOCTYPE)+" where item=%s and warehouse=%s order by name limit 1001 for update",(item,warehouse),as_dict=True)
    if len(rows)>1000:raise ValueError("Commercial reversal evidence limit exceeded")
    result=set()
    for r in rows:
        if _digest(r.payload_json)!=r.payload_sha256:raise ValueError("Commercial reversal checksum mismatch")
        p=json.loads(r.payload_json)
        if (r.name,r.receipt,r.item,r.warehouse,r.actor)!=(p["receipt"],p["receipt"],item,warehouse,p["actor"]) or p["evidence"]!=json.loads(_serialize(_evidence(r.receipt))):raise ValueError("Commercial reversal evidence changed")
        name=p["evidence"]["allocation_row"]
        if name in result:raise ValueError("Duplicate commercial reversal allocation")
        result.add(name)
    return result

def prepare(doc,rows):
    if not frappe.db.exists("DocType",DOCTYPE) or doc.is_return or len(doc.items)!=1 or len(rows)!=1:fail()
    from qcmc_logic.wrr_allocation import linked_allocations
    from qcmc_logic.physical_count_tracked_location_v2 import inspect
    r=rows[0];item,wh=r.item_code,r.warehouse
    if not frappe.db.get_value("Item",item,"has_batch_no") or frappe.db.get_value("Item",item,"has_serial_no"):fail()
    if frappe.db.exists(DOCTYPE,doc.name):fail()
    a=linked_allocations(doc.name)
    if len(a)!=1 or len(a[0].locations)!=1 or a[0].docstatus!=1:fail()
    l=a[0].locations[0]
    s=op.read(item,wh)
    loc=inspect(item,wh,include_evidence=True)["movement_evidence"]
    facts=[f for f in loc["facts"] if f["voucher_type"]=="Purchase Receipt" and f["voucher_no"]==doc.name]
    if len(facts)!=1 or len(facts[0]["entries"])!=1:fail()
    f=facts[0];e=f["entries"][0];q=quantity(e["qty"])
    if not e.get("batch") or e.get("serial") or q<=0 or q!=quantity(l.actual_qty) or q!=quantity(r.stock_qty) or f["source_row"]!=r.name or l.source_row!=r.name or l.source_document!=doc.name or l.source_doctype!=doc.doctype or l.item_code!=item or a[0].warehouse!=wh:fail()
    # No later or simultaneous unrelated movement may depend on this receipt.
    started=get_datetime(f["posting_datetime"])
    if any(get_datetime(x["posting_datetime"])>=started for x in loc["facts"] if x["ledger"]!=f["ledger"]) or any(get_datetime(x["completed_at"])>=started for x in loc["allocations"] if x["name"]!=l.name) or any(get_datetime(x["transferred_at"])>=started for x in loc["transfers"]):fail()
    for p,_,restoration,_ in op.generation_chain(item,wh):
        for history in (p["before_history"],p["after_history"]):
            if f["ledger"] in history["facts"] or l.name in history["allocations"]:fail()
    from qcmc_logic.physical_count_tracked_persistent_v2 import _pending_repost
    _pending_repost(frappe._dict(item=item,warehouse=wh),"commercial receipt cancellation")
    before=valuation(item,wh)
    batch=e["batch"];matches=[x for x in before["identities"] if x["batch"]==batch and not x["serial"]]
    if len(matches)!=1:fail()
    rate=matches[0]["rate"]
    if rate<=0 or abs(quantity(frappe.db.get_value("Stock Ledger Entry",f["ledger"],"stock_value_difference"))-q*rate)>Decimal("0.01"):fail()
    expected={(x["batch"],x["serial"],x["location"]):x["quantity"] for x in s["identity_balances"]}
    key=(batch,"",l.actual_location)
    if expected.get(key,0)<q:fail()
    expected[key]-=q
    bundle_id=frappe.db.get_value("Stock Ledger Entry",f["ledger"],"serial_and_batch_bundle")
    b=frappe.get_doc("Serial and Batch Bundle",bundle_id)
    if len(b.entries)!=1 or b.entries[0].batch_no!=batch or quantity(b.entries[0].qty)!=q or abs(quantity(b.entries[0].stock_value_difference)-q*rate)>Decimal("0.01"):fail()
    remaining={(x["batch"],x["serial"]):(x["quantity"],x["value"]) for x in before["identities"]}
    remaining[(batch,"")]=(matches[0]["quantity"]-q,matches[0]["value"]-q*rate)
    return {"item":item,"warehouse":wh,"receipt":doc.name,"actor":frappe.session.user,"allocation_row":l.name,"original_bundle":bundle_id,"original_entry":b.entries[0].name,"original_batch":batch,"original_qty":q,"original_value":q*rate,"expected_qty":before["quantity"]-q,"expected_value":before["stock_value"]-q*rate,"expected_locations":[[b,n,k,v] for (b,n,k),v in sorted(expected.items()) if v],"expected_identities":[[b,n,q,v] for (b,n),(q,v) in sorted(remaining.items()) if q],"publication":s["publication"]}

def finish(doc,p):
    if not p:return
    if p["receipt"]!=doc.name or p["actor"]!=frappe.session.user:fail()
    evidence=_evidence(doc.name)
    if (evidence["item"],evidence["warehouse"],evidence["allocation_row"])!=(p["item"],p["warehouse"],p["allocation_row"]):fail()
    b=evidence["bundles"][0]
    if b["name"]!=p["original_bundle"] or len(b["entries"])!=1:fail()
    e=b["entries"][0]
    if e["name"]!=p["original_entry"] or e["batch"]!=p["original_batch"] or e["serial"] or quantity(e["qty"])!=p["original_qty"] or abs(quantity(e["value"])-p["original_value"])>Decimal("0.01"):fail()
    body=_serialize({**p,"evidence":evidence})
    if len(body.encode())>4*1024*1024:fail()
    frappe.get_doc({"doctype":DOCTYPE,"receipt":doc.name,"item":p["item"],"warehouse":p["warehouse"],"actor":p["actor"],"payload_json":body,"payload_sha256":_digest(body),"recorded_at":now_datetime()}).insert(ignore_permissions=True)
    state=op.read(p["item"],p["warehouse"]);v=valuation(p["item"],p["warehouse"])
    if state["publication"]!=p["publication"] or v["quantity"]!=p["expected_qty"] or abs(v["stock_value"]-p["expected_value"])>Decimal("0.01") or [[r["batch"],r["serial"],r["location"],r["quantity"]] for r in state["identity_balances"]]!=p["expected_locations"]:raise ValueError("Commercial reversal did not restore exact physical and financial balances")
    if [[x["batch"],x["serial"],x["quantity"],x["value"]] for x in v["identities"]]!=p["expected_identities"]:raise ValueError("Commercial reversal changed unrelated identity valuation")
