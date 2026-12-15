"""Receipt-specific tracked publication evidence and audited cancellation.

This is not a replacement stock ledger. Publication validates the exact
replayed native balance. Cancellation only excludes the precise cancelled
allocation of an audited native receipt. No persistent close is exposed.
"""
import json
from collections import defaultdict
from decimal import Decimal
import frappe
from frappe.utils import now_datetime
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_session_v2 import _table
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.patches.add_physical_count_v2_tracked_publication import PUBLICATION,RESTORATION

def schema_ready():
    return frappe.local.site=="erp.qcstyro.local" and all(frappe.db.exists("DocType",d) for d in (PUBLICATION,RESTORATION))

def checked_exists(doctype,session):
    """Reject stale consistent-read snapshots before terminal mutations.

    Caller holds the warehouse/session mutex. A locking read sees the
    committed current row even when the request established an earlier
    repeatable-read snapshot. Never post or reverse against that snapshot.
    """
    snapshot=bool(frappe.db.exists(doctype,session))
    current=bool(frappe.db.sql("select name from "+_table(doctype)+" where name=%s for update",(session,)))
    if snapshot!=current:
        raise ValueError("Tracked closing evidence changed; retry in a fresh transaction")
    return current

def _load(doctype,session):
    rows=frappe.db.sql("select name,capture_session,item,warehouse,payload_json,payload_sha256,actor from "+_table(doctype)+
        " where name=%s for update",(session,),as_dict=True)
    if len(rows)!=1:raise ValueError("Missing tracked publication evidence")
    r=rows[0]
    if _digest(r.payload_json)!=r.payload_sha256:raise ValueError("Tracked publication checksum mismatch")
    p=json.loads(r.payload_json)
    if (p["session_id"],p["item"],p["warehouse"],p["actor"])!=(r.capture_session,r.item,r.warehouse,r.actor) or r.name!=r.capture_session:
        raise ValueError("Tracked publication identity mismatch")
    return p,r.payload_sha256

def _insert(doctype,p):
    body=_serialize(p)
    if len(body.encode())>4*1024*1024:raise ValueError("Tracked publication exceeds evidence budget")
    frappe.get_doc({"doctype":doctype,"capture_session":p["session_id"],"warehouse":p["warehouse"],"item":p["item"],
        "payload_json":body,"payload_sha256":_digest(body),"actor":p["actor"],"recorded_at":now_datetime()}).insert(ignore_permissions=True)
    return _digest(body)

def _snapshot(loc,value):
    return json.loads(_serialize({"warehouse_qty":loc["warehouse_qty"],"identity_balances":loc["identity_balances"],
        "stock_value":value["stock_value"],"identities":value["identities"]}))

def _footprint(d,a):
    if d.doctype!="Stock Entry" or d.purpose!="Material Receipt" or len(d.items)!=1 or a.doctype!="Storage Allocation" or len(a.locations)!=1 or len(a.items)!=1:
        raise ValueError("Invalid tracked receipt publication footprint")
    r=d.items[0];l=a.locations[0]
    return {"voucher":d.name,"source_row":r.name,"allocation":a.name,"allocation_row":l.name,
        "item":r.item_code,"warehouse":r.t_warehouse,"batch":r.batch_no or "","serial":r.serial_no or "",
        "qty":str(quantity(r.transfer_qty)),"rate":str(quantity(r.basic_rate)),
        "expense_account":r.expense_account,"cost_center":r.cost_center,
        "location":l.actual_location,"allocation_qty":str(quantity(l.actual_qty)),
        "allocation_item":l.item_code,"allocation_warehouse":a.warehouse,"source_doctype":l.source_doctype,
        "source_document":l.source_document,"allocation_source_row":l.source_row,"stock_uom":l.stock_uom,
        "identity_json":l.get("custom_pcv2_identity_json") or ""}

