"""Reviewed, exact known-batch excess rate approval. No posting authority."""
import frappe
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect,receipt_contract
from qcmc_logic.physical_count_tracked_review_plan_v2 import fmt
from qcmc_logic.physical_count_session_v2 import _uuid
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.patches.add_physical_count_v2_tracked_excess import DOCTYPE

def candidate(session_id,warehouse,expected_digest,batch,rate,reason,expense_account,cost_center):
    actor,s,original,corrections,decisions,rows,plan,current,digest=review._context(session_id,warehouse)
    _scope(s)
    if not current or digest!=expected_digest or not decisions or decisions[-1]["decision"]!="Reviewed" or decisions[-1]["plan_digest"]!=digest:
        raise ValueError("Current independently reviewed tracked plan required")
    if quantity(plan["shortage_qty"]) or quantity(plan["redistribution_qty"]) or not quantity(plan["excess_qty"]):
        raise ValueError("Only pure tracked batch excess supported")
    excess=[r for r in plan["identities"] if quantity(r["excess_qty"])]
    if len(excess)!=1 or excess[0]["batch"]!=batch or excess[0]["serial"] or not batch:
        raise ValueError("Only one existing batch excess supported; unknown serial investigation required")
    r=excess[0];changes=r["location_changes"]
    if len(changes)!=1 or quantity(changes[0]["delta"])!=quantity(r["excess_qty"]):
        raise ValueError("Exact single destination location required")
    meta=frappe.db.get_value("Item",s.item,["stock_uom","valuation_method","has_batch_no","has_serial_no"],as_dict=True)
    if not meta.has_batch_no or meta.has_serial_no or meta.valuation_method!="FIFO":
        raise ValueError("Only verified batch-only FIFO supported")
    company=frappe.db.get_value("Warehouse",warehouse,"company")
    if not frappe.db.exists("Account",{"name":expense_account,"company":company,"is_group":0,"root_type":"Expense","disabled":0}) or not frappe.db.exists("Cost Center",{"name":cost_center,"company":company,"is_group":0,"disabled":0}):
        raise ValueError("Valid adjustment account and cost center required")
    state=inspect(s.item,warehouse)
    if state["evidence_sha256"]!=plan["valuation_preview"].get("evidence_sha256"):
        raise ValueError("Verified tracked valuation evidence required")
    contract=receipt_contract(state,batch,"",r["excess_qty"],rate,review._reason(reason))
    payload={"session_id":s.name,"plan_digest":digest,"decision_id":decisions[-1]["record_id"],"item":s.item,
        "warehouse":warehouse,"batch":batch,"location":changes[0]["location"],"qty":fmt(contract["quantity"]),
        "rate":fmt(contract["rate"]),"value_delta":fmt(contract["value_delta"]),"valuation_sha256":state["evidence_sha256"],
        "expense_account":expense_account,"cost_center":cost_center,"reason":contract["reason"]}
    return actor,s,rows,state,contract,payload

def approve(session_id,warehouse,record_id,expected_digest,batch,rate,reason,expense_account,cost_center):
    actor,s,rows,state,contract,p=candidate(session_id,warehouse,expected_digest,batch,rate,reason,expense_account,cost_center)
    p.update(record_id=_uuid(record_id),reviewer=actor)
    records=review._records(DOCTYPE,s)
    if review._retry(records,p):return {"record_id":p["record_id"],"replayed":True,"posting_authorized":False}
    review._store(DOCTYPE,s,p,records)
    return {"record_id":p["record_id"],"replayed":False,"posting_authorized":False}

def approved(session_id,warehouse,approval_id,expected_digest):
    actor=review.journal._access(warehouse,"Stock Manager")
    s=review.journal._row(session_id,warehouse)
    records=review._records(DOCTYPE,s)
    if not records or records[-1]["record_id"]!=_uuid(approval_id) or records[-1].get("kind")=="mixed":
        raise ValueError("Latest tracked excess approval required")
    p=records[-1]
    actor,s,rows,state,contract,expected=candidate(session_id,warehouse,expected_digest,p["batch"],p["rate"],p["reason"],p["expense_account"],p["cost_center"])
    if {k:v for k,v in p.items() if k not in ("record_id","reviewer")}!=expected:
        raise ValueError("Tracked excess approval stale")
    return actor,s,rows,state,contract,p
