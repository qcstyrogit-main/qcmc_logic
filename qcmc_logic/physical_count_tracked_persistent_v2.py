"""Internal opt-in local persistent shortage close/cancel; caller owns transaction.

No HTTP exposure or commit. One publication generation per item/warehouse.
Cancellation requires unchanged evidence, no conflicting scope/pick, and the
exact original native voucher manifest. Reservation release is immutable.
"""
from uuid import uuid4
import re
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_tracked_publication_v2 as pub
from qcmc_logic import physical_count_tracked_operational_v2 as op
from qcmc_logic import physical_count_tracked_shortage_publication_v2 as manifest
from qcmc_logic import physical_count_tracked_close_rehearsal_v2 as closing
from qcmc_logic.physical_count_session_v2 import _table
from qcmc_logic.inventory_balance_v2 import quantity

def enabled():
    return pub.schema_ready() and journal.enabled() and registry._enabled() and reserved.enabled() and frappe.conf.get("qcmc_physical_count_v2_tracked_persistent_close") in (True,1)

def _access(session_id,warehouse):
    if not enabled():raise frappe.PermissionError("Persistent tracked close disabled")
    actor=journal._access(warehouse,"Stock Manager")
    s=journal._row(session_id,warehouse)
    if actor==s.actor:raise frappe.PermissionError("Independent tracked count manager required")
    journal._sealed(s,journal._events(s));journal._base(s)
    return actor,s

def _reservation(s):
    rows=frappe.db.sql("select * from "+_table(reserved.DOCTYPE)+" where name=%s for update",(s.name,),as_dict=True)
    if len(rows)!=1 or (rows[0].capture_session,rows[0].warehouse,rows[0].item,rows[0].baseline_sha256)!=(s.name,s.warehouse,s.item,s.baseline_sha256):
        raise ValueError("Matching tracked reservation required")
    return rows[0]

def release_closed(s,actor,sha):
    closing._scope(s)
    p,actual=pub._load(pub.PUBLICATION,s.name)
    if actual!=sha or not p.get("persistent") or p["actor"]!=actor or p["kind"] not in ("shortage","receipt","redistribution","mixed"):
        raise ValueError("Matching persistent publication required")
    pub.validate_publication(p)
    frappe.db.set_value(reserved.DOCTYPE,s.name,{"reservation_state":"Released","released_at":now_datetime(),
        "released_by":actor,"release_reason":"Tracked close "+sha})

def assert_released(s,p,sha):
    r=_reservation(s)
    if not p.get("persistent") or (p["session_id"],p["item"],p["warehouse"])!=(s.name,s.item,s.warehouse) or r.reservation_state!="Released" or not r.released_at or r.released_by!=p["actor"] or r.release_reason!="Tracked close "+sha:
        raise ValueError("Persistent tracked publication reservation release mismatch")
    if p.get("acquisition_sha256"):
        from qcmc_logic.physical_count_unknown_persistent_v2 import verify_publication
        verify_publication(s,p)
    return r

def _result(p,sha,state,replayed):
    if p["kind"]=="mixed":
        native=[{"voucher":x["footprint"]["stock_entry"],"location_transfer":x["footprint"]["location_transfer"]} for x in p["transfers"]]+[{"voucher":x["footprint"]["voucher"],"pick_list":x["footprint"]["pick"]} for x in p["issues"]]+[{"voucher":x["footprint"]["voucher"],"allocation":x["footprint"]["allocation"]} for x in p["receipts"]]
        return {"session_id":p["session_id"],"state":state,"publication_sha256":sha,"native_vouchers":native,"reservation_released":True,"rollback_only":False,"replayed":replayed}
    return {"session_id":p["session_id"],"state":state,"publication_sha256":sha,
        "native_vouchers":([{"voucher":x["footprint"]["voucher"],"pick_list":x["footprint"]["pick"]} for x in p["issues"]] if p["kind"]=="shortage" else [{"voucher":x["footprint"]["stock_entry"],"location_transfer":x["footprint"]["location_transfer"]} for x in p["transfers"]] if p["kind"]=="redistribution" else [{"voucher":p["footprint"]["voucher"],"allocation":p["footprint"]["allocation"]}]),
        "reservation_released":True,"rollback_only":False,"replayed":replayed}