def _validate_pair(p,docstatus):
    f=p["footprint"];d=frappe.get_doc("Stock Entry",f["voucher"]);a=frappe.get_doc("Storage Allocation",f["allocation"])
    actual=_footprint(d,a)
    # ERPNext clears legacy batch_no during native cancellation. Bind the
    # cancelled document to its original bundle, not the cleared legacy field.
    bundle=frappe.get_doc("Serial and Batch Bundle",p["bundle"])
    if bundle.item_code!=p["item"] or bundle.warehouse!=p["warehouse"] or bundle.voucher_type!="Stock Entry" or bundle.voucher_no!=f["voucher"] or bundle.voucher_detail_no!=f["source_row"] or bundle.docstatus!=docstatus:
        raise ValueError("Tracked receipt bundle identity mismatch")
    if not bundle.entries or any((e.batch_no or "")!=f["batch"] or (e.serial_no or "")!=f["serial"] or quantity(e.qty)<=0 for e in bundle.entries) or sum((quantity(e.qty) for e in bundle.entries),Decimal(0))!=quantity(f["qty"]):
        raise ValueError("Tracked receipt bundle quantity mismatch")
    if docstatus==2 and actual["batch"]=="":
        actual["batch"]=f["batch"]
    if docstatus==2 and actual["serial"]=="":
        actual["serial"]=f["serial"]
    if docstatus==1:
        if bundle.is_cancelled or any(e.is_cancelled for e in bundle.entries):
            raise ValueError("Active tracked receipt bundle cancelled")
        rows=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},
            fields=["serial_and_batch_bundle","voucher_detail_no","item_code","warehouse","actual_qty"])
        if len(rows)!=1 or rows[0].serial_and_batch_bundle!=p["bundle"] or rows[0].voucher_detail_no!=f["source_row"] or rows[0].item_code!=p["item"] or rows[0].warehouse!=p["warehouse"] or quantity(rows[0].actual_qty)!=quantity(f["qty"]):
            raise ValueError("Published tracked receipt ledger footprint mismatch")
    if d.docstatus!=docstatus or a.docstatus!=docstatus or actual!=f:
        raise ValueError("Tracked publication native receipt/allocation changed")
    if docstatus==2:
        if frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0}):
            raise ValueError("Cancelled tracked receipt still has active ledger")
        totals=defaultdict(Decimal)
        for g in frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},fields=["account","cost_center","debit","credit"]):
            totals[(g.account,g.cost_center or "")]+=quantity(g.debit)-quantity(g.credit)
        if any(abs(v)>Decimal("0.01") for v in totals.values()):raise ValueError("Cancelled tracked receipt GL not restored")
    return d,a

def publish_receipt(session,approval,actor,d,a,before_loc,before_value,*,persistent=False,predecessor=None):
    from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
    from qcmc_logic.physical_count_tracked_valuation_v2 import inspect
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
    if not schema_ready():raise ValueError("Tracked publication schema required")
    _scope(session)
    f=_footprint(d,a)
    if (f["item"],f["warehouse"],f["batch"],f["location"])!=(session.item,session.warehouse,approval["batch"],approval["location"]) or f["serial"]!=approval.get("serial","") or quantity(f["qty"])!=quantity(approval["qty"]) or quantity(f["rate"])!=quantity(approval["rate"]) or f["source_doctype"]!="Stock Entry" or f["source_document"]!=d.name or f["allocation_source_row"]!=f["source_row"] or quantity(f["allocation_qty"])!=quantity(f["qty"]):
        raise ValueError("Tracked publication approval footprint mismatch")
    from qcmc_logic.physical_count_tracked_operational_v2 import freeze_history
    current_loc=ownership(session.item,session.warehouse,include_evidence=True)
    p={"kind":"receipt","persistent":bool(persistent),"predecessor":predecessor,"session_id":session.name,"item":session.item,"warehouse":session.warehouse,"actor":actor,
        "approval_id":approval["record_id"],"review_digest":approval["plan_digest"],"footprint":f,
        "bundle":frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},"serial_and_batch_bundle"),
        "before":_snapshot(before_loc,before_value),"after":_snapshot(current_loc,inspect(session.item,session.warehouse)),
        "before_history":freeze_history(before_loc["movement_evidence"]),
        "after_history":freeze_history(current_loc["movement_evidence"]),
        "checkpoint_at":str(now_datetime())}
    if approval.get("acquisition_sha256"):p["acquisition_sha256"]=approval["acquisition_sha256"]
    _validate_pair(p,1)
    return _insert(PUBLICATION,p)

