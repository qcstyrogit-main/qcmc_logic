"""Native serial/batch ledger identity audit, diagnostic only.

Bundle evidence is kept distinct from the untracked legacy location reader.
An absent SLE location remains unallocated; allocation rows do not prove
serial/batch identity. Never infer identities or enable tracked posting.
"""
from collections import defaultdict
from decimal import Decimal
import frappe
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON

def aggregate(rows,book,*,batch_required,serial_required):
    quantities=defaultdict(lambda:Decimal(0))
    used=set()
    for row in rows:
        sle=str(row["ledger"])
        entries=row["entries"]
        if not entries:
            raise ValueError("Native identity evidence missing: "+sle)
        total=Decimal(0)
        for e in entries:
            ident=(str(e.get("batch") or ""),str(e.get("serial") or ""))
            if bool(ident[0])!=batch_required or bool(ident[1])!=serial_required:
                raise ValueError("Invalid tracked identity: "+sle)
            q=quantity(e["qty"])
            if not q or (serial_required and abs(q)!=1):
                raise ValueError("Invalid tracked quantity: "+sle)
            if q*quantity(row["actual_qty"])<=0:
                raise ValueError("Bundle direction differs from ledger")
            key=(sle,ident[1]) if serial_required else None
            if key and key in used: raise ValueError("Duplicate serial in ledger bundle")
            if key: used.add(key)
            quantities[(ident[0],ident[1],row.get("location") or "")]+=q
            total+=q
        if abs(total-quantity(row["actual_qty"]))>EPSILON:
            raise ValueError("Bundle quantity differs from ledger")
    if abs(sum(quantities.values(),Decimal(0))-quantity(book))>EPSILON:
        raise ValueError("Tracked totals disagree with warehouse ledger")
    serial_totals=defaultdict(lambda:Decimal(0))
    for (b,s,l),q in quantities.items():
        if s: serial_totals[s]+=q
    if any(q not in (0,1) for q in serial_totals.values()):
        raise ValueError("Invalid serial ownership quantity")
    return {"warehouse_qty":quantity(book),
        "identity_balances":[{"batch":b,"serial":s,"location":l or None,"quantity":q}
            for (b,s,l),q in sorted(quantities.items())],
        "unassigned_signed_qty":sum((q for (b,s,l),q in quantities.items() if not l),Decimal(0)),
        "negative_identity_balances":any(q<0 for q in quantities.values()),
        "location_identity_verified":all(l or not q for (b,s,l),q in quantities.items()) and not any(q<0 for q in quantities.values()),
        "diagnostic_only":True,"posting_authorized":False}

def native_facts(item,warehouse):
    if frappe.local.site!="erp.qcstyro.local":
        raise frappe.PermissionError("Local tracked identity audit only")
    meta=frappe.db.get_value("Item",item,["has_batch_no","has_serial_no"],as_dict=True)
    if not meta or not (meta.has_batch_no or meta.has_serial_no):
        raise ValueError("Tracked item required")
    if not frappe.db.exists("Warehouse",warehouse):
        raise ValueError("Unknown warehouse")
    rows=frappe.get_all("Stock Ledger Entry",filters={"item_code":item,"warehouse":warehouse,"is_cancelled":0},
        fields=["name","actual_qty","qty_after_transaction","location","serial_and_batch_bundle","batch_no","serial_no",
            "voucher_type","voucher_no","voucher_detail_no","posting_datetime"],
        order_by="posting_datetime asc, creation asc, name asc",limit_page_length=20001)
    if len(rows)>20000: raise ValueError("Tracked evidence limit exceeded")
    facts=[]
    seen=set()
    for r in rows:
        if not quantity(r.actual_qty): continue
        entries=[]
        if r.serial_and_batch_bundle:
            if r.serial_and_batch_bundle in seen: raise ValueError("Bundle reused across ledger entries")
            seen.add(r.serial_and_batch_bundle)
            b=frappe.get_doc("Serial and Batch Bundle",r.serial_and_batch_bundle)
            if (b.docstatus!=1 or b.is_cancelled or b.item_code!=item or b.warehouse!=warehouse
                or b.voucher_type!=r.voucher_type or b.voucher_no!=r.voucher_no or b.voucher_detail_no!=r.voucher_detail_no):
                raise ValueError("Native bundle identity mismatch")
            for e in b.entries:
                if e.is_cancelled or (e.item_code and e.item_code!=item) or (e.warehouse and e.warehouse!=warehouse):
                    raise ValueError("Native bundle row identity mismatch")
                entries.append({"batch":e.batch_no,"serial":e.serial_no,"qty":e.qty})
        elif meta.has_serial_no:
            from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos
            entries=[{"batch":r.batch_no,"serial":s,"qty":1 if r.actual_qty>0 else -1}
                     for s in get_serial_nos(r.serial_no or "")]
        elif r.batch_no:
            entries=[{"batch":r.batch_no,"qty":r.actual_qty}]
        for e in entries:
            if e.get("batch") and frappe.db.get_value("Batch",e["batch"],"item")!=item:
                raise ValueError("Batch does not belong to item")
            if e.get("serial"):
                serial=frappe.db.get_value("Serial No",e["serial"],["item_code","batch_no"],as_dict=True)
                if not serial or serial.item_code!=item or (meta.has_batch_no and serial.batch_no!=e.get("batch")):
                    raise ValueError("Serial does not belong to item/batch")
        if r.location and not frappe.db.exists("Storage Location",{"name":r.location,"custom_warehouse":warehouse,"disabled":0,"is_group":0}):
            raise ValueError("Invalid dimensional ledger location")
        facts.append({"ledger":r.name,"actual_qty":r.actual_qty,"location":r.location,"entries":entries,
            "voucher_type":r.voucher_type,"voucher_no":r.voucher_no,"source_row":r.voucher_detail_no,
            "posting_datetime":r.posting_datetime})
    book=rows[-1].qty_after_transaction if rows else 0
    flags={"batch_required":bool(meta.has_batch_no),"serial_required":bool(meta.has_serial_no)}
    return facts,book,flags

def inspect(item,warehouse):
    facts,book,flags=native_facts(item,warehouse)
    result=aggregate(facts,book,**flags)
    # Native dimensional evidence alone cannot certify current location
    # ownership after custom allocations, transfers, or legacy counts.
    result["location_identity_verified"]=False
    result["scope"]="native_ledger_identity_only"
    return result
