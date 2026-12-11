"""Read-only V2 reconciliation progress and controlled export.

Coverage is measured against captured item/location pairs, not the entire
warehouse. Unseen offline work is not measurable; reported pending is an
attestation. Financial fields are visible only to an independent Stock Manager
after forwarding. No close, reservation or count mutation is performed.
"""
from collections import Counter, defaultdict
from io import BytesIO
import json

import frappe
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic.api import physical_count_cost_review_v2 as review
from qcmc_logic.physical_count_baseline_v2 import _verify, _digest, DOCTYPE as BASELINE
from qcmc_logic.physical_count_scope_v2 import CountScope
from qcmc_logic.physical_count_transactions_v2 import CountIdentity, apply_batch
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.utils import check_warehouse_access
from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE as AUDIT


def _authorized_doc(reconciliation):
    registry._require_enabled()
    actor=frappe.session.user
    roles=set(frappe.get_roles(actor))
    if actor=="Guest" or not roles.intersection({"Stock User","Stock Manager"}):
        raise frappe.PermissionError("Stock User or Stock Manager required")
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    doc.check_permission("read")
    if not doc.custom_physical_count or not doc.set_warehouse:
        raise ValueError("Physical Count required")
    if not check_warehouse_access(actor,doc.set_warehouse):
        raise frappe.PermissionError("Warehouse access denied")
    return doc,actor,roles


def _reservation(doc):
    registry._lock_warehouse(doc.set_warehouse)
    rows=frappe.db.sql("select name,reconciliation,warehouse,count_mode,scope_json,reservation_state,reserved_at,reserved_by from "
        +sessions._table(registry.DOCTYPE)+" where reconciliation=%s for update",
        (doc.name,),as_dict=True)
    if len(rows)!=1 or rows[0].warehouse!=doc.set_warehouse:
        raise ValueError("Matching V2 reservation required")
    return rows[0]


def _events(reconciliation,scope):
    rows=frappe.db.sql("select event_id,event_json,event_sha256,sequence_no,recorded_by from "
        +sessions._table(journal.DOCTYPE)+" where reconciliation=%s order by sequence_no limit 10001 for update",
        (reconciliation,),as_dict=True)
    if len(rows)>10000:
        raise ValueError("Dashboard event limit exceeded; paged reporting required")
    entries=[]; source=Counter(); actors=set(); event_ids=set()
    for seq,row in enumerate(rows,1):
        if row.sequence_no!=seq or _digest(row.event_json)!=row.event_sha256:
            raise ValueError("Journal checksum or sequence mismatch")
        payload=json.loads(row.event_json)
        identity=CountIdentity(**payload["identity"])
        event=payload["event"]
        if event["event_id"]!=row.event_id or row.event_id in event_ids:
            raise ValueError("Journal identity mismatch")
        entries.append((identity,event))
        event_ids.add(row.event_id)
        source[event["source"]]+=1
        actors.add(row.recorded_by)
    balances,_,_=apply_batch(entries,{}, {},scope)
    totals=defaultdict(lambda:quantity(0))
    for key,value in balances.items():
        totals[(key.item,key.location)]+=value
    return dict(totals),dict(source),actors,event_ids


def progress(scope,snapshot,original,effective):
    """Do not treat uncounted or additional pairs as baseline confirmations."""
    known=set()
    if snapshot is not None:
        known={(item,loc) for item,data in snapshot["items"].items() for loc in data["locations"]
               if scope.covers(scope.warehouse,item,loc)}
        known.update((s.item,s.location) for s in scope.selectors
                     if s.item in snapshot["items"] and s.location is not None)
    valid={key for key in effective if scope.covers(scope.warehouse,*key)}
    counted=known & valid
    by_location=defaultdict(lambda:{"expected_pairs":0,"counted_pairs":0,"additional_pairs":0})
    for item,loc in known:
        by_location[loc]["expected_pairs"]+=1
        if (item,loc) in counted:
            by_location[loc]["counted_pairs"]+=1
    for item,loc in valid-known:
        by_location[loc]["additional_pairs"]+=1
    rows=[]
    for loc,state in sorted(by_location.items()):
        n=state["expected_pairs"]
        c=state["counted_pairs"]
        rows.append({"location":loc,**state,"status":
            "Additional only" if not n else "Complete" if c==n else "Partial" if c else "Uncounted"})
    return {"baseline_available":snapshot is not None,
        "expected_pairs":len(known) if snapshot is not None else None,
        "counted_pairs":len(counted) if snapshot is not None else None,
        "uncounted_pairs":len(known-counted) if snapshot is not None else None,
        "coverage_percent":round(100*len(counted)/len(known),2) if known else None,
        "original_pairs":len(set(original)&valid),
        "additional_pairs":len(valid-known) if snapshot is not None else None,
        "out_of_scope_pairs":len(set(effective)-valid),
        "locations":rows,"scope_pairs":[{"item":i,"location":l,"counted":(i,l) in valid,
             "captured":(i,l) in known} for i,l in sorted(known|valid)]}


