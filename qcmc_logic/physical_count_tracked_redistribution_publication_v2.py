"""Audited location-only publication and restoration."""
from collections import defaultdict
from decimal import Decimal
import frappe
from frappe.utils import now_datetime
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_tracked_native_movement_v2 import serial_list

def footprint(d,t):
    if d.purpose!="Material Transfer" or d.stock_entry_type!="Material Transfer" or len(d.items)!=1 or t.stock_entry!=d.name:raise ValueError("Redistribution document footprint mismatch")
    r=d.items[0]
    if (r.item_code,r.s_warehouse,r.t_warehouse,r.location,r.to_location,quantity(r.transfer_qty),r.stock_uom)!=(t.item_code,t.warehouse,t.warehouse,t.source_location,t.target_location,quantity(t.quantity),t.uom):raise ValueError("Redistribution pair mismatch")
    return {"stock_entry":d.name,"location_transfer":t.name,"row":r.name,"item":t.item_code,"warehouse":t.warehouse,"source":t.source_location,"target":t.target_location,"qty":str(quantity(t.quantity)),"batch":t.batch_no or "","serials":serial_list(t.serial_nos),"uom":t.uom,"request_id":t.request_id,"transferred_at":str(t.transferred_at)}

def ledger(d):
    return frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},fields=["name","actual_qty","stock_value_difference","serial_and_batch_bundle","voucher_detail_no","item_code","warehouse","location"],order_by="actual_qty asc")

def validate(p,status):
    refs=p["transfers"]
    if not refs or len(refs)>100 or len({r["footprint"]["stock_entry"] for r in refs})!=len(refs) or len({r["footprint"]["location_transfer"] for r in refs})!=len(refs):raise ValueError("Invalid redistribution manifest")
    for r in refs:
        f=r["footprint"];d=frappe.get_doc("Stock Entry",f["stock_entry"]);t=frappe.get_doc("Location Transfer",f["location_transfer"])
        if d.docstatus!=status or t.docstatus!=status or footprint(d,t)!=f or (f["item"],f["warehouse"])!=(p["item"],p["warehouse"]):raise ValueError("Redistribution publication footprint changed")
        rows=ledger(d)
        if status==1 and [dict(x) for x in rows]!=r["ledger"]:raise ValueError("Redistribution ledger changed")
        if status==2 and rows:raise ValueError("Cancelled redistribution retains active ledger")
        for leg in r["ledger"]:
            b=frappe.get_doc("Serial and Batch Bundle",leg["serial_and_batch_bundle"])
            if b.item_code!=f["item"] or b.warehouse!=f["warehouse"] or b.voucher_type!="Stock Entry" or b.voucher_no!=d.name or b.voucher_detail_no!=f["row"]:raise ValueError("Redistribution bundle reference mismatch")
            if status==1 and (b.docstatus!=1 or b.is_cancelled) or status==2 and not (b.docstatus==2 or b.is_cancelled):raise ValueError("Redistribution bundle status mismatch")
            entries=b.entries
            if not entries or any((e.batch_no or "")!=f["batch"] for e in entries) or sorted(e.serial_no for e in entries if e.serial_no)!=sorted(f["serials"]) or sum((quantity(e.qty) for e in entries),Decimal(0))!=quantity(leg["actual_qty"]):raise ValueError("Redistribution bundle identity mismatch")
        totals=defaultdict(Decimal)
        for g in frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},fields=["account","cost_center","debit","credit"]):totals[(g.account,g.cost_center or "")]+=quantity(g.debit)-quantity(g.credit)
        if any(abs(v)>Decimal("0.01") for v in totals.values()):raise ValueError("Redistribution GL mismatch")

def publish(s,actor,digest,decision_id,posted,before_loc,before,*,persistent=False,predecessor=None):
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic.physical_count_tracked_operational_v2 import freeze_history
    from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
    from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
    _scope(s)
    current=ownership(s.item,s.warehouse,include_evidence=True)
    p={"kind":"redistribution","persistent":persistent,"predecessor":predecessor,"session_id":s.name,"item":s.item,"warehouse":s.warehouse,"actor":actor,
        "review_digest":digest,"decision_id":decision_id,"transfers":[{"footprint":footprint(d,t),"ledger":[dict(r) for r in ledger(d)]} for d,t,ctx in posted],
        "before":pub._snapshot(before_loc,before),"after":pub._snapshot(current,valuation(s.item,s.warehouse)),
        "before_history":freeze_history(before_loc["movement_evidence"]),"after_history":freeze_history(current["movement_evidence"]),"checkpoint_at":str(now_datetime())}
    validate(p,1)
    return pub._insert(pub.PUBLICATION,p)

def restore(s,actor,reason=None):
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
    p,sha=pub._load(pub.PUBLICATION,s.name)
    if reason is None:_scope(s)
    else:
        from qcmc_logic.physical_count_tracked_persistent_v2 import assert_released
        assert_released(s,p,sha)
    validate(p,2)
    return pub._insert(pub.RESTORATION,{"kind":"redistribution","session_id":s.name,"item":s.item,"warehouse":s.warehouse,"actor":actor,
        "publication_sha256":sha,"restored":p["before"],"checkpoint_at":str(now_datetime()),"reason":reason})