def restore_receipt(session,actor,*,persistent_reason=None):
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
    p,sha=_load(PUBLICATION,session.name)
    if persistent_reason is None:_scope(session)
    else:
        from qcmc_logic.physical_count_tracked_persistent_v2 import assert_released
        assert_released(session,p,sha)
    _validate_pair(p,2)
    r={"session_id":session.name,"item":session.item,"warehouse":session.warehouse,"actor":actor,
        "publication_sha256":sha,"restored":p["before"],"allocation_row":p["footprint"]["allocation_row"],
        "checkpoint_at":str(now_datetime()),"reason":persistent_reason}
    return _insert(RESTORATION,r)

def excluded_allocations(item,warehouse,*,transfers=False):
    """Only fully cancelled audited receipt pairs may be omitted from replay."""
    if not schema_ready():return set()
    rows=frappe.db.sql("select name from "+_table(RESTORATION)+" where item=%s and warehouse=%s order by name limit 1001 for update",(item,warehouse),as_dict=True)
    if len(rows)>1000:raise ValueError("Tracked restoration evidence limit exceeded")
    result=set()
    for row in rows:
        r,_=_load(RESTORATION,row.name);p,sha=_load(PUBLICATION,row.name)
        if (r["item"],r["warehouse"])!=(item,warehouse) or (p["item"],p["warehouse"])!=(item,warehouse) or r["publication_sha256"]!=sha or r["restored"]!=p["before"]:
            raise ValueError("Tracked restoration publication mismatch")
        if p.get("kind")=="mixed":
            from qcmc_logic.physical_count_tracked_mixed_publication_v2 import validate
            if r.get("kind")!="mixed":raise ValueError("Mixed restoration kind mismatch")
            validate(p,2)
            names=[v["footprint"]["location_transfer"] for v in p["transfers"]] if transfers else [v["footprint"]["allocation_row"] for v in p["receipts"]]
            for name in names:
                if name in result:raise ValueError("Duplicate mixed cancellation evidence")
                result.add(name)
            continue
        if p.get("kind")=="redistribution":
            from qcmc_logic.physical_count_tracked_redistribution_publication_v2 import validate
            if r.get("kind")!="redistribution":raise ValueError("Tracked redistribution restoration kind mismatch")
            validate(p,2)
            if transfers:
                for ref in p["transfers"]:
                    name=ref["footprint"]["location_transfer"]
                    if name in result:raise ValueError("Duplicate cancelled transfer evidence")
                    result.add(name)
            continue
        if p.get("kind")=="shortage":
            from qcmc_logic.physical_count_tracked_shortage_publication_v2 import validate
            if r.get("kind")!="shortage":raise ValueError("Tracked shortage restoration kind mismatch")
            validate(p,2)
            continue
        if r["allocation_row"]!=p["footprint"]["allocation_row"]:raise ValueError("Tracked restoration allocation mismatch")
        _validate_pair(p,2)
        if not transfers:
            if r["allocation_row"] in result:raise ValueError("Duplicate tracked cancellation evidence")
            result.add(r["allocation_row"])
    return result

