"""Cost Accounting review projections and immutable correction history.

All quantities use stock UOM. Location totals aggregate tag counts; corrections
are location-total overrides, not edits to original per-tag events. No posting.
"""
from decimal import Decimal
import json

import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic.physical_count_baseline_v2 import _verify, _digest, _serialize, DOCTYPE as BASELINE
from qcmc_logic.physical_count_transactions_v2 import CountIdentity, apply_batch, corrected_count
from qcmc_logic.inventory_balance_v2 import quantity, integrity
from qcmc_logic.physical_count_review_v2 import review_item
from qcmc_logic.patches.add_physical_count_v2_correction import DOCTYPE


def _participants(reconciliation):
    result={r.scanner_user for r in sessions._sessions(reconciliation)}
    rows=frappe.db.sql("select distinct recorded_by from "+sessions._table(journal.DOCTYPE)
        +" where reconciliation=%s for update",(reconciliation,))
    from qcmc_logic.physical_count_location_inspection_v2 import participants
    return result|{r[0] for r in rows}|participants(reconciliation)


def _context(reconciliation):
    actor=sessions._actor("Stock Manager")
    registry._require_enabled()
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    doc.check_permission("write")
    doc=sessions._context(reconciliation,doc.set_warehouse,draft=False)
    if doc.workflow_state!="For Recon":
        raise ValueError("Cost Accounting review requires For Recon")
    if actor in _participants(reconciliation):
        raise frappe.PermissionError("Independent Stock Manager required")
    active=[r for r in registry._active_rows(doc.set_warehouse) if r.reconciliation==doc.name]
    scope=registry._read_scope(active[0])
    base=frappe.db.get_value(BASELINE,{"reservation":active[0].name},
        ["reservation","warehouse","captured_at","snapshot_json","snapshot_sha256"],as_dict=True)
    if not base:
        raise ValueError("Baseline snapshot required")
    snapshot=_verify(base)
    if snapshot["reconciliation"]!=doc.name or snapshot["warehouse"]!=doc.set_warehouse:
        raise ValueError("Baseline identity mismatch")
    from qcmc_logic.physical_count_scope_v2 import CountScope
    frozen=CountScope.from_payload(snapshot["warehouse"],snapshot["mode"],snapshot["selectors"])
    if frozen!=scope:
        raise ValueError("Baseline scope mismatch")
    return doc,scope,snapshot


def _original(reconciliation,scope):
    rows=frappe.db.sql("select event_id,event_json,event_sha256,sequence_no from "
        +sessions._table(journal.DOCTYPE)+" where reconciliation=%s order by sequence_no for update",
        (reconciliation,),as_dict=True)
    balances,history={},{}
    for seq,row in enumerate(rows,1):
        if row.sequence_no!=seq or _digest(row.event_json)!=row.event_sha256:
            raise ValueError("Journal checksum or sequence mismatch")
        payload=json.loads(row.event_json)
        identity=CountIdentity(**payload["identity"])
        event=payload["event"]
        if event["event_id"]!=row.event_id:
            raise ValueError("Journal event identity mismatch")
        balances,history,_=apply_batch([(identity,event)],balances,history,scope)
    result={}
    for key,value in balances.items():
        k=(key.item,key.location)
        result[k]=result.get(k,Decimal(0))+value
    return result,len(rows)


def _corrections(reconciliation,original,scope):
    rows=frappe.db.sql("select correction_id,correction_json,correction_sha256,sequence_no,reviewed_by,reviewed_at from "
        +sessions._table(DOCTYPE)+" where reconciliation=%s order by sequence_no for update",
        (reconciliation,),as_dict=True)
    effective=dict(original)
    latest={}
    history={}
    for seq,row in enumerate(rows,1):
        if row.sequence_no!=seq or _digest(row.correction_json)!=row.correction_sha256:
            raise ValueError("Correction checksum or sequence mismatch")
        payload=json.loads(row.correction_json)
        key=(payload["item"],payload["location"])
        if payload["correction_id"]!=row.correction_id or not scope.covers(scope.warehouse,*key):
            raise ValueError("Correction identity mismatch")
        if payload["previous"]!=_str(effective.get(key)):
            raise ValueError("Correction previous count mismatch")
        effective[key]=corrected_count(0,payload["quantity"],payload["reason"])
        latest[key]={**payload,"reviewed_by":row.reviewed_by,"reviewed_at":str(row.reviewed_at)}
        history[row.correction_id]=payload
    return effective,latest,history


def _str(value):
    return None if value is None else format(quantity(value).normalize(),"f")


