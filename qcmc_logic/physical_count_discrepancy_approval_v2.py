"""ERP-Local discrepancy investigation and independent approval journal.

Approvals attest review of documented evidence, not proof of physical stock.
Never publishes corrected location quantities or removes close blockers.
"""
import json
import frappe
from frappe.utils import now_datetime
from qcmc_logic.api import physical_count_cost_review_v2 as review
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_checkpoint_v2 import freeze,inspect_checkpoint
from qcmc_logic.physical_count_discrepancy_v2 import propose
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector
from qcmc_logic.patches.add_physical_count_v2_discrepancy import PROPOSAL,DECISION
from qcmc_logic.utils import check_warehouse_access

def _context(reconciliation,item):
    if frappe.local.site!="erp.qcstyro.local":
        raise frappe.PermissionError("Discrepancy pilot is local only")
    doc,scope,snapshot=review._context(reconciliation)
    if not check_warehouse_access(frappe.session.user,scope.warehouse,require_transact=True):
        raise frappe.PermissionError("Warehouse access denied")
    if item not in snapshot["items"] or not (scope.mode==Mode.FULL or any(
            s.item==item and s.location is None for s in scope.selectors)):
        raise ValueError("Whole-item reservation required to resolve location discrepancy")
    if registry._conflicts_locked(CountScope(scope.warehouse,Mode.PARTIAL,(Selector(item=item),)),exclude=doc.name):
        raise ValueError("Overlapping reservation")
    return doc,scope,snapshot

def _state(snapshot,item):
    data=snapshot["items"][item]
    current=inspect_checkpoint(snapshot,item)
    # Do not approve a correction to a historical book baseline if the item
    # has moved since capture. A separate investigation is required.
    if current["replayed_transfers"] or current.get("replayed_ledger_entries") or current.get("replayed_allocations"):
        raise ValueError("Inventory moved after capture; investigate before approval")
    if current["integrity"]["balanced"]:
        raise ValueError("No existing discrepancy to resolve")
    return {"warehouse_qty":current["integrity"]["warehouse_qty"],
            "locations":current["locations"],"movement_checkpoint":freeze(item,snapshot["warehouse"])}

def _reference(reference,item,warehouse,location):
    if not isinstance(reference,str) or ":" not in reference:
        raise ValueError("Evidence reference must be Document Type:document name")
    kind,name=(s.strip() for s in reference.split(":",1))
    if kind not in ("Storage Allocation","Location Transfer","Stock Reconciliation","Stock Ledger Entry") or not name:
        raise ValueError("Unsupported evidence document")
    doc=frappe.get_doc(kind,name)
    doc.check_permission("read")
    facts=[]
    if kind=="Storage Allocation" and doc.docstatus==1 and doc.status=="Completed" and doc.warehouse==warehouse:
        facts=[{"row":r.name,"qty":r.actual_qty,"uom":r.stock_uom,"source":r.source_document,
                "source_row":r.source_row} for r in doc.locations if r.item_code==item and
               r.actual_location==location and r.status=="VERIFIED"]
    elif kind=="Location Transfer" and doc.docstatus==1 and doc.warehouse==warehouse and doc.item_code==item and location in (doc.source_location,doc.target_location):
        facts=[{"source":doc.source_location,"target":doc.target_location,"qty":doc.quantity,"uom":doc.uom}]
    elif kind=="Stock Reconciliation" and doc.docstatus==1 and doc.custom_physical_count:
        facts=[{"row":r.name,"qty":r.physical_count,"correction":r.cost_acct_cnt,"uom":r.uom}
               for r in doc.custom_physical_count_results if r.item_code==item and r.warehouse==warehouse and
               (r.location or r.inventory_location)==location]
    elif kind=="Stock Ledger Entry" and not doc.is_cancelled and doc.item_code==item and doc.warehouse==warehouse and doc.location==location:
        facts=[{"qty":doc.actual_qty,"voucher_type":doc.voucher_type,"voucher":doc.voucher_no,
                "posting_datetime":str(doc.posting_datetime)}]
    if not facts:
        raise ValueError("Evidence does not match active historical item, warehouse and location")
    return {"doctype":kind,"name":name,"location":location,"sha256":_digest(_serialize(facts)),
            "facts":facts}

def _build(doc,scope,snapshot,item,changes):
    state=_state(snapshot,item)
    if not isinstance(changes,list) or not 1<=len(changes)<=500:
        raise ValueError("Expected 1–500 location corrections")
    plan=propose(state["warehouse_qty"],state["locations"],changes)
    evidence=[]
    uom=frappe.db.get_value("Item",item,"stock_uom")
    whole=frappe.db.get_value("UOM",uom,"must_be_whole_number")
    for row in plan["changes"]:
        loc=row["location"]
        if not frappe.db.exists("Storage Location",{"name":loc,"custom_warehouse":scope.warehouse,"disabled":0,"is_group":0}):
            raise ValueError("Active leaf Storage Location required")
        if whole and row["after"]!=row["after"].to_integral_value():
            raise ValueError("Whole stock UOM required")
        evidence.append(_reference(row["evidence_reference"],item,scope.warehouse,loc))
    return {"reconciliation":doc.name,"item":item,"warehouse":scope.warehouse,
            "baseline_sha256":_digest(_serialize(snapshot)),"state_sha256":_digest(_serialize(state)),
            "changes":changes,"plan":plan,"evidence":evidence,
            "references_checked":True,"quantity_evidence_verified":False,
            "posting_authorized":False,"resolution_authorized":False}