def close_local(session_id,warehouse,expected_digest,expense_account,cost_center):
    actor,s=_access(session_id,warehouse)
    if not isinstance(expected_digest,str) or not re.fullmatch("[0-9a-f]{64}",expected_digest):
        raise ValueError("Exact reviewed plan checksum required")
    if pub.checked_exists(pub.PUBLICATION,s.name):
        p,sha=pub._load(pub.PUBLICATION,s.name);assert_released(s,p,sha)
        if p["kind"]!="shortage" or p["actor"]!=actor or p["review_digest"]!=expected_digest or any(x["footprint"]["expense_account"]!=expense_account or x["footprint"]["cost_center"]!=cost_center for x in p["issues"]):
            raise ValueError("Conflicting tracked closing retry")
        if pub.checked_exists(pub.RESTORATION,s.name):raise ValueError("Cancelled tracked close cannot be reposted")
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Tracked close checkpoint missing")
        return _result(p,sha,"Closed",True)
    _pending_repost(s,"closing")
    sp="pcv2_persistent_close_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        closing._execute(s.name,warehouse,expected_digest,expense_account,cost_center,persistent=True)
        p,sha=pub._load(pub.PUBLICATION,s.name);assert_released(s,p,sha)
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Tracked close checkpoint missing")
        return _result(p,sha,"Closed",False)
    except Exception:
        frappe.db.rollback(save_point=sp);raise

def close_excess_local(session_id,warehouse,approval_id,expected_digest):
    actor,s=_access(session_id,warehouse)
    if not isinstance(expected_digest,str) or not re.fullmatch("[0-9a-f]{64}",expected_digest):
        raise ValueError("Exact reviewed plan checksum required")
    from qcmc_logic.physical_count_session_v2 import _uuid
    approval_id=_uuid(approval_id)
    if pub.checked_exists(pub.PUBLICATION,s.name):
        p,sha=pub._load(pub.PUBLICATION,s.name);assert_released(s,p,sha)
        if p["kind"]!="receipt" or p.get("acquisition_sha256") or p["actor"]!=actor or p["review_digest"]!=expected_digest or p["approval_id"]!=approval_id:
            raise ValueError("Conflicting tracked excess closing retry")
        if pub.checked_exists(pub.RESTORATION,s.name):raise ValueError("Cancelled tracked close cannot be reposted")
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Tracked close checkpoint missing")
        return _result(p,sha,"Closed",True)
    from qcmc_logic.physical_count_tracked_receipt_rehearsal_v2 import _execute
    _pending_repost(s,"closing")
    sp="pcv2_persistent_receipt_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        _execute(s.name,warehouse,approval_id,expected_digest,persistent=True)
        p,sha=pub._load(pub.PUBLICATION,s.name);assert_released(s,p,sha)
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Tracked close checkpoint missing")
        return _result(p,sha,"Closed",False)
    except Exception:
        frappe.db.rollback(save_point=sp);raise

def close_redistribution_local(session_id,warehouse,expected_digest):
    actor,s=_access(session_id,warehouse)
    if not isinstance(expected_digest,str) or not re.fullmatch("[0-9a-f]{64}",expected_digest):raise ValueError("Exact reviewed plan checksum required")
    if pub.checked_exists(pub.PUBLICATION,s.name):
        p,sha=pub._load(pub.PUBLICATION,s.name);assert_released(s,p,sha)
        if p["kind"]!="redistribution" or p["actor"]!=actor or p["review_digest"]!=expected_digest:raise ValueError("Conflicting redistribution retry")
        if pub.checked_exists(pub.RESTORATION,s.name):raise ValueError("Cancelled tracked close cannot be reposted")
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Tracked close checkpoint missing")
        return _result(p,sha,"Closed",True)
    from qcmc_logic.physical_count_tracked_redistribution_v2 import _execute
    _pending_repost(s,"closing")
    sp="pcv2_persistent_redistribution_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        _execute(s.name,warehouse,expected_digest,persistent=True)
        p,sha=pub._load(pub.PUBLICATION,s.name);assert_released(s,p,sha)
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Tracked close checkpoint missing")
        return _result(p,sha,"Closed",False)
    except Exception:
        frappe.db.rollback(save_point=sp);raise

