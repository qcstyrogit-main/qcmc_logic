"""Scoped corrected book-location projection, not a global inventory write.

An independent approved investigation can be staged for review. Staging does
not authorize Close Inventory or change stock, historical allocations or GL.
Every read revalidates the original checkpoint and historical references.
"""
import json
from decimal import Decimal
import frappe
from qcmc_logic import physical_count_discrepancy_approval_v2 as approvals
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.inventory_balance_v2 import quantity,integrity,EPSILON
from qcmc_logic.patches.add_physical_count_v2_location_correction import DOCTYPE


def corrected_projection(book,original,proposed):
    """Pure validation, retaining explicit original and corrected quantities."""
    book=quantity(book)
    before={k:quantity(v) for k,v in original.items()}
    after={k:quantity(v) for k,v in proposed.items()}
    if not set(before)<=set(after) or any(not k or v<0 for k,v in after.items()):
        raise ValueError("Incomplete or negative corrected location balances")
    if not integrity(book,after)["balanced"]:
        raise ValueError("Corrected projection must conserve warehouse stock")
    return {"warehouse_qty":book,"original_locations":before,"locations":after,
        "location_deltas":{k:v-before.get(k,Decimal(0)) for k,v in after.items()},
        "original_integrity":integrity(book,before),"integrity":integrity(book,after),
        "warehouse_delta":Decimal(0),"stock_posting_authorized":False,
        "global_balance_applied":False,"diagnostic_only":True}


def _approved(doc,scope,snapshot,item,proposal_id):
    p,body=approvals._load(approvals.PROPOSAL,proposal_id)
    d,decision=approvals._load(approvals.DECISION,proposal_id)
    if not p or not d or p.reconciliation!=doc.name or p.item!=item or p.warehouse!=scope.warehouse:
        raise ValueError("Matching approved proposal required")
    if (body.get("proposal_id")!=p.name or d.reconciliation!=p.reconciliation or d.item!=p.item
        or d.warehouse!=p.warehouse or decision.get("proposal")!=p.name
        or decision.get("proposal_sha256")!=p.payload_sha256 or d.actor==p.actor
        or decision.get("decision")!="Approved"):
        raise ValueError("Matching independent approval required")
    current=approvals._build(doc,scope,snapshot,item,body["changes"])
    if json.loads(_serialize(current))!={k:v for k,v in body.items() if k not in ("actor","proposal_id")}:
        raise ValueError("Approved proposal or evidence changed")
    if not current["plan"]["mathematically_balanced"]:
        raise ValueError("Approved proposal remains unbalanced")
    return p,d,current


def _projection(current):
    # Reconstruct original quantities by reversing only the explicit proposed
    # changes. The source proposal was rebuilt against current signed evidence.
    plan=current["plan"]
    original=dict(plan["proposed_locations"])
    for row in plan["changes"]:
        original[row["location"]]=row["before"]
    return corrected_projection(plan["original_integrity"]["warehouse_qty"],original,plan["proposed_locations"])


def stage(reconciliation,item,proposal_id,reason):
    """Internal staging only, explicitly by the independent approving reviewer."""
    doc,scope,snapshot=approvals._context(reconciliation,item)
    proposal_id=sessions._uuid(proposal_id)
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:
        raise ValueError("Documented staging justification required")
    p,d,current=_approved(doc,scope,snapshot,item,proposal_id)
    if frappe.session.user!=d.actor:
        raise frappe.PermissionError("Only the independent approving reviewer may stage this correction")
    projection=_projection(current)
    payload={"proposal":p.name,"proposal_sha256":p.payload_sha256,"decision_sha256":d.payload_sha256,
        "reconciliation":doc.name,"warehouse":scope.warehouse,"item":item,
        "state_sha256":current["state_sha256"],"baseline_sha256":current["baseline_sha256"],
        "reason":reason.strip(),"projection":projection}
    row,old=approvals._load(DOCTYPE,proposal_id)
    if row:
        if old!={**json.loads(_serialize(payload)),"actor":frappe.session.user}:
            raise ValueError("Correction already staged with different content")
        return {"proposal":proposal_id,"staged":True,"replayed":True,"projection":projection}
    if frappe.db.sql("select name from "+sessions._table(DOCTYPE)+
            " where reconciliation=%s and item=%s for update",(doc.name,item)):
        raise ValueError("An item correction is already staged")
    approvals._insert(DOCTYPE,"proposal",proposal_id,doc,item,scope.warehouse,payload)
    return {"proposal":proposal_id,"staged":True,"replayed":False,"projection":projection}


def inspect_staged(reconciliation,item):
    """Read an independently staged projection within its original reservation."""
    doc,scope,snapshot=approvals._context(reconciliation,item)
    rows=frappe.db.sql("select name from "+sessions._table(DOCTYPE)+
        " where reconciliation=%s and item=%s for update",(doc.name,item),as_dict=True)
    if not rows:
        return None
    if len(rows)!=1:
        raise ValueError("Multiple staged location corrections")
    row,payload=approvals._load(DOCTYPE,rows[0].name)
    p,d,current=_approved(doc,scope,snapshot,item,row.name)
    projection=_projection(current)
    if (row.actor!=d.actor or row.warehouse!=scope.warehouse or payload.get("proposal")!=p.name
        or payload.get("proposal_sha256")!=p.payload_sha256 or payload.get("decision_sha256")!=d.payload_sha256
        or payload.get("state_sha256")!=current["state_sha256"] or payload.get("baseline_sha256")!=current["baseline_sha256"]
        or payload.get("projection")!=json.loads(_serialize(projection))):
        raise ValueError("Staged correction evidence mismatch")
    return {"proposal":p.name,"staged":True,"reviewed_by":d.actor,
            "staged_at":str(row.recorded_at),"projection":projection}
