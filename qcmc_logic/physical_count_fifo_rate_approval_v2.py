"""Independent-of-counter Stock Manager FIFO excess valuation approval.

Append-only, tied to exact frozen baseline, correction history, count plan
and live FIFO queue. Does not authorize operational multi-voucher posting.
"""
import json
import frappe
from frappe.utils import now_datetime
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_session_v2 import _uuid,_table
from qcmc_logic.patches.add_physical_count_v2_fifo_rate_approval import DOCTYPE

def basis(reconciliation,snapshot,row,state,event_count,history):
    return _digest(_serialize({"reconciliation":reconciliation,"baseline":snapshot,
        "row":row,"fifo_queue":state,"event_count":event_count,"correction_ids":list(history)}))

def _rows(reconciliation,item):
    rows=frappe.db.sql("select name,sequence_no,warehouse,payload_json,payload_sha256,approved_by from "
        +_table(DOCTYPE)+" where reconciliation=%s and item=%s order by sequence_no for update",
        (reconciliation,item),as_dict=True)
    result=[]
    for i,r in enumerate(rows,1):
        if r.sequence_no!=i or _digest(r.payload_json)!=r.payload_sha256:
            raise ValueError("FIFO approval checksum or sequence mismatch")
        p=json.loads(r.payload_json)
        if any(p.get(k)!=v for k,v in {"approval_id":r.name,"reconciliation":reconciliation,
                "item":item,"warehouse":r.warehouse,"approved_by":r.approved_by}.items()):
            raise ValueError("FIFO approval identity mismatch")
        if quantity(p["rate"])<=0 or not p["reason"].strip():
            raise ValueError("Invalid FIFO approved rate")
        result.append(p)
    return result

def current(reconciliation,item,warehouse,digest):
    rows=_rows(reconciliation,item)
    if not rows:return {"status":"Required"}
    p=rows[-1]
    if p["basis"]!=digest or p["warehouse"]!=warehouse:
        return {"status":"Stale","approval_id":p["approval_id"]}
    from qcmc_logic.api.physical_count_cost_review_v2 import _participants
    if p["approved_by"] in _participants(reconciliation):
        raise ValueError("FIFO approval is not independent of counter")
    return {"status":"Approved",**p}

@frappe.whitelist(methods=["POST"])
def record(reconciliation,item,approval_id,expected_basis,rate,reason):
    from qcmc_logic import physical_count_lifecycle_v2 as lifecycle
    # preflight enforces actual role, workflow, document/warehouse permissions
    # and acquires the same warehouse mutex as correction writers.
    pre=lifecycle.close_preflight(reconciliation)
    check=pre["valuation_checks"].get(item,{})
    digest=check.get("rate_basis")
    if not digest or digest!=expected_basis or quantity(check["warehouse_delta"])<=0:
        raise ValueError("FIFO excess preview changed or not eligible")
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:
        raise ValueError("Documented FIFO valuation reason required")
    rate=quantity(rate)
    if rate<=0 or rate>quantity("1000000000"):
        raise ValueError("Positive bounded FIFO receipt rate required")
    aid=_uuid(approval_id)
    rows=_rows(reconciliation,item)
    payload={"approval_id":aid,"reconciliation":reconciliation,"item":item,
        "warehouse":pre["warehouse"],"basis":digest,"rate":format(rate.normalize(),"f"),
        "reason":reason.strip(),"approved_by":frappe.session.user}
    for previous in rows:
        if previous["approval_id"]==aid:
            if previous!=payload:raise ValueError("FIFO approval ID reused with different content")
            return {"approval_id":aid,"replayed":True}
    encoded=_serialize(payload)
    frappe.get_doc({"doctype":DOCTYPE,"approval_id":aid,"reconciliation":reconciliation,
        "item":item,"warehouse":pre["warehouse"],"sequence_no":len(rows)+1,"payload_json":encoded,
        "payload_sha256":_digest(encoded),"approved_by":frappe.session.user,"approved_at":now_datetime()}).insert(ignore_permissions=True)
    return {"approval_id":aid,"replayed":False}