def close_mixed_local(session_id,warehouse,approval_id,expected_digest):
    actor,s=_access(session_id,warehouse)
    if not isinstance(expected_digest,str) or not re.fullmatch("[0-9a-f]{64}",expected_digest):raise ValueError("Exact reviewed plan checksum required")
    approval_id=journal._uuid(approval_id)
    if pub.checked_exists(pub.PUBLICATION,s.name):
        p,sha=pub._load(pub.PUBLICATION,s.name);assert_released(s,p,sha)
        if p["kind"]!="mixed" or p["actor"]!=actor or p["review_digest"]!=expected_digest or p["approval_id"]!=approval_id:raise ValueError("Conflicting mixed adjustment retry")
        if pub.checked_exists(pub.RESTORATION,s.name):raise ValueError("Cancelled tracked close cannot be reposted")
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Tracked close checkpoint missing")
        return _result(p,sha,"Closed",True)
    from qcmc_logic.physical_count_tracked_mixed_v2 import _execute
    _pending_repost(s,"closing")
    sp="pcv2_persistent_mixed_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        _execute(s.name,warehouse,approval_id,expected_digest,persistent=True)
        p,sha=pub._load(pub.PUBLICATION,s.name);assert_released(s,p,sha)
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha:raise ValueError("Tracked close checkpoint missing")
        return _result(p,sha,"Closed",False)
    except Exception:
        frappe.db.rollback(save_point=sp);raise

def _pending_repost(s,operation="cancellation"):
    # Current locking read: a repeatable-read snapshot must not hide an
    # already queued/in-progress native repost. Transaction-based jobs can
    # affect any item/warehouse touched by their voucher, not just our legs.
    t=_table("Repost Item Valuation");sl=_table("Stock Ledger Entry")
    rows=frappe.db.sql("select r.name from "+t+" r where r.docstatus=1 and r.status in (%s,%s) and ((r.based_on=%s and r.item_code=%s and r.warehouse=%s) or (r.based_on=%s and exists (select 1 from "+sl+" l where l.voucher_type=r.voucher_type and l.voucher_no=r.voucher_no and l.item_code=%s and l.warehouse=%s))) limit 1 for update",("Queued","In Progress","Item and Warehouse",s.item,s.warehouse,"Transaction",s.item,s.warehouse))
    if rows:raise ValueError("Outstanding native valuation repost prevents tracked "+operation)

def _dependencies(s,p):
    if registry.movement_conflicts(s.warehouse,s.item):raise ValueError("Active inventory reservation prevents tracked cancellation")
    chain=op.generation_chain(s.item,s.warehouse)
    if not chain or chain[-1][0]["session_id"]!=s.name:raise ValueError("Newer tracked publication prevents cancellation")
    state=op.read(s.item,s.warehouse)
    if not state or state["subsequent_evidence_rows"] or state["publication_state"]!="Published":
        raise ValueError("Subsequent inventory movements prevent tracked cancellation")
    pub.read(s.name)
    # Preserve generation and movement validation precedence over repost status.
    _pending_repost(s)
    own=tuple(x["footprint"]["pick"] for x in p.get("issues",[]))
    for x in p.get("issues",[]):
        f=x["footprint"]
        if frappe.db.sql("select name from "+_table("Stock Entry")+" where pick_list=%s and name!=%s and docstatus!=2 limit 1 for update",(f["pick"],f["voucher"])):
            raise ValueError("Tracked issue pick reused")
    rows=frappe.db.sql("select p.name from "+_table("Pick List")+" p join "+_table("Pick List Item")+" i on i.parent=p.name where p.docstatus in (0,1) and i.warehouse=%s and i.item_code=%s and p.name not in %s and coalesce(i.picked_qty,0)>coalesce(i.delivered_qty,0) and coalesce(p.status,'')!='Completed' limit 1 for update",(s.warehouse,s.item,own or ("__no_owned_pick__",)))
    if rows:raise ValueError("Outstanding Pick List prevents tracked cancellation")

