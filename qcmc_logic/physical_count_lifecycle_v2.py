"""Local V2 lifecycle orchestration: atomic start and read-only close preflight.

The legacy projection is still diagnostic. No posting path is authorized here.
No migration of old counts, implicit zero, or bypass of inventory guards.
"""
from uuid import uuid4

import frappe
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic.api import physical_count_cost_review_v2 as review
from qcmc_logic.inventory_balance_v2 import inspect_items
from qcmc_logic.physical_count_scope_v2 import CountScope
from qcmc_logic.physical_count_net_posting_v2 import batch_plan
from qcmc_logic.physical_count_close_v2 import native_rows
from qcmc_logic.utils import check_warehouse_access


def _local_only():
    if frappe.local.site!="erp.qcstyro.local":
        raise frappe.PermissionError("V2 lifecycle pilot is local only")
    registry._require_enabled()


def start(reconciliation,warehouse,mode,selectors):
    """Reserve and capture together. Caller owns the outer DB transaction."""
    _local_only()
    actor=sessions._actor("Stock User")
    scope=CountScope.from_payload(warehouse,mode,selectors)
    if any(s.item is None for s in scope.selectors):
        raise ValueError('Baseline capture currently requires explicit item scopes')
    # Discover full-warehouse items only after obtaining the warehouse mutex.
    if not check_warehouse_access(actor,warehouse,require_transact=True):
        raise frappe.PermissionError("Warehouse transaction access denied")
    savepoint="pcv2_start_"+uuid4().hex
    frappe.db.savepoint(savepoint)
    try:
        registry._lock_warehouse(warehouse)
        rows=frappe.db.sql("select docstatus,workflow_state,set_warehouse,custom_physical_count from "
            +sessions._table("Stock Reconciliation")+" where name=%s for update",(reconciliation,),as_dict=True)
        if len(rows)!=1 or rows[0].docstatus!=0 or rows[0].workflow_state!="Draft" or not rows[0].custom_physical_count or rows[0].set_warehouse!=warehouse:
            raise ValueError("Saved matching Draft Physical Count required")
        doc=frappe.get_doc("Stock Reconciliation",reconciliation)
        doc.check_permission("write")
        if frappe.db.sql("select name from "+sessions._table("QCMC Physical Count Result")+" where parent=%s limit 1 for update",(reconciliation,)):
            raise ValueError("Legacy count rows cannot be mixed with V2")
        if frappe.db.sql("select name from "+sessions._table("Physical Count Submission")+" where reconciliation=%s limit 1 for update",(reconciliation,)):
            raise ValueError("Existing legacy submissions must be reviewed separately")
        reservation=registry.reserve_scope(reconciliation,scope)
        # A previously reserved count without a snapshot cannot acquire a
        # later baseline after counting has begun.
        has_baseline=frappe.db.exists(baseline.DOCTYPE,{"reservation":reservation["reservation"]})
        if not has_baseline and (frappe.db.exists(journal.DOCTYPE,{"reconciliation":reconciliation})
            or frappe.db.exists(sessions.DOCTYPE,{"reconciliation":reconciliation})):
            raise ValueError("Baseline cannot be captured after counting starts")
        result=baseline.capture(reservation["reservation"],warehouse)
        return {"reservation":reservation["reservation"],"created":reservation["created"],
                "baseline_created":result["created"],"cutoff":result["snapshot"]["captured_at"],
                "items":len(result["snapshot"]["items"]),"diagnostic_only":True,
                "posting_authorized":False}
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


