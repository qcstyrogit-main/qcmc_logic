"""Reviewed exact location/identity match, no stock or GL mutation."""
from uuid import uuid4
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic import physical_count_tracked_persistent_v2 as persistent
from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
from qcmc_logic import physical_count_tracked_publication_v2 as pub
from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
from qcmc_logic.physical_count_baseline_v2 import _digest,_serialize
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.patches.add_physical_count_v2_tracked_zero_close import CLOSE,CANCEL

def schema_ready():
    return reserved.available_schema() and all(frappe.db.exists("DocType",d) for d in (CLOSE,CANCEL))

def exists(session):
    return schema_ready() and bool(frappe.db.exists(CLOSE,session))

def enabled():
    return schema_ready() and persistent.enabled()

def validate_review(r):
    plan=r["plan"]
    legs=plan["identity_adjustments"]
    if r["review_status"]!="Reviewed" or not r["baseline_current"]:
        raise ValueError("Current independently reviewed plan required")
    if not r["details"] or any(row["effective"] is None or quantity(row["variance"]) or quantity(row["effective"])!=quantity(row["book"]) for row in r["details"]):
        raise ValueError("Exact identity and location quantities required")
    if any(legs[k] for k in ("shortages","excesses","transfers")) or any(quantity(plan[k]) for k in ("net_qty","shortage_qty","excess_qty","redistribution_qty")):
        raise ValueError("Zero-adjustment plan required")
    val=plan["valuation_preview"]
    if not val.get("evidence_sha256") or val.get("stock_value") is None:
        raise ValueError("Verified native valuation required")

def read(s):
    p,sha=pub._load(CLOSE,s.name)
    events=journal._events(s);journal._sealed(s,events)
    journal._base(s)
    r=persistent._reservation(s)
    if (p["session_id"],p["item"],p["warehouse"],p["baseline_sha256"],p["manifest_sha256"])!=(s.name,s.item,s.warehouse,s.baseline_sha256,s.manifest_sha256) or p["actor"]==s.actor or r.reservation_state!="Released" or not r.released_at or r.released_by!=p["actor"] or r.release_reason!="Tracked zero close "+sha:
        raise ValueError("Zero closing audit or reservation mismatch")
    if frappe.db.exists(pub.PUBLICATION,s.name) or frappe.db.exists(pub.RESTORATION,s.name):
        raise ValueError("Zero closing conflicts with stock publication")
    if p["review_history_sha256"]!=_digest(_serialize({"corrections":review._records(review.CORRECTION,s),"decisions":review._records(review.DECISION,s)})):
        raise ValueError("Zero closing review history mismatch")
    state="Closed";c=None
    if frappe.db.exists(CANCEL,s.name):
        c,_=pub._load(CANCEL,s.name)
        if (c["session_id"],c["item"],c["warehouse"],c["close_sha256"])!=(s.name,s.item,s.warehouse,sha) or c["actor"]==s.actor:
            raise ValueError("Zero cancellation audit mismatch")
        state="Cancelled"
    return {"session_id":s.name,"state":state,"publication_sha256":sha,"native_vouchers":[],"reservation_released":True,
            "rollback_only":False,"zero_adjustment":True,"audit":p,"cancellation":c,"replayed":False}

def close(session_id,warehouse,expected_digest,*,fail_after_release=False):
    if not enabled():raise frappe.PermissionError("Zero adjustment closing disabled")
    actor,s=persistent._access(session_id,warehouse)
    if pub.checked_exists(CLOSE,s.name):
        pub.checked_exists(CANCEL,s.name)
        result=read(s)
        if result["state"]!="Closed" or result["audit"]["actor"]!=actor or result["audit"]["review_digest"]!=expected_digest:
            raise ValueError("Conflicting zero closing retry")
        return {**result,"replayed":True}
    if frappe.db.exists(pub.PUBLICATION,s.name) or frappe.db.exists(CANCEL,s.name):raise ValueError("Conflicting closing evidence")
    _scope(s)
    persistent._pending_repost(s,"closing")
    if frappe.db.get_value("Item",s.item,"valuation_method")!="FIFO":raise ValueError("Verified native FIFO required")
    r=review.review(session_id,warehouse)
    validate_review(r)
    if r["plan_digest"]!=expected_digest:raise ValueError("Exact reviewed plan checksum required")
    from qcmc_logic.physical_count_tracked_capture_v2 import verify_current
    verify_current(journal._base(s))
    v=r["plan"]["valuation_preview"]
    p={"session_id":s.name,"item":s.item,"warehouse":warehouse,"actor":actor,"baseline_sha256":s.baseline_sha256,
       "manifest_sha256":s.manifest_sha256,"review_digest":expected_digest,"review_history_sha256":_digest(_serialize({"corrections":r["corrections"],"decisions":r["decision_history"]})),
       "review_decision_id":r["decision_history"][-1]["record_id"],"details":r["details"],"valuation_sha256":v["evidence_sha256"],
       "warehouse_qty":str(sum((quantity(row["book"]) for row in r["details"]),quantity(0))),"stock_value":str(v["stock_value"]),
       "kind":"zero","native_vouchers":[]}
    sp="pcv2_zero_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        sha=pub._insert(CLOSE,p)
        frappe.db.set_value(reserved.DOCTYPE,s.name,{"reservation_state":"Released","released_at":now_datetime(),"released_by":actor,"release_reason":"Tracked zero close "+sha})
        if fail_after_release:raise RuntimeError("Injected zero closing failure")
        return read(s)
    except Exception:
        frappe.db.rollback(save_point=sp);raise

def cancel(session_id,warehouse,expected_sha,reason):
    """Invalidate audit only; no stock reversal, no reopening/re-reservation."""
    if not enabled():raise frappe.PermissionError("Zero adjustment closing disabled")
    actor,s=persistent._access(session_id,warehouse)
    pub.checked_exists(CLOSE,s.name);pub.checked_exists(CANCEL,s.name)
    result=read(s);reason=review._reason(reason)
    if result["publication_sha256"]!=expected_sha:raise ValueError("Exact zero closing checksum required")
    if result["state"]=="Cancelled":
        c=result["cancellation"]
        if c["actor"]!=actor or c["reason"]!=reason:raise ValueError("Conflicting zero cancellation retry")
        return {**result,"replayed":True}
    sp="pcv2_zero_cancel_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        pub._insert(CANCEL,{"session_id":s.name,"item":s.item,"warehouse":warehouse,"actor":actor,
            "close_sha256":expected_sha,"reason":reason,"kind":"zero_audit_invalidation"})
        return read(s)
    except Exception:
        frappe.db.rollback(save_point=sp);raise