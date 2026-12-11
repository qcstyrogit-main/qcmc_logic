"""Immutable mixed manifest composed of the independently verified native legs."""
import frappe
from frappe.utils import now_datetime
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic import physical_count_tracked_shortage_publication_v2 as issues
from qcmc_logic import physical_count_tracked_redistribution_publication_v2 as transfers

def refs(p):
    return ([("Stock Entry",v["footprint"]["stock_entry"],"transfer") for v in p["transfers"]]+
        [("Location Transfer",v["footprint"]["location_transfer"],"transfer") for v in p["transfers"]]+
        [("Stock Entry",v["footprint"]["voucher"],"issue") for v in p["issues"]]+
        [("Pick List",v["footprint"]["pick"],"issue") for v in p["issues"]]+
        [("Stock Entry",v["footprint"]["voucher"],"receipt") for v in p["receipts"]]+
        [("Storage Allocation",v["footprint"]["allocation"],"receipt") for v in p["receipts"]])

def validate(p,status):
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _verify_gl
    names=refs(p)
    if len({(dt,n) for dt,n,k in names})!=len(names) or not 2<=sum(bool(p[k]) for k in ("transfers","issues","receipts"))<=3 or len(names)>200:
        raise ValueError("Invalid mixed publication manifest")
    if p["transfers"]:transfers.validate(p,status)
    if p["issues"]:issues.validate(p,status)
    for r in p["receipts"]:
        f=r["footprint"]
        if (f["item"],f["warehouse"])!=(p["item"],p["warehouse"]):raise ValueError("Mixed receipt scope mismatch")
        d,a=pub._validate_pair({**p,**r},status)
        if status==1:
            value=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},"stock_value_difference")
            if abs(quantity(value)-quantity(r["value_delta"]))>quantity("0.01"):raise ValueError("Mixed receipt ledger value mismatch")
            _verify_gl(d,quantity(r["value_delta"]))

def publish(s,actor,approval,approval_id,posted,before_loc,before,*,persistent=False,predecessor=None):
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic.physical_count_tracked_operational_v2 import freeze_history
    from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
    from qcmc_logic.physical_count_tracked_valuation_v2 import inspect
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
    _scope(s)
    current=ownership(s.item,s.warehouse,include_evidence=True)
    p={"kind":"mixed","persistent":persistent,"predecessor":predecessor,"session_id":s.name,"item":s.item,"warehouse":s.warehouse,"actor":actor,
        "approval_id":approval_id,"review_digest":approval["plan_digest"],"decision_id":approval["decision_id"],"transfers":[],"issues":[],"receipts":[],
        "before":pub._snapshot(before_loc,before),"after":pub._snapshot(current,inspect(s.item,s.warehouse)),
        "before_history":freeze_history(before_loc["movement_evidence"]),"after_history":freeze_history(current["movement_evidence"]),"checkpoint_at":str(now_datetime())}
    for kind,d,child,ctx in posted:
        if kind=="transfer":
            p["transfers"].append({"footprint":transfers.footprint(d,child),"ledger":[dict(r) for r in transfers.ledger(d)]})
        else:
            bundle=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},"serial_and_batch_bundle")
            if kind=="issue":
                f=issues.footprint(d,child)
                p["issues"].append({"footprint":f,"batch":ctx["batch"],"serial":ctx["serial"],"value_delta":ctx["value_delta"],"bundle":bundle,
                    "pick_bundle":frappe.db.get_value("Pick List Item",f["pick_row"],"serial_and_batch_bundle")})
            elif kind=="receipt":
                f=pub._footprint(d,child)
                p["receipts"].append({"footprint":f,"bundle":bundle,"value_delta":ctx["value_delta"]})
            else:raise ValueError("Unsupported mixed leg")
    validate(p,1)
    return pub._insert(pub.PUBLICATION,p)

def restore(s,actor,reason=None):
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _scope
    p,sha=pub._load(pub.PUBLICATION,s.name)
    if reason is None:_scope(s)
    else:
        from qcmc_logic.physical_count_tracked_persistent_v2 import assert_released
        assert_released(s,p,sha)
    validate(p,2)
    return pub._insert(pub.RESTORATION,{"kind":"mixed","session_id":s.name,"item":s.item,"warehouse":s.warehouse,"actor":actor,"publication_sha256":sha,
        "restored":p["before"],"checkpoint_at":str(now_datetime()),"reason":reason})