def close_preflight(reconciliation):
    """Compare frozen counts to a fresh projection, never perform stock posting."""
    _local_only()
    doc,scope,snapshot=review._context(reconciliation)
    if not check_warehouse_access(frappe.session.user,scope.warehouse,require_transact=True):
        raise frappe.PermissionError("Warehouse transaction access denied")
    original,event_count=review._original(doc.name,scope)
    effective,latest,history=review._corrections(doc.name,original,scope)
    report=review.project(scope,snapshot,original,effective,latest)
    blockers=list(report["blockers"])+sessions.readiness(sessions._sessions(doc.name))
    if frappe.db.exists("Physical Count Submission",{"reconciliation":doc.name}):
        blockers.append({"code":"LEGACY_SUBMISSION_PRESENT"})
    if doc.get("custom_physical_count_results"):
        blockers.append({"code":"LEGACY_DETAIL_PRESENT"})
    cutoffs={item:{"warehouse_qty":data["ledger"]["quantity"],
                   "valuation_rate":data["ledger"]["valuation_rate"],"locations":data["locations"]}
             for item,data in snapshot["items"].items()}
    current=inspect_items(scope.warehouse,list(cutoffs))
    counts={item:{loc:q for (sku,loc),q in effective.items() if sku==item} for item in cutoffs}
    from qcmc_logic.physical_count_checkpoint_v2 import inspect_checkpoint
    for item,state in current.items():
        try:
            inspect_checkpoint(snapshot,item)
        except ValueError as exc:
            blockers.append({"item":item,"code":"CHECKPOINT_REVIEW_REQUIRED","reason":str(exc)})
        if not state["balanced"]:
            blockers.append({"item":item,"code":"CURRENT_INVENTORY_DISCREPANCY"})
        for selector in scope.selectors:
            if selector.item==item and selector.location and selector.location not in counts[item]:
                blockers.append({"item":item,"location":selector.location,"code":"EXPLICIT_SCOPE_COUNT_MISSING"})
    full_coverage=None
    if scope.mode.value=='Full Warehouse':
        from qcmc_logic.physical_count_full_scope_v2 import coverage,discover,leaf_locations
        if not snapshot.get('full_warehouse_manifest'):
            blockers.append({'code':'FULL_WAREHOUSE_MANIFEST_REQUIRED'})
        else:
            try:
                from qcmc_logic.physical_count_location_inspection_v2 import inspect
                full_coverage=coverage(snapshot['full_warehouse_manifest'],effective,
                                       discover(scope.warehouse),leaf_locations(scope.warehouse),inspect(snapshot,effective))
                blockers.extend(full_coverage['blockers'])
            except ValueError as exc:
                blockers.append({'code':'FULL_WAREHOUSE_DISCOVERY_FAILED','reason':str(exc)})
    plan=None
    valuation_checks={}
    multi_candidate=None
    multi_candidate_blockers=[]
    if not blockers:
        try:
            plan=batch_plan(scope,cutoffs,current,counts)
            native_rows(plan)
            from qcmc_logic.physical_count_fifo_v2 import assess
            valuation_checks,valuation_blockers=assess(plan)
            if valuation_blockers:
                blockers.extend(valuation_blockers)
                if all(b["code"]=="FIFO_NATIVE_ADJUSTMENT_UNVERIFIED" for b in valuation_blockers):
                    from copy import deepcopy
                    from qcmc_logic.physical_count_fifo_rate_approval_v2 import basis,current as approved_rate
                    from qcmc_logic.physical_count_fifo_adjustment_v2 import adjustment
                    from qcmc_logic.inventory_balance_v2 import quantity,EPSILON
                    candidate_plan=deepcopy(plan)
                    candidate_plan["native_voucher_mode"]="multi"
                    for row in candidate_plan["main_items"]:
                        sku=row["item_code"]
                        delta=quantity(row["warehouse_delta"])
                        fifo=valuation_checks.get(sku)
                        row["native_method"]=None if abs(delta)<=EPSILON else "Stock Reconciliation"
                        if fifo and delta < -EPSILON:
                            row["native_method"]="Material Issue"
                            row["fifo_contract"]=fifo["native_adjustment_candidate"]
                            row["estimated_value_delta"]=row["fifo_contract"]["value_delta"]
                        elif fifo and delta > EPSILON:
                            digest=basis(doc.name,snapshot,row,fifo["native_queue"],event_count,history)
                            fifo["rate_basis"]=digest
                            approval=approved_rate(doc.name,sku,scope.warehouse,digest)
                            fifo["rate_approval"]=approval
                            if approval["status"]!="Approved":
                                multi_candidate_blockers.append({"item":sku,"code":"FIFO_RATE_"+approval["status"].upper()})
                                continue
                            row["native_method"]="Material Receipt"
                            row["fifo_contract"]=adjustment(fifo["native_queue"],delta,
                                receipt_rate=approval["rate"],reason=approval["reason"])
                            row["estimated_value_delta"]=row["fifo_contract"]["value_delta"]
                            row["rate_approval"]=approval
                    if not multi_candidate_blockers:
                        from qcmc_logic.physical_count_multi_voucher_v2 import groups
                        candidate_plan["fifo_valuation_evidence"]=valuation_checks
                        groups(candidate_plan)
                        multi_candidate=candidate_plan
                plan=None
            elif valuation_checks:
                # Include the exact native queue in the reviewed plan digest
                # and immutable close audit, not just the net quantity.
                plan["fifo_valuation_evidence"]=valuation_checks
        except ValueError as exc:
            plan=None
            blockers.append({"code":"NET_PLAN_REJECTED","reason":str(exc)})
    from qcmc_logic.physical_count_discrepancy_v2 import requirements
    discrepancies={item:requirements(state["warehouse_qty"],state["locations"])
                   for item,state in current.items() if not state["balanced"]}
    from qcmc_logic.physical_count_discrepancy_approval_v2 import _status_locked
    investigation={}
    for item in discrepancies:
        investigation[item]=[{"proposal":row["proposal"],"decision":
            row["decision"]["decision"] if row["decision"] else "Pending",
            "applied":False} for row in _status_locked(doc.name,item)]
    # Staged corrections can produce a separate diagnostic planning candidate.
    # The original blockers and actual posting plan are never relaxed here.
    from qcmc_logic.physical_count_location_correction_v2 import DOCTYPE as STAGED, inspect_staged
    staged={}
    corrected_cutoffs=dict(cutoffs)
    corrected_current=dict(current)
    for item in cutoffs:
        if not frappe.db.exists(STAGED,{"reconciliation":doc.name,"item":item}):
            continue
        try:
            entry=inspect_staged(doc.name,item)
            projection=entry["projection"]
            staged[item]=entry
            corrected_cutoffs[item]={**cutoffs[item],"locations":projection["locations"]}
            corrected_current[item]={**current[item],**projection["integrity"],
                                     "locations":projection["locations"]}
        except ValueError as exc:
            blockers.append({"item":item,"code":"STAGED_LOCATION_CORRECTION_INVALID","reason":str(exc)})
    candidate=None
    candidate_blockers=[b for b in blockers if not (b.get("item") in staged and
        b["code"] in ("EXISTING_INVENTORY_DISCREPANCY","CURRENT_INVENTORY_DISCREPANCY"))]
    if staged and not candidate_blockers:
        try:
            candidate=batch_plan(scope,corrected_cutoffs,corrected_current,counts)
            native_rows(candidate)
        except ValueError as exc:
            candidate=None
            candidate_blockers.append({"code":"STAGED_CANDIDATE_REJECTED","reason":str(exc)})
    return {"reconciliation":doc.name,"warehouse":scope.warehouse,"cutoff":snapshot["captured_at"],
            "location_discrepancies":discrepancies,"discrepancy_investigations":investigation,
            "staged_location_corrections":staged,"staged_candidate_plan":candidate,
            "staged_candidate_blockers":candidate_blockers,
            "full_warehouse_coverage":full_coverage,
            "event_count":event_count,"correction_count":len(history),"blockers":blockers,
            "multi_voucher_candidate":multi_candidate,"multi_voucher_candidate_blockers":multi_candidate_blockers,
            "plan":plan,"valuation_checks":valuation_checks,"diagnostic_only":True,"posting_authorized":False,
            "remaining_gate":"Authoritative historical location projection and atomic workflow posting not enabled"}