def _scanner_summary(rows,event_ids):
    result=[]; seen=set()
    for row in rows:
        ids=json.loads(row.acknowledged_json or "[]")
        if not isinstance(ids,list) or len(set(ids))!=len(ids) or seen.intersection(ids) or not set(ids)<=event_ids:
            raise ValueError("Scanner acknowledgment journal mismatch")
        seen.update(ids)
        result.append({"session":row.name,"device":row.device_id,"state":row.session_state,
            "reported_pending":row.reported_pending,"acknowledged_count":len(ids),
            "last_sync":str(row.last_sync_at) if row.last_sync_at else None})
    return {"sessions":result,"total":len(result),
        "finalized":sum(r["state"]=="Finalized" for r in result),
        "reported_pending":sum(r["reported_pending"] or 0 for r in result),
        "unfinalized":sum(r["state"]!="Finalized" for r in result),
        "blockers":sessions.readiness(rows),"pending_is_client_reported":True}


@frappe.whitelist()
def availability(reconciliation):
    if not registry._enabled() or not set(frappe.get_roles()).intersection({"Stock User","Stock Manager"}):
        return {"available":False}
    doc,actor,roles=_authorized_doc(reconciliation)
    return {"available":bool(frappe.db.exists(registry.DOCTYPE,{"reconciliation":doc.name}))}


@frappe.whitelist()
def dashboard(reconciliation):
    doc,actor,roles=_authorized_doc(reconciliation)
    reservation=_reservation(doc)
    # Read parent state after acquiring the same mutex used by V2 writers.
    parents=frappe.db.sql("select workflow_state,docstatus,set_warehouse from "
        +sessions._table("Stock Reconciliation")+" where name=%s for update",(doc.name,),as_dict=True)
    if len(parents)!=1 or parents[0].set_warehouse!=reservation.warehouse:
        raise ValueError("Reconciliation changed")
    parent=parents[0]
    scope=registry._read_scope(reservation)
    base=frappe.db.sql("select reservation,warehouse,captured_at,snapshot_json,snapshot_sha256 from "
        +sessions._table(BASELINE)+" where reservation=%s for update",(reservation.name,),as_dict=True)
    snapshot=_verify(base[0]) if base else None
    if snapshot:
        frozen=CountScope.from_payload(snapshot["warehouse"],snapshot["mode"],snapshot["selectors"])
        if snapshot["reconciliation"]!=doc.name or frozen!=scope:
            raise ValueError("Baseline scope mismatch")
    original,sources,actors,event_ids=_events(doc.name,scope)
    effective,latest,history=review._corrections(doc.name,original,scope)
    scanner_rows=sessions._sessions(doc.name)
    from qcmc_logic.physical_count_location_inspection_v2 import participants as inspection_participants,inspect as inspect_locations
    participants=actors|{r.scanner_user for r in scanner_rows}|inspection_participants(doc.name)
    financial="Stock Manager" in roles and actor not in participants and parent.workflow_state in ("For Recon","Close Inventory")
    result={"reconciliation":doc.name,"warehouse":scope.warehouse,"company":doc.company,
        "workflow_state":parent.workflow_state,"docstatus":parent.docstatus,
        "mode":scope.mode.value,"reservation_state":reservation.reservation_state,
        "reserved_at":str(reservation.reserved_at),"cutoff":snapshot["captured_at"] if snapshot else None,
        "progress":progress(scope,snapshot,original,effective),
        "event_sources":sources,"event_count":len(event_ids),"correction_count":len(history),
        "scanner":_scanner_summary(scanner_rows,event_ids),"financial_visible":financial,
        "diagnostic_only":True,"posting_authorized":False,
        "coverage_basis":"Captured scope pairs only; not full warehouse coverage"}
    if snapshot and snapshot.get("full_warehouse_manifest"):
        result["location_inspections"]=inspect_locations(snapshot,effective)
    if financial:
        result["financial"]=review.project(scope,snapshot,original,effective,latest) if snapshot else None
        result["currency"]=frappe.db.get_value("Company",doc.company,"default_currency")
        audit=frappe.db.get_value(AUDIT,{"reconciliation":doc.name},["name","native_voucher","close_state","plan_json","plan_sha256"],as_dict=True)
        if audit:
            if _digest(audit.plan_json)!=audit.plan_sha256:
                raise ValueError("Close audit checksum mismatch")
            result["close_audit"]={"name":audit.name,"state":audit.close_state}
            if audit.native_voucher:
                voucher=frappe.get_doc("Stock Reconciliation",audit.native_voucher)
                if frappe.has_permission("Stock Reconciliation","read",doc=voucher):
                    result["close_audit"]["native_voucher"]=voucher.name
    return result