def _load(kind,name):
    rows=frappe.db.sql("select name,reconciliation,item,warehouse,payload_json,payload_sha256,actor,recorded_at from "
        +sessions._table(kind)+" where name=%s for update",(name,),as_dict=True)
    if not rows:
        return None,None
    row=rows[0]
    if _digest(row.payload_json)!=row.payload_sha256:
        raise ValueError("Discrepancy audit checksum mismatch")
    payload=json.loads(row.payload_json)
    if any(payload.get(k)!=row[k] for k in ("reconciliation","item","warehouse","actor")):
        raise ValueError("Discrepancy audit identity mismatch")
    return row,payload

def _insert(kind,key,value,doc,item,warehouse,payload):
    actor=frappe.session.user
    encoded=_serialize({**payload,"actor":actor})
    frappe.get_doc({"doctype":kind,key:value,"reconciliation":doc.name,"item":item,"warehouse":warehouse,
        "payload_json":encoded,"payload_sha256":_digest(encoded),"actor":actor,
        "recorded_at":now_datetime()}).insert(ignore_permissions=True)

def preview(reconciliation,item,changes):
    doc,scope,snapshot=_context(reconciliation,item)
    payload=_build(doc,scope,snapshot,item,changes)
    return {**payload,"preview_digest":_digest(_serialize(payload))}

def record(reconciliation,item,proposal_id,changes,preview_digest):
    doc,scope,snapshot=_context(reconciliation,item)
    proposal_id=sessions._uuid(proposal_id)
    payload=_build(doc,scope,snapshot,item,changes)
    if _digest(_serialize(payload))!=preview_digest:
        raise ValueError("Proposal preview changed; refresh")
    row,old=_load(PROPOSAL,proposal_id)
    if row:
        if old!={**json.loads(_serialize(payload)),"actor":frappe.session.user,"proposal_id":proposal_id}:
            raise ValueError("Proposal ID reused with different content")
        return {"proposal":proposal_id,"replayed":True}
    _insert(PROPOSAL,"proposal_id",proposal_id,doc,item,scope.warehouse,{**payload,"proposal_id":proposal_id})
    return {"proposal":proposal_id,"replayed":False}

def decide(reconciliation,item,proposal_id,decision,reason):
    doc,scope,snapshot=_context(reconciliation,item)
    proposal_id=sessions._uuid(proposal_id)
    row,payload=_load(PROPOSAL,proposal_id)
    if not row or payload.get("proposal_id")!=proposal_id or row.reconciliation!=doc.name or row.item!=item or row.warehouse!=scope.warehouse:
        raise ValueError("Matching proposal required")
    if row.actor==frappe.session.user:
        raise frappe.PermissionError("Independent reviewer cannot approve or reject own proposal")
    if decision not in ("Approved","Rejected") or not isinstance(reason,str) or not reason.strip():
        raise ValueError("Decision and documented reason required")
    prior,previous=_load(DECISION,proposal_id)
    result={"reconciliation":doc.name,"item":item,"warehouse":scope.warehouse,"proposal":proposal_id,
            "proposal_sha256":row.payload_sha256,"decision":decision,"reason":reason.strip(),
            "posting_authorized":False,"resolution_authorized":False}
    if prior:
        if previous!={**result,"actor":frappe.session.user}:
            raise ValueError("Proposal already decided")
        return {"proposal":proposal_id,"decision":decision,"replayed":True}
    if decision=="Approved":
        current=_build(doc,scope,snapshot,item,payload["changes"])
        if json.loads(_serialize(current))!={k:v for k,v in payload.items() if k not in ("actor","proposal_id")}:
            raise ValueError("Proposal or evidence changed; create a new proposal")
        if not current["plan"]["mathematically_balanced"]:
            raise ValueError("Proposed location balances remain inconsistent")
        # One approved proposal per reconciliation/item; no silent supersession.
        for old in frappe.db.sql("select name from "+sessions._table(DECISION)+
                " where reconciliation=%s and item=%s for update",(doc.name,item),as_dict=True):
            _,saved=_load(DECISION,old.name)
            if saved["decision"]=="Approved":
                raise ValueError("Approved proposal already exists; controlled supersession required")
    _insert(DECISION,"proposal",proposal_id,doc,item,scope.warehouse,result)
    return {"proposal":proposal_id,"decision":decision,"replayed":False}

def status(reconciliation,item):
    doc,scope,snapshot=_context(reconciliation,item)
    return _status_locked(doc.name,item)

def _status_locked(reconciliation,item):
    result=[]
    for row in frappe.db.sql("select name from "+sessions._table(PROPOSAL)+
            " where reconciliation=%s and item=%s order by recorded_at,name for update",(reconciliation,item),as_dict=True):
        p,body=_load(PROPOSAL,row.name)
        if body.get("proposal_id")!=p.name or p.reconciliation!=reconciliation or p.item!=item:
            raise ValueError("Proposal identity mismatch")
        d,decision=_load(DECISION,row.name)
        if d and (decision.get("proposal")!=p.name or decision.get("proposal_sha256")!=p.payload_sha256 or d.actor==p.actor):
            raise ValueError("Decision does not match independent proposal")
        result.append({"proposal":p.name,"proposed_by":p.actor,"proposed_at":str(p.recorded_at),
                       "proposal_data":body,"decision":decision,"decided_at":str(d.recorded_at) if d else None,
                       "applied":False})
    return result
