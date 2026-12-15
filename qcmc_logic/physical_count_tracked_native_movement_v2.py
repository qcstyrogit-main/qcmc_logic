"""Verify identity-exact paired same-warehouse native transfer legs."""
from collections import defaultdict
from decimal import Decimal
from frappe.utils import get_datetime
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON

def serial_list(raw):
    import json
    raw=raw or ""
    if isinstance(raw,str):
        try: result=json.loads(raw) if raw.startswith("[") else raw.replace(",","\n").splitlines()
        except ValueError as exc:raise ValueError("Invalid serial transfer list") from exc
    else:result=raw
    if not isinstance(result,list) or any(not isinstance(s,str) or not s.strip() for s in result):
        raise ValueError("Invalid serial transfer list")
    result=[s.strip() for s in result]
    if len(set(result))!=len(result):raise ValueError("Duplicate serial transfer identity")
    return result

def identity_map(row):
    result=defaultdict(Decimal)
    for e in row["entries"]:
        result[(e.get("batch") or "",e.get("serial") or "")]+=abs(quantity(e["qty"]))
    return dict(result)

def match(facts,transfers,*,batch_required,serial_required,stock_uom):
    """Return consumed SLE names; linked transfer is replayed exactly once."""
    consumed=set()
    seen=set()
    for t in transfers:
        voucher=t.get("stock_entry")
        if not voucher:continue
        if voucher in seen:raise ValueError("Duplicate tracked transfer voucher")
        seen.add(voucher)
        q=quantity(t["quantity"]);b=t.get("batch_no") or ""
        serials=serial_list(t.get("serial_nos"))
        if t["docstatus"]!=1 or t["uom"]!=stock_uom or q<=0 or bool(b)!=batch_required or not t["transferred_at"] or not t["source_location"] or not t["target_location"] or t["source_location"]==t["target_location"]:
            raise ValueError("Invalid linked tracked transfer")
        if serial_required and len(serials)!=q or not serial_required and serials:
            raise ValueError("Linked transfer serial quantity mismatch")
        rows=[r for r in facts if r["voucher_type"]=="Stock Entry" and r["voucher_no"]==voucher]
        if len(rows)!=2:raise ValueError("Linked transfer requires exactly two native ledger legs")
        out=[r for r in rows if quantity(r["actual_qty"])<0]
        inc=[r for r in rows if quantity(r["actual_qty"])>0]
        if len(out)!=1 or len(inc)!=1:raise ValueError("Linked transfer direction mismatch")
        a,z=out[0],inc[0]
        expected={(b,s):Decimal(1) for s in serials} if serial_required else {(b,""):q}
        if not a["source_row"] or a["source_row"]!=z["source_row"] or quantity(a["actual_qty"])!=-q or quantity(z["actual_qty"])!=q or a["location"]!=t["source_location"] or z["location"]!=t["target_location"]:
            raise ValueError("Linked transfer ledger location or quantity mismatch")
        if identity_map(a)!=expected or identity_map(z)!=expected:
            raise ValueError("Linked transfer native identity mismatch")
        if get_datetime(a["posting_datetime"])!=get_datetime(z["posting_datetime"]) or get_datetime(t["transferred_at"])<get_datetime(z["posting_datetime"]):
            raise ValueError("Linked transfer timing mismatch")
        # Replay at the native posting time, not a later audit timestamp.
        t["native_movement_time"]=a["posting_datetime"]
        consumed.update([a["ledger"],z["ledger"]])
    return consumed

def verify_material_issue(fact,item,warehouse):
    """Single-row, single-location material issue; no split-pick inference."""
    import frappe
    d=frappe.get_doc("Stock Entry",fact["voucher_no"])
    if d.docstatus!=1 or d.purpose!="Material Issue" or d.stock_entry_type!="Material Issue":
        return None
    if len(d.items)!=1 or not d.pick_list:
        raise ValueError("Tracked issue requires exact single-row, single-location pick")
    row=d.items[0]
    q=-quantity(fact["actual_qty"])
    if row.name!=fact["source_row"] or row.item_code!=item or row.s_warehouse!=warehouse or row.t_warehouse or quantity(row.transfer_qty)!=q:
        raise ValueError("Tracked issue native detail mismatch")
    pick=frappe.get_doc("Pick List",d.pick_list)
    if pick.docstatus!=1 or pick.purpose!="Material Issue" or pick.company!=d.company or len(pick.locations)!=1:
        raise ValueError("Tracked issue pick is ambiguous or not submitted")
    p=pick.locations[0]
    if p.item_code!=item or p.warehouse!=warehouse or not p.location or quantity(p.picked_qty)!=q or p.stock_uom!=row.stock_uom:
        raise ValueError("Tracked issue pick footprint mismatch")
    if frappe.db.exists("Stock Entry",{"pick_list":pick.name,"name":["!=",d.name],"docstatus":["!=",2]}):
        raise ValueError("Tracked issue pick reused")
    if fact["location"] and fact["location"]!=p.location:
        raise ValueError("Tracked issue dimension differs from pick")
    if not p.serial_and_batch_bundle:
        raise ValueError("Tracked issue pick requires a native identity bundle")
    bundle=frappe.get_doc("Serial and Batch Bundle",p.serial_and_batch_bundle)
    if bundle.docstatus!=1 or bundle.is_cancelled or bundle.item_code!=item or bundle.warehouse!=warehouse or bundle.voucher_type!="Pick List" or bundle.voucher_no!=pick.name or bundle.voucher_detail_no!=p.name:
        raise ValueError("Tracked issue pick bundle identity mismatch")
    if any(e.is_cancelled for e in bundle.entries):
        raise ValueError("Cancelled pick identity evidence")
    identities=identity_map({"entries":[{"batch":e.batch_no,"serial":e.serial_no,"qty":e.qty} for e in bundle.entries]})
    if identities!=identity_map(fact):
        raise ValueError("Picked and issued native identities differ")
    return p.location