def _append(sheet,values):
    sheet.append(values)
    # Force text to remain text (including formula-like item codes and reasons).
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value,str):
            cell.data_type="s"


def make_workbook(data,item=None,location=None,status=None):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill
    if status not in (None,"","Counted","Uncounted","Additional"):
        raise ValueError("Invalid status filter")
    book=Workbook()
    summary=book.active;summary.title="Summary"
    _append(summary,["Field","Value"])
    for key in ("reconciliation","warehouse","company","workflow_state","mode","reservation_state","cutoff","coverage_basis"):
        _append(summary,[key,data.get(key)])
    for key in ("expected_pairs","counted_pairs","uncounted_pairs","coverage_percent","additional_pairs"):
        _append(summary,[key,data["progress"][key]])
    _append(summary,["Reported scanner pending (not verified offline backlog)",data["scanner"]["reported_pending"]])
    _append(summary,["Posting authorized",False])
    _append(summary,["Financial quantities and values", "Exact decimal text; not rounded by Excel"])
    _append(summary,["Currency",data.get("currency")])
    _append(summary,["Detail filters",f"Item: {item or 'All'} | Location: {location or 'All'} | Status: {status or 'All'}"])
    for source,count in sorted(data["event_sources"].items()):
        _append(summary,[source+" events",count])
    pairs=book.create_sheet("Count Progress")
    _append(pairs,["Item","Location","Captured","Counted"])
    def matches(row):
        return (not item or item==row["item"]) and (not location or location==row["location"]) and (
            not status or status=="Counted" and row["counted"] or status=="Uncounted" and row["captured"] and not row["counted"] or status=="Additional" and not row["captured"])
    selected=[row for row in data["progress"]["scope_pairs"] if matches(row)]
    for row in selected:
        _append(pairs,[row[k] for k in ("item","location","captured","counted")])
    scanners=book.create_sheet("Scanner Sessions")
    _append(scanners,["Device","State","Reported pending","Acknowledged","Last sync"])
    for row in data["scanner"]["sessions"]:
        _append(scanners,[row[k] for k in ("device","state","reported_pending","acknowledged_count","last_sync")])
    if data["financial_visible"] and data.get("financial"):
        financial=data["financial"]
        main=book.create_sheet("Item Variances")
        cols=("item","warehouse_qty","location_shortage","location_excess","estimated_shortage_value",
              "estimated_excess_value","overallocated","unallocated","negative_locations","target_qty","warehouse_delta")
        _append(main,list(cols))
        for row in financial["main_items"]:
            if not item or row["item"]==item:
                _append(main,[row[k] for k in cols])
        details=book.create_sheet("Location Variances")
        cols=("item","location","baseline","original","approved","variance","estimated_value")
        _append(details,[*cols,"Correction reason"])
        allowed={(row["item"],row["location"]) for row in selected}
        for row in financial["details"]:
            if (row["item"],row["location"]) in allowed:
                _append(details,[*(row[k] for k in cols),(row["correction"] or {}).get("reason")])
        blockers=book.create_sheet("Review Blockers")
        _append(blockers,["Item","Code"])
        for row in financial["blockers"]:
            _append(blockers,[row["item"],row["code"]])
    for sheet in book:
        sheet.freeze_panes="A2"
        sheet.auto_filter.ref=sheet.dimensions
        for cell in sheet[1]:
            cell.font=Font(bold=True,color="FFFFFF")
            cell.fill=PatternFill("solid",fgColor="23435C")
        for col in sheet.columns:
            sheet.column_dimensions[col[0].column_letter].width=min(70,max(14,max(len(str(c.value or "")) for c in col)+2))
    out=BytesIO();book.save(out)
    return out.getvalue()


@frappe.whitelist()
def export_xlsx(reconciliation,item=None,location=None,status=None):
    data=dashboard(reconciliation)
    content=make_workbook(data,item,location,status)
    frappe.response.update({"filename":"Physical_Count_V2_Report.xlsx","filecontent":content,"type":"download"})
