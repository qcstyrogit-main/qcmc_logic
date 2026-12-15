"""ERP-Local persistent discrepancy proposal and approval acceptance."""
from uuid import uuid4
from unittest.mock import patch
from contextlib import contextmanager

@contextmanager
def simulated_actor(user):
    previous=frappe.session.user
    frappe.session.user=user
    try:
        yield
    finally:
        frappe.session.user=previous
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic import physical_count_discrepancy_approval_v2 as service
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.api import physical_count_cost_review_v2 as review
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    original=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    wh,item=original.set_warehouse,"EIEHB1BL50"
    uom=frappe.db.get_value("Item",item,"stock_uom")
    doctypes=(registry.DOCTYPE,baseline.DOCTYPE,service.PROPOSAL,service.DECISION)
    before=tuple(frappe.db.count(d) for d in doctypes)
    name=None;checks=[]
    def reject(fn,cls,message):
        try: fn()
        except cls as exc:
            assert message.lower() in str(exc).lower(),str(exc)
        else: raise AssertionError("Expected rejection: "+message)
    try:
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=original.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1;doc.workflow_state="Draft"
        doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=original.expense_account,original.cost_center
        doc.append("items",{"item_code":item,"warehouse":wh,"qty":7549860,
                            "valuation_rate":172.91272019,"stock_uom":uom})
        doc.insert(ignore_permissions=True);name=doc.name
        with patch.object(registry,"_enabled",return_value=True):
            registry.reserve_scope(name,CountScope(wh,Mode.PARTIAL,(Selector(item=item),)))
            baseline.capture(name,wh)
            doc.reload();doc.workflow_state="For Recon";doc.save(ignore_permissions=True)
            realdoc,scope,snapshot=service._context(name,item)
            state=service._state(snapshot,item)
            assert state["warehouse_qty"]==7549860
            candidates=frappe.db.sql("select l.parent,l.actual_location from "+
                service.sessions._table("Warehouse Allocation Location")+" l join "+
                service.sessions._table("Storage Allocation")+" a on a.name=l.parent "+
                "where a.docstatus=1 and a.status='Completed' and l.status='VERIFIED' "+
                "and l.item_code=%s and a.warehouse=%s order by l.name limit 500",(item,wh),as_dict=True)
            candidate=next(r for r in candidates if r.actual_location in state["locations"]
                and state["locations"][r.actual_location]>1 and frappe.db.exists("Storage Location",
                {"name":r.actual_location,"custom_warehouse":wh,"disabled":0,"is_group":0}))
            loc=candidate.actual_location
            ref="Storage Allocation:"+candidate.parent
            evidence=service._reference(ref,item,wh,loc)
            assert evidence["facts"]
            reject(lambda:service._reference(ref,item,wh,"INVALID-LOCATION"),ValueError,"does not match")
            checks.append("real_document_reference_scope_verified")
            q=state["locations"][loc]
            changes=[{"location":loc,"expected_previous":str(q),"proposed_quantity":str(q-1),
                "reason":"Rollback-only investigation test; not actual stock evidence",
                "evidence_reference":ref}]
            p=service.preview(name,item,changes)
            assert not p["plan"]["mathematically_balanced"]
            assert not p["quantity_evidence_verified"]
            pid=str(uuid4())
            reject(lambda:service.record(name,item,pid,changes,"wrong"),ValueError,"preview changed")
            assert not frappe.db.exists(service.PROPOSAL,pid)
            service.record(name,item,pid,changes,p["preview_digest"])
            assert service.record(name,item,pid,changes,p["preview_digest"])["replayed"]
            checks.append("proposal_persisted_and_idempotent")
            reject(lambda:service.decide(name,item,pid,"Approved","test"),frappe.PermissionError,"own proposal")
            checks.append("actual_self_approval_rejected")
            # Separate actor/permission path simulated; actual record writes and
            # checksums are exercised. No actual inventory correction is proposed.
            other=frappe.db.get_value("User",{"enabled":1,"name":["not in",[frappe.session.user,"Guest"]]},"name")
            assert other
            context=(realdoc,scope,snapshot)
            with patch.object(service,"_context",return_value=context),patch.object(service,"_reference",return_value=evidence),simulated_actor(other):
                reject(lambda:service.decide(name,item,pid,"Approved","test"),ValueError,"inconsistent")
                service.decide(name,item,pid,"Rejected","Test incomplete proposal")
                checks.append("unbalanced_proposal_rejected_by_second_actor")
            # Balanced synthetic state fixture, NOT a correction of actual inventory.
            synthetic={"warehouse_qty":100,"locations":{loc:120},"movement_checkpoint":{"fixture":True}}
            balanced=[{"location":loc,"expected_previous":"120","proposed_quantity":"100",
                       "reason":"Synthetic discrepancy test","evidence_reference":ref}]
            bid=str(uuid4())
            with patch.object(service,"_state",return_value=synthetic):
                p=service.preview(name,item,balanced)
                assert p["plan"]["mathematically_balanced"]
                service.record(name,item,bid,balanced,p["preview_digest"])
                with patch.object(service,"_context",return_value=context),patch.object(service,"_reference",return_value=evidence),simulated_actor(other):
                    with patch.object(service,"_state",return_value={**synthetic,"movement_checkpoint":{"fixture":False}}):
                        reject(lambda:service.decide(name,item,bid,"Approved","Test"),ValueError,"changed")
                    service.decide(name,item,bid,"Approved","Synthetic independent review")
                    assert service.decide(name,item,bid,"Approved","Synthetic independent review")["replayed"]
                    reject(lambda:service.decide(name,item,bid,"Rejected","Changed"),ValueError,"already decided")
                checks.append("balanced_approval_stale_check_and_idempotency")
            status=service.status(name,item)
            assert len(status)==2 and all(not r["applied"] for r in status)
            assert {r["decision"]["decision"] for r in status}=={"Rejected","Approved"}
            assert service._state(snapshot,item)["warehouse_qty"]==7549860
            assert frappe.db.get_value("Stock Reconciliation",name,"docstatus")==0
            checks.append("audit_status_no_stock_mutation")
            from qcmc_logic.physical_count_lifecycle_v2 import close_preflight
            result=close_preflight(name)
            assert any(b["code"]=="CURRENT_INVENTORY_DISCREPANCY" for b in result["blockers"])
            assert {r["decision"] for r in result["discrepancy_investigations"][item]}=={"Approved","Rejected"}
            assert result["plan"] is None and not result["posting_authorized"]
            checks.append("approval_does_not_bypass_close_blocker")
            frappe.db.savepoint("pcv2_tamper")
            frappe.db.set_value(service.PROPOSAL,bid,"payload_json","{}")
            reject(lambda:service.status(name,item),ValueError,"checksum")
            frappe.db.rollback(save_point="pcv2_tamper")
            checks.append("audit_checksum_tamper_rejected")
    finally:
        frappe.db.rollback()
    assert tuple(frappe.db.count(d) for d in doctypes)==before
    assert name and not frappe.db.exists("Stock Reconciliation",name)
    assert frappe.db.get_value("Stock Reconciliation",original.name,"docstatus")==0
    return {"passed":len(checks),"checks":checks,"rollback_verified":True,
            "synthetic_approval_state_and_second_actor_permissions_simulated":True,
            "feature_enabled":False,"posting_authorized":False}
