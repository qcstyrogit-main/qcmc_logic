"""Fail closed before unsupported historical native stock valuation replay.

Existing native repost support covers exact published adjustment legs. Replaying
ordinary historical receipts may alter their cost under a restricted worker
principal. Until historical layer replay is verified, protect frozen history
even with the capture/posting feature flags disabled.
"""
import json
import frappe
from frappe.utils import get_datetime,cint
from qcmc_logic.physical_count_session_v2 import _table
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_tracked_publication_v2 as pub

BLOCKER="Historical valuation repost overlaps frozen tracked inventory evidence; independent valuation review required"

def _scopes(doc):
    rows=[]
    if doc.based_on=="Item and Warehouse":
        rows.append(frappe._dict(item_code=doc.item_code,warehouse=doc.warehouse,posting_date=doc.posting_date,posting_time=doc.posting_time))
    elif doc.based_on=="Transaction":
        # Native transaction replay derives its start from the voucher SLEs,
        # not the editable Repost Item Valuation posting timestamp.
        rows.extend(frappe.db.sql("select item_code,warehouse,posting_date,posting_time from "+_table("Stock Ledger Entry")+" where voucher_type=%s and voucher_no=%s",(doc.voucher_type,doc.voucher_no),as_dict=True))
    else:raise frappe.ValidationError("Unsupported valuation repost scope")
    if doc.items_to_be_repost:
        saved=json.loads(doc.items_to_be_repost)
        if not isinstance(saved,list):raise frappe.ValidationError("Invalid saved valuation repost scope")
        rows.extend(frappe._dict(r) for r in saved)
    starts={}
    for r in rows:
        item,warehouse=r.get("item_code"),r.get("warehouse")
        if not item or not warehouse:raise frappe.ValidationError("Exact valuation repost scope required")
        timestamp=get_datetime(r.posting_datetime) if r.get("posting_datetime") else get_datetime(str(r.posting_date)+" "+str(r.posting_time)) if r.get("posting_date") and r.get("posting_time") is not None else None
        if timestamp is None:raise frappe.ValidationError("Exact valuation repost timestamp required")
        k=(warehouse,item)
        if k not in starts or timestamp<starts[k]:starts[k]=timestamp
    return starts

def guard_repost(doc,method=None):
    if not pub.schema_ready() or cint(doc.repost_only_accounting_ledgers):return
    starts=_scopes(doc)
    for warehouse in sorted({w for w,i in starts}):registry._lock_warehouse(warehouse)
    for (warehouse,item),start in sorted(starts.items()):
        rows=frappe.db.sql("select name from "+_table(pub.PUBLICATION)+" where warehouse=%s and item=%s order by name limit 1001 for update",(warehouse,item),as_dict=True)
        if len(rows)>1000:raise frappe.ValidationError("Tracked repost evidence limit exceeded")
        for r in rows:
            p,_=pub._load(pub.PUBLICATION,r.name)
            if (p["item"],p["warehouse"])!=(item,warehouse):raise frappe.ValidationError("Tracked repost evidence scope mismatch")
            # Before-history facts are frozen ledger rows. Do not use the
            # later physical allocation timestamp as a ledger replay cutoff.
            facts=p["before_history"]["facts"]
            if any(start<=get_datetime(f["time"]) for f in facts.values()):
                frappe.throw(BLOCKER,exc=frappe.ValidationError)