def guard_native_cancel(doc,method=None):
    """Protect published vouchers even when V2 flags are disabled."""
    if not schema_ready() or doc.doctype not in ("Stock Entry","Storage Allocation","Pick List","Location Transfer"):return
    from qcmc_logic import physical_count_reservation_v2 as registry
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _ctx as issue_ctx
    from qcmc_logic.physical_count_tracked_receipt_rehearsal_v2 import _ctx as receipt_ctx
    scopes=set()
    if doc.doctype=="Stock Entry":
        scopes={(w,r.item_code) for r in doc.items for w in (r.s_warehouse,r.t_warehouse) if w}
    elif doc.doctype=="Storage Allocation":
        scopes={(doc.warehouse,r.item_code) for r in doc.locations if doc.warehouse}
    elif doc.doctype=="Location Transfer":
        scopes={(doc.warehouse,doc.item_code)}
    else:
        scopes={(r.warehouse,r.item_code) for r in doc.locations if r.warehouse}
    for wh in sorted({w for w,i in scopes}):registry._lock_warehouse(wh)
    for wh,item in sorted(scopes):
        rows=frappe.db.sql("select name from "+_table(PUBLICATION)+" where warehouse=%s and item=%s limit 1001 for update",(wh,item),as_dict=True)
        if len(rows)>1000:raise ValueError("Tracked publication history limit exceeded")
        for row in rows:
            p,_=_load(PUBLICATION,row.name)
            if p.get("kind")=="mixed":
                from qcmc_logic.physical_count_tracked_mixed_publication_v2 import refs as mixed_refs
                from qcmc_logic.physical_count_tracked_redistribution_v2 import _ctx as transfer_ctx
                matches=[kind for dt,name,kind in mixed_refs(p) if (dt,name)==(doc.doctype,doc.name)]
                if matches:
                    ctx={"transfer":transfer_ctx,"issue":issue_ctx,"receipt":receipt_ctx}[matches[0]].get()
                    allowed=ctx and ctx["doc"] is doc and ctx["method"]=="before_cancel" and (ctx["approval"]["session_id"] if matches[0]=="receipt" else ctx["session"])==p["session_id"]
                    if not allowed:frappe.throw("Published tracked adjustment requires controlled cancellation.",exc=frappe.ValidationError)
                continue
            if p.get("kind")=="redistribution":
                from qcmc_logic.physical_count_tracked_redistribution_v2 import _ctx
                refs={("Stock Entry",v["footprint"]["stock_entry"]) for v in p["transfers"]}|{("Location Transfer",v["footprint"]["location_transfer"]) for v in p["transfers"]}
                ctx=_ctx.get()
                allowed=ctx and ctx["doc"] is doc and ctx["method"]=="before_cancel" and ctx["session"]==p["session_id"]
            elif p.get("kind")=="shortage":
                refs={("Stock Entry",v["footprint"]["voucher"]) for v in p["issues"]}|{("Pick List",v["footprint"]["pick"]) for v in p["issues"]}
                ctx=issue_ctx.get()
                allowed=ctx and ctx["doc"] is doc and ctx["method"]=="before_cancel" and ctx["session"]==p["session_id"]
            else:
                refs={("Stock Entry",p["footprint"]["voucher"]),("Storage Allocation",p["footprint"]["allocation"])}
                ctx=receipt_ctx.get()
                allowed=ctx and ctx["doc"] is doc and ctx["method"]=="before_cancel" and ctx["approval"]["session_id"]==p["session_id"]
            if (doc.doctype,doc.name) in refs and not allowed:
                frappe.throw("Published tracked adjustment requires controlled cancellation.",exc=frappe.ValidationError)

def validate_publication(p):
    if p.get("kind")=="mixed":
        from qcmc_logic.physical_count_tracked_mixed_publication_v2 import validate
        return validate(p,1)
    if p.get("kind")=="redistribution":
        from qcmc_logic.physical_count_tracked_redistribution_publication_v2 import validate
        return validate(p,1)
    if p.get("kind")=="shortage":
        from qcmc_logic.physical_count_tracked_shortage_publication_v2 import validate
        return validate(p,1)
    return _validate_pair(p,1)

def read(session_id):
    """Exact checkpoint reader. Fail closed on any changed balance."""
    from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
    from qcmc_logic.physical_count_tracked_valuation_v2 import inspect
    from qcmc_logic import physical_count_reservation_v2 as registry
    if not schema_ready():raise frappe.PermissionError("Local tracked publication schema required")
    warehouse=frappe.db.get_value(PUBLICATION,session_id,"warehouse")
    if not warehouse:raise ValueError("Missing tracked publication")
    registry._lock_warehouse(warehouse)
    p,sha=_load(PUBLICATION,session_id)
    if p["warehouse"]!=warehouse:raise ValueError("Tracked publication warehouse mismatch")
    restored=frappe.db.exists(RESTORATION,session_id)
    if restored:
        excluded=excluded_allocations(p["item"],p["warehouse"])
        if p.get("kind") not in ("shortage","redistribution","mixed") and p["footprint"]["allocation_row"] not in excluded:
            raise ValueError("Tracked restoration not verified")
        expected=p["before"]
    else:
        validate_publication(p);expected=p["after"]
    current=_snapshot(ownership(p["item"],p["warehouse"]),inspect(p["item"],p["warehouse"]))
    if current!=expected:raise ValueError("Tracked checkpoint changed; fresh movement replay required")
    return {"session_id":session_id,"state":"Restored" if restored else "Published","publication_sha256":sha,
        "balance":current,"posting_authorized":False}