def project(scope,snapshot,original,effective,latest):
    """Read-only cutoff comparison; never authorizes posting."""
    details=[]; main=[]; blockers=[]
    for item,data in sorted(snapshot["items"].items()):
        baseline={loc:quantity(q) for loc,q in data["locations"].items()}
        book=quantity(data["ledger"]["quantity"])
        rate=quantity(data["ledger"]["valuation_rate"])
        counts={loc:q for (sku,loc),q in effective.items() if sku==item}
        report=review_item(scope,item,book,baseline,counts)
        for code in report["blockers"]:
            blockers.append({"item":item,"code":code})
        for loc in sorted(set(baseline)|set(counts)):
            if not scope.covers(scope.warehouse,item,loc):
                continue
            before=baseline.get(loc,Decimal(0))
            raw=original.get((item,loc))
            final=effective.get((item,loc))
            delta=None if final is None else final-before
            details.append({"item":item,"location":loc,"baseline":_str(before),
                "original":_str(raw),"approved":_str(final),
                "correction":latest.get((item,loc)),
                "variance":_str(delta),"estimated_value":_str(delta*rate) if delta is not None else None})
        state=integrity(book,baseline)
        plan=report["plan"]
        variances=[q-baseline.get(loc,Decimal(0)) for loc,q in counts.items()
                   if scope.covers(scope.warehouse,item,loc)]
        shortage=sum((-q for q in variances if q<0),Decimal(0))
        excess=sum((q for q in variances if q>0),Decimal(0))
        main.append({"item":item,"warehouse":scope.warehouse,"warehouse_qty":_str(book),
            "counted_locations":len(counts),"location_shortage":_str(shortage),
            "location_excess":_str(excess),"estimated_shortage_value":_str(shortage*rate),
            "estimated_excess_value":_str(excess*rate),
            "valuation_rate":_str(rate),"positive_locations":_str(state["positive_qty"]),
            "negative_locations":_str(state["negative_qty"]),"overallocated":_str(state["overallocated_qty"]),
            "unallocated":_str(state["unallocated_qty"]),"missing_count":len(report["missing_locations"]),
            "target_qty":_str(plan["target_qty"]) if plan else None,
            "warehouse_delta":_str(plan["warehouse_delta"]) if plan else None})
    for item in sorted({i for i,l in effective}-set(snapshot["items"])):
        blockers.append({"item":item,"code":"ITEM_NOT_IN_BASELINE"})
    return {"details":details,"main_items":main,"blockers":blockers,
        "diagnostic_only":True,"posting_authorized":False}


@frappe.whitelist()
def availability(reconciliation):
    if not registry._enabled() or "Stock Manager" not in frappe.get_roles():
        return {"available":False}
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    doc.check_permission("read")
    return {"available":bool(doc.docstatus==0 and doc.workflow_state=="For Recon"
        and frappe.db.exists(registry.DOCTYPE,{"reconciliation":doc.name,"reservation_state":"Active"})
        and frappe.has_permission("Stock Reconciliation","write",doc=doc))}


@frappe.whitelist()
def review(reconciliation):
    doc,scope,snapshot=_context(reconciliation)
    original,events=_original(doc.name,scope)
    effective,latest,history=_corrections(doc.name,original,scope)
    return {**project(scope,snapshot,original,effective,latest),"event_count":events,
            "correction_count":len(history),"cutoff":snapshot["captured_at"]}


@frappe.whitelist(methods=["POST"])
def record_correction(reconciliation,correction_id,item,location,expected_previous,approved_quantity,reason):
    doc,scope,snapshot=_context(reconciliation)
    correction_id=sessions._uuid(correction_id)
    if item not in snapshot["items"] or not scope.covers(scope.warehouse,item,location):
        raise ValueError("Correction outside captured item scope")
    if not frappe.db.exists("Storage Location",{"name":location,"custom_warehouse":scope.warehouse,"disabled":0,"is_group":0}):
        raise ValueError("Active leaf Storage Location required")
    original,events=_original(doc.name,scope)
    effective,latest,history=_corrections(doc.name,original,scope)
    key=(item,location)
    previous=None if expected_previous is None or expected_previous=="" else quantity(expected_previous)
    if approved_quantity is None or (isinstance(approved_quantity,str) and not approved_quantity.strip()):
        raise ValueError("Explicit corrected quantity required")
    approved=corrected_count(0,approved_quantity,reason)
    uom=frappe.db.get_value("Item",item,"stock_uom")
    if frappe.db.get_value("UOM",uom,"must_be_whole_number") and approved!=approved.to_integral_value():
        raise ValueError("Stock UOM requires whole numbers")
    payload={"correction_id":correction_id,"item":item,"location":location,
        "previous":_str(previous),"quantity":_str(approved),"reason":reason.strip(),
        "kind":"Missed Count" if key not in original else "Correction"}
    if correction_id in history:
        if history[correction_id]!=payload:
            raise ValueError("Correction ID reused with different content")
        return {"recorded":False,"replayed":True}
    if previous!=effective.get(key):
        raise ValueError("Count changed; refresh before correcting")
    encoded=_serialize(payload)
    frappe.get_doc({"doctype":DOCTYPE,"correction_id":correction_id,"reconciliation":doc.name,
        "sequence_no":len(history)+1,"correction_json":encoded,"correction_sha256":_digest(encoded),
        "reviewed_by":frappe.session.user,"reviewed_at":now_datetime()}).insert(ignore_permissions=True)
    return {"recorded":True,"replayed":False}