def cancel_local(session_id,warehouse,publication_sha256,reason,*,fail_after_reverse=False):
    actor,s=_access(session_id,warehouse)
    from qcmc_logic.physical_count_tracked_review_v2 import _reason
    reason=_reason(reason)
    p,sha=pub._load(pub.PUBLICATION,s.name);assert_released(s,p,sha)
    if p["kind"] not in ("shortage","receipt","redistribution","mixed") or sha!=publication_sha256:raise ValueError("Exact tracked publication checksum required")
    if pub.checked_exists(pub.RESTORATION,s.name):
        r,_=pub._load(pub.RESTORATION,s.name)
        if r["actor"]!=actor or r["reason"]!=reason:raise ValueError("Conflicting tracked cancellation retry")
        state=op.read(s.item,warehouse)
        if not state or state["publication"]!=sha or state["publication_state"]!="Restored":raise ValueError("Tracked restoration checkpoint missing")
        return _result(p,sha,"Cancelled",True)
    _dependencies(s,p)
    sp="pcv2_persistent_cancel_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        if p["kind"] in ("receipt","mixed"):
            from qcmc_logic.physical_count_tracked_receipt_rehearsal_v2 import _operate
            for rr in reversed(p["receipts"] if p["kind"]=="mixed" else [p]):
                f=rr["footprint"];d=frappe.get_doc("Stock Entry",f["voucher"]);a=frappe.get_doc("Storage Allocation",f["allocation"])
                approval={**f,"session_id":s.name}
                _operate(a,"before_cancel",approval,receipt=d.name,source_row=f["source_row"],persistent_cancel=True)
                d.reload();_operate(d,"before_cancel",approval,persistent_cancel=True)
        for r in reversed(p.get("issues",[])):
            f=r["footprint"];d=frappe.get_doc("Stock Entry",f["voucher"]);pick=frappe.get_doc("Pick List",f["pick"])
            ctx={"doc":d,"method":"before_cancel","item":s.item,"warehouse":warehouse,"location":f["location"],"qty":quantity(f["qty"]),
                "batch":r["batch"],"serial":r["serial"],"pick":pick.name,"session":s.name,"persistent_cancel":True}
            token=closing._ctx.set(ctx)
            try:d.cancel()
            finally:closing._ctx.reset(token)
            pick.reload()
            token=closing._ctx.set({**ctx,"doc":pick})
            try:pick.cancel()
            finally:closing._ctx.reset(token)
        if p["kind"] in ("redistribution","mixed"):
            from qcmc_logic.physical_count_tracked_redistribution_v2 import _operate
            for r in reversed(p["transfers"]):
                f=r["footprint"];d=frappe.get_doc("Stock Entry",f["stock_entry"]);t=frappe.get_doc("Location Transfer",f["location_transfer"])
                ctx={"session":s.name,"warehouse":warehouse,"item":s.item,"entry":d.name,"move":{**f,"serial":f["serials"][0] if f["serials"] else ""},"persistent_cancel":True}
                _operate(t,"before_cancel",ctx)
                d.reload();_operate(d,"before_cancel",ctx)
        if fail_after_reverse:raise RuntimeError("Injected persistent tracked reversal failure")
        if p["kind"]=="receipt":pub.restore_receipt(s,actor,persistent_reason=reason)
        elif p["kind"]=="redistribution":
            from qcmc_logic.physical_count_tracked_redistribution_publication_v2 import restore
            restore(s,actor,reason)
        elif p["kind"]=="mixed":
            from qcmc_logic.physical_count_tracked_mixed_publication_v2 import restore
            restore(s,actor,reason)
        else:manifest.restore(s,actor,persistent_reason=reason)
        if pub.read(s.name)["state"]!="Restored":raise ValueError("Persistent tracked restoration mismatch")
        return _result(p,sha,"Cancelled",False)
    except Exception:
        frappe.db.rollback(save_point=sp)
        raise
