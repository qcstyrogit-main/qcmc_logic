"""Immutable shortage publication manifest, including count-derived Pick Lists."""
from collections import defaultdict
from decimal import Decimal
import frappe
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_tracked_native_movement_v2 import serial_list

def footprint(d,pick):
    if d.doctype!="Stock Entry" or d.purpose!="Material Issue" or d.stock_entry_type!="Material Issue" or len(d.items)!=1 or pick.doctype!="Pick List" or pick.purpose!="Material Issue" or len(pick.locations)!=1 or d.pick_list!=pick.name:
        raise ValueError("Invalid tracked shortage voucher footprint")
    r=d.items[0];p=pick.locations[0]
    if r.item_code!=p.item_code or r.s_warehouse!=p.warehouse or r.location!=p.location or r.t_warehouse or quantity(r.transfer_qty)!=quantity(p.picked_qty) or r.stock_uom!=p.stock_uom:
        raise ValueError("Tracked issue and pick footprint mismatch")
    return {"voucher":d.name,"source_row":r.name,"pick":pick.name,"pick_row":p.name,"item":r.item_code,
        "warehouse":r.s_warehouse,"location":r.location,"qty":str(quantity(r.transfer_qty)),
        "expense_account":r.expense_account,"cost_center":r.cost_center,"stock_uom":r.stock_uom}

def bundle_check(name,doctype,voucher,row,f,batch,serial,docstatus):
    d=frappe.get_doc("Serial and Batch Bundle",name)
    # Native Pick List cancellation clears voucher_no, but retains the
    # original bundle name, detail row, item, warehouse and identities.
    voucher_matches=d.voucher_no==voucher or (docstatus==2 and doctype=="Pick List" and not d.voucher_no and d.docstatus==2 and d.is_cancelled)
    if d.item_code!=f["item"] or d.warehouse!=f["warehouse"] or d.voucher_type!=doctype or not voucher_matches or d.voucher_detail_no!=row:
        raise ValueError("Tracked shortage bundle reference mismatch")
    if docstatus==1 and (d.docstatus!=1 or d.is_cancelled or any(e.is_cancelled for e in d.entries)):
        raise ValueError("Tracked shortage active bundle invalid")
    if docstatus==2 and not (d.docstatus==2 or d.is_cancelled):
        raise ValueError("Tracked shortage cancelled bundle still active")
    if not d.entries or any((e.batch_no or "")!=batch or (e.serial_no or "")!=serial or quantity(e.qty)>=0 for e in d.entries) or sum((-quantity(e.qty) for e in d.entries),Decimal(0))!=quantity(f["qty"]):
        raise ValueError("Tracked shortage bundle identity mismatch")

def validate(p,status):
    refs=p["issues"]
    if not refs or len(refs)>100 or len({r["footprint"]["voucher"] for r in refs})!=len(refs) or len({r["footprint"]["pick"] for r in refs})!=len(refs):
        raise ValueError("Invalid tracked shortage publication manifest")
    for r in refs:
        f=r["footprint"]
        d=frappe.get_doc("Stock Entry",f["voucher"]);pick=frappe.get_doc("Pick List",f["pick"])
        if d.docstatus!=status or pick.docstatus!=status or footprint(d,pick)!=f or (f["item"],f["warehouse"])!=(p["item"],p["warehouse"]):
            raise ValueError("Tracked shortage native documents changed")
        if status==1:
            from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _verify_gl
            _verify_gl(d,quantity(r["value_delta"]))
        bundle_check(r["bundle"],"Stock Entry",d.name,f["source_row"],f,r["batch"],r["serial"],status)
        bundle_check(r["pick_bundle"],"Pick List",pick.name,f["pick_row"],f,r["batch"],r["serial"],status)
        ledger=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},
            fields=["item_code","warehouse","voucher_detail_no","serial_and_batch_bundle","actual_qty","stock_value_difference"])
        if status==1:
            if len(ledger)!=1 or (ledger[0].item_code,ledger[0].warehouse,ledger[0].voucher_detail_no,ledger[0].serial_and_batch_bundle)!=(f["item"],f["warehouse"],f["source_row"],r["bundle"]) or quantity(ledger[0].actual_qty)!=-quantity(f["qty"]) or abs(quantity(ledger[0].stock_value_difference)-quantity(r["value_delta"]))>Decimal("0.01"):
                raise ValueError("Tracked shortage publication ledger mismatch")
        else:
            if ledger:raise ValueError("Cancelled shortage still has active ledger")
            gl=defaultdict(Decimal)
            for g in frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},fields=["account","cost_center","debit","credit"]):
                gl[(g.account,g.cost_center or "")]+=quantity(g.debit)-quantity(g.credit)
            if any(abs(v)>Decimal("0.01") for v in gl.values()):raise ValueError("Cancelled shortage GL not restored")
    return True

def publish(session,actor,digest,decision_id,posted,refs,before_loc,before_value,*,persistent=False,predecessor=None):
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
    from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
    from qcmc_logic.physical_count_tracked_valuation_v2 import inspect
    from qcmc_logic.physical_count_tracked_operational_v2 import freeze_history
    if not pub.schema_ready():raise ValueError("Tracked publication schema required")
    _scope(session)
    issues=[]
    for (d,pick,ctx),ref in zip(posted,refs,strict=True):
        f=footprint(d,pick)
        issues.append({"footprint":f,"batch":ctx["batch"],"serial":ctx["serial"],
            "value_delta":str(ref["contract"]["value_delta"]),
            "bundle":frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},"serial_and_batch_bundle"),
            "pick_bundle":frappe.db.get_value("Pick List Item",f["pick_row"],"serial_and_batch_bundle")})
    current=ownership(session.item,session.warehouse,include_evidence=True)
    from frappe.utils import now_datetime
    p={"kind":"shortage","persistent":bool(persistent),"predecessor":predecessor,"session_id":session.name,"item":session.item,"warehouse":session.warehouse,"actor":actor,
        "review_digest":digest,"decision_id":decision_id,"issues":issues,
        "before":pub._snapshot(before_loc,before_value),"after":pub._snapshot(current,inspect(session.item,session.warehouse)),
        "before_history":freeze_history(before_loc["movement_evidence"]),"after_history":freeze_history(current["movement_evidence"]),
        "checkpoint_at":str(now_datetime())}
    validate(p,1)
    return pub._insert(pub.PUBLICATION,p)

def restore(session,actor,*,persistent_reason=None):
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
    from frappe.utils import now_datetime
    p,sha=pub._load(pub.PUBLICATION,session.name)
    if persistent_reason is None:_scope(session)
    else:
        from qcmc_logic.physical_count_tracked_persistent_v2 import assert_released
        assert_released(session,p,sha)
    validate(p,2)
    return pub._insert(pub.RESTORATION,{"session_id":session.name,"item":session.item,"warehouse":session.warehouse,
        "actor":actor,"publication_sha256":sha,"restored":p["before"],"checkpoint_at":str(now_datetime()),"kind":"shortage",
        "reason":persistent_reason})
