"""Rollback-only integrated Close Inventory rehearsal.

No public API or persistent closing path. Operational location readers are
not yet unified. Even successful rehearsals roll back parent, voucher, audit
and reservation release. A server-only context authorizes exactly the two
document instances being submitted, not caller-provided flags.
"""
from contextvars import ContextVar
from uuid import uuid4
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic import physical_count_lifecycle_v2 as lifecycle
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_close_v2 as close
from qcmc_logic.physical_count_final_distribution_v2 import final_distribution
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON
from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance

_context=ContextVar("pcv2_close_rehearsal",default=None)

def authorized(doc,method):
    ctx=_context.get()
    if not ctx or frappe.local.site!="erp.qcstyro.local" or not registry._enabled():
        return False
    if method not in ("before_validate","before_submit"):
        return False
    if doc is ctx["parent"]:
        return doc.name==ctx["reconciliation"] and doc.set_warehouse==ctx["warehouse"] and doc.workflow_state=="Close Inventory"
    if doc is ctx.get("native"):
        if doc.doctype=="Stock Entry" and ctx.get("multi_rehearsal"):
            return doc.purpose==ctx.get("native_method") and doc.stock_entry_type==doc.purpose and doc.purpose in ("Material Issue","Material Receipt")
        return doc.doctype=="Stock Reconciliation" and not doc.custom_physical_count and doc.set_warehouse==ctx["warehouse"]
    return False

def authorize_movement(doc,method,touches):
    if not authorized(doc,method) or method!="before_submit":
        return False
    ctx=_context.get()
    if any(wh!=ctx["warehouse"] or item not in ctx["items"] for wh,item,loc in touches):
        raise ValueError("Closing voucher footprint exceeds approved plan")
    from qcmc_logic.physical_count_movement_guard_v2 import check_touches
    conflicts=check_touches(touches)
    if any(r["reconciliation"]!=ctx["reconciliation"] for r in conflicts):
        raise ValueError("Another active reservation blocks closing adjustment")
    return True

def persistence_enabled():
    from qcmc_logic.physical_count_published_balance_v2 import enabled
    return enabled() and str(frappe.conf.get("qcmc_physical_count_v2_persistent_close",0)).lower() in ("1","true")

def multi_persistence_enabled():
    return persistence_enabled() and str(frappe.conf.get("qcmc_physical_count_v2_persistent_multi_close",0)).lower() in ("1","true")

def close_multi_local(reconciliation, *, expected_plan_digest):
    """Separate internal opt-in; never commits and has no public endpoint."""
    if not multi_persistence_enabled():
        raise frappe.PermissionError("Persistent multi-voucher close is disabled")
    if not isinstance(expected_plan_digest,str) or len(expected_plan_digest)!=64:
        raise ValueError("Reviewed multi-voucher candidate digest required")
    return _execute(reconciliation,persistent=True,multi_rehearsal=True,expected_plan_digest=expected_plan_digest)

def close_local(reconciliation, *, expected_plan_digest=None):
    """Internal opt-in local transaction. No commit, no public API."""
    if not persistence_enabled():
        raise frappe.PermissionError("Persistent V2 close is disabled")
    return _execute(reconciliation,persistent=True,expected_plan_digest=expected_plan_digest)

def rehearse(reconciliation, *, fail_after_release=False, after_publication=None):
    """Execute real document operations, always undo all writes. No commit."""
    return _execute(reconciliation,fail_after_release=fail_after_release,after_publication=after_publication)

def rehearse_multi(reconciliation, *, expected_plan_digest, after_publication=None, fail_after_release=False):
    """Internal, rollback-only operational multi-voucher acceptance."""
    if not expected_plan_digest:
        raise ValueError("Reviewed multi-voucher candidate digest required")
    return _execute(reconciliation,multi_rehearsal=True,expected_plan_digest=expected_plan_digest,
        after_publication=after_publication,fail_after_release=fail_after_release)

def _execute(reconciliation, *, persistent=False, fail_after_release=False, after_publication=None, expected_plan_digest=None, multi_rehearsal=False):
    lifecycle._local_only()
    if _context.get() is not None:
        raise ValueError("Nested close rehearsal prohibited")
    sp="pcv2_rehearse_"+uuid4().hex
    frappe.db.savepoint(sp)
    token=None
    success=False
    try:
        if persistent:
            if not persistence_enabled() or (multi_rehearsal and not multi_persistence_enabled()) or fail_after_release or after_publication is not None:
                raise frappe.PermissionError("Invalid persistent close configuration")
            from qcmc_logic.physical_count_session_v2 import _actor,_table
            from qcmc_logic.utils import check_warehouse_access
            actor=_actor("Stock Manager")
            wh=frappe.db.get_value("Stock Reconciliation",reconciliation,"set_warehouse")
            if not wh or not check_warehouse_access(actor,wh,require_transact=True):
                raise frappe.PermissionError("Warehouse transaction access denied")
            registry._lock_warehouse(wh)
            locked=frappe.db.sql("select docstatus,workflow_state,set_warehouse from "+_table("Stock Reconciliation")
                +" where name=%s for update",(reconciliation,),as_dict=True)
            if len(locked)!=1 or locked[0].set_warehouse!=wh:
                raise ValueError("Closing document changed")
            if locked[0].docstatus==1:
                parent=frappe.get_doc("Stock Reconciliation",reconciliation)
                parent.check_permission("read");parent.check_permission("submit")
                audit,plan=close.load_audit(reconciliation)
                if (plan.get("native_voucher_mode")=="multi")!=multi_rehearsal:
                    raise ValueError("Close request mode differs from completed audit")
                if expected_plan_digest is not None and expected_plan_digest!=audit.plan_sha256:
                    raise ValueError("Close preview differs from completed audit")
                from qcmc_logic import physical_count_published_balance_v2 as published
                ids=[]
                for row in plan["main_items"]:
                    records=[r for r in published._rows(wh,row["item_code"]) if r.reconciliation==reconciliation]
                    if len(records)!=1:
                        raise ValueError("Closed reconciliation publication missing or duplicated")
                    p=published._decode(records[0]);published._check_parent(p)
                    ids.append(p["publication_id"])
                vouchers={r["method"]:r["voucher_name"] for r in close.voucher_references(audit,plan)} if multi_rehearsal else {}
                success=True
                return {"reconciliation":reconciliation,"native_voucher":audit.native_voucher,
                        "native_vouchers":vouchers,"publications":ids,"parent_submitted":True,"reservation_released":True,
                        "rollback_only":False,"replayed":True}
        pre=lifecycle.close_preflight(reconciliation)
        if multi_rehearsal:
            if not pre.get("multi_voucher_candidate") or any(b["code"]!="FIFO_NATIVE_ADJUSTMENT_UNVERIFIED" for b in pre["blockers"]):
                raise ValueError("Multi-voucher rehearsal requires a fully reviewed candidate")
            plan=pre["multi_voucher_candidate"]
            # No invented pick/putaway attribution: mixed-sign location deltas
            # need their own reviewed redistribution/attribution policy.
            for row in plan["main_items"]:
                method=row["native_method"]
                deltas=[quantity(v) for v in row["location_deltas"].values()]
                if (method=="Material Issue" and any(v>0 for v in deltas)) or (method=="Material Receipt" and any(v<0 for v in deltas)):
                    raise ValueError("Mixed-direction FIFO location changes require explicit attribution")
        else:
            if pre["blockers"] or not pre["plan"]:
                raise ValueError("Closing preflight has unresolved blockers")
            plan=pre["plan"]
        from qcmc_logic.physical_count_baseline_v2 import _digest,_serialize
        if expected_plan_digest is not None and expected_plan_digest!=_digest(_serialize(plan)):
            raise ValueError("Close preview changed; refresh and review")
        parent=frappe.get_doc("Stock Reconciliation",reconciliation)
        parent.check_permission("submit")
        wh=pre["warehouse"]
        if not parent.expense_account or not parent.cost_center:
            raise ValueError("Configured adjustment account and cost center required")
        # Nonzero FIFO adjustments can collapse native cost layers. Permit
        # only verified zero-net FIFO redistribution, and preserve its queue.
        from qcmc_logic.physical_count_fifo_v2 import assess,inspect_fifo
        fifo_before,valuation_blockers=assess(plan)
        if valuation_blockers and not (multi_rehearsal and all(b["code"]=="FIFO_NATIVE_ADJUSTMENT_UNVERIFIED" for b in valuation_blockers)):
            raise ValueError("Unsupported valuation or tracked posting")
        for row in plan["main_items"]:
            item=frappe.get_doc("Item",row["item_code"])
            if item.has_batch_no or item.has_serial_no or item.valuation_method not in ("Moving Average","FIFO"):
                raise ValueError("Explicit supported untracked valuation required")
            if row.get("valuation_override_reason"):
                raise ValueError("Valuation overrides not authorized")
        ctx={"parent":parent,"native":None,"reconciliation":reconciliation,
            "warehouse":wh,"items":{r["item_code"] for r in plan["main_items"]},"multi_rehearsal":multi_rehearsal}
        token=_context.set(ctx)
        def post_native(rows):
            doc=frappe.new_doc("Stock Reconciliation")
            ctx["native"]=doc
            doc.company,doc.purpose=parent.company,"Stock Reconciliation"
            doc.custom_physical_count=0
            doc.set_warehouse=wh
            doc.posting_date,doc.posting_time=nowdate(),nowtime()
            doc.expense_account,doc.cost_center=parent.expense_account,parent.cost_center
            for row in rows:
                doc.append("items",{"item_code":row["item_code"],"warehouse":wh,
                    "qty":row["qty"],"valuation_rate":row["valuation_rate"],
                    "stock_uom":frappe.db.get_value("Item",row["item_code"],"stock_uom")})
            doc.insert()
            doc.submit()
            return doc.name
        def persist(p,voucher):
            close.save_audit(reconciliation,wh,p,voucher)
        def verify(p,voucher):
            final_distribution(reconciliation)
            if voucher:
                rows=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Stock Reconciliation",
                    "voucher_no":voucher,"is_cancelled":0},fields=["item_code","warehouse","qty_after_transaction","stock_value_difference"])
                expected={r["item_code"]:r for r in p["main_items"] if abs(quantity(r["warehouse_delta"]))>EPSILON}
                if len(rows)!=len(expected) or {r.item_code for r in rows}!=set(expected):
                    raise ValueError("Unexpected native stock ledger rows")
                for r in rows:
                    row=expected[r.item_code]
                    if r.warehouse!=wh or abs(quantity(r.qty_after_transaction)-quantity(row["target_qty"]))>EPSILON:
                        raise ValueError("Native stock ledger target mismatch")
                    if abs(quantity(r.stock_value_difference)-quantity(row["estimated_value_delta"]))>quantity("0.01"):
                        raise ValueError("Native stock value differs from verified Moving Average estimate")
                gl=frappe.get_all("GL Entry",filters={"voucher_type":"Stock Reconciliation","voucher_no":voucher,"is_cancelled":0},fields=["account","cost_center","debit","credit"])
                if abs(sum((quantity(r.debit)-quantity(r.credit) for r in gl),quantity(0)))>quantity("0.01"):
                    raise ValueError("Unbalanced native GL")
                if frappe.db.get_value("Company",parent.company,"enable_perpetual_inventory"):
                    from collections import defaultdict
                    def account_totals(entries):
                        totals=defaultdict(lambda:quantity(0))
                        for r in entries:
                            totals[(r.get("account"),r.get("cost_center") or "")]+=quantity(r.get("debit") or 0)-quantity(r.get("credit") or 0)
                        return totals
                    expected_gl=account_totals(frappe.get_doc("Stock Reconciliation",voucher).get_gl_entries())
                    actual_gl=account_totals(gl)
                    if any(abs(expected_gl[k]-actual_gl[k])>quantity("0.01") for k in set(expected_gl)|set(actual_gl)):
                        raise ValueError("Native GL account totals differ from ERPNext calculation")
        def finalize(p,voucher):
            parent.set("items",[])
            for row in p["main_items"]:
                parent.append("items",{"item_code":row["item_code"],"warehouse":wh,
                    "qty":float(row["target_qty"]),"valuation_rate":float(row["valuation_rate"]),
                    "stock_uom":frappe.db.get_value("Item",row["item_code"],"stock_uom")})
            parent.workflow_state="Close Inventory"
            parent.submit()
            if frappe.db.get_value("Stock Reconciliation",parent.name,"docstatus")!=1:
                raise ValueError("Parent submission failed")
            if frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Stock Reconciliation","voucher_no":parent.name}):
                raise ValueError("Physical count parent created duplicate stock ledger")
            if not registry.release_closed(parent.name,wh,"Rollback-only close rehearsal"):
                raise ValueError("Reservation release failed")
            if fail_after_release:
                raise RuntimeError("Injected failure after release")
        if multi_rehearsal:
            from qcmc_logic import physical_count_multi_voucher_v2 as multi
            def post(method,rows):
                if method=="Stock Reconciliation":
                    from qcmc_logic.physical_count_close_v2 import native_rows
                    name=post_native(native_rows({"main_items":rows}))
                    return frappe.get_doc("Stock Reconciliation",name)
                doc=frappe.new_doc("Stock Entry")
                ctx["native"]=doc
                ctx["native_method"]=method
                doc.company,doc.purpose,doc.stock_entry_type=parent.company,method,method
                doc.posting_date,doc.posting_time=nowdate(),nowtime()
                doc.apply_putaway_rule=0
                if method=="Material Issue":
                    # This is count-derived source attribution, not a scanner
                    # confirmation. Only exact, one-direction shortages qualify.
                    pick=frappe.new_doc("Pick List")
                    pick.company,pick.purpose,pick.parent_warehouse=parent.company,"Material Issue",wh
                    pick.pick_manually=1
                    for row in rows:
                        uom=frappe.db.get_value("Item",row["item_code"],"stock_uom")
                        for loc,delta in sorted(row["location_deltas"].items()):
                            if quantity(delta)<0:
                                q=float(-quantity(delta))
                                pick.append("locations",{"item_code":row["item_code"],"warehouse":wh,"location":loc,
                                    "qty":q,"stock_qty":q,"picked_qty":q,"uom":uom,"stock_uom":uom,"conversion_factor":1})
                    pick.insert();pick.submit()
                    doc.pick_list=pick.name;doc.from_warehouse=wh
                for row in rows:
                    sku=row["item_code"];uom=frappe.db.get_value("Item",sku,"stock_uom")
                    r={"item_code":sku,"qty":float(abs(quantity(row["warehouse_delta"]))),"uom":uom,"stock_uom":uom,
                        "conversion_factor":1,"expense_account":parent.expense_account,"cost_center":parent.cost_center}
                    r["s_warehouse" if method=="Material Issue" else "t_warehouse"]=wh
                    if method=="Material Receipt":
                        r.update(basic_rate=float(quantity(row["fifo_contract"]["receipt_rate"])),set_basic_rate_manually=1)
                    doc.append("items",r)
                doc.insert();doc.submit()
                if method=="Material Receipt":
                    from qcmc_logic.material_receipt_allocation import linked_allocations
                    if linked_allocations(doc.name):
                        raise ValueError("Count receipt must not leave separate putaway allocations")
                return doc
            def finish(p,docs):
                final_distribution(reconciliation)
                finalize(p,None)
            vouchers=multi.execute(reconciliation,wh,plan,post,finish)
            voucher=None
        else:
            voucher=close.execute(plan,post_native,persist,verify,finalize)
            vouchers={}
        for item,state in fifo_before.items():
            if abs(quantity(state["warehouse_delta"]))<=EPSILON and inspect_fifo(item,wh)!=state["native_queue"]:
                raise ValueError("Zero-net FIFO redistribution changed native cost layers")
        from qcmc_logic.physical_count_published_balance_v2 import enabled,publish
        publications=publish(parent) if enabled() else []
        if persistent and not publications:
            raise ValueError("Persistent close requires published distribution")
        if after_publication is not None:
            if not publications:
                raise ValueError("Publication feature required")
            after_publication(parent,voucher,publications)
        result={"reconciliation":reconciliation,"native_voucher":voucher,"native_vouchers":vouchers,"publications":publications,
            "parent_submitted":parent.docstatus==1,
            "reservation_released":frappe.db.get_value(registry.DOCTYPE,reconciliation,"reservation_state")=="Released",
            "final_distribution":final_distribution(reconciliation),
            "warehouse_balances":{r["item_code"]:str(_warehouse_ledger_balance(r["item_code"],wh).qty_after_transaction) for r in plan["main_items"]},
            "rollback_only":not persistent,"posting_enabled":persistent,"replayed":False}
        if not result["parent_submitted"] or not result["reservation_released"]:
            raise ValueError("Incomplete close rehearsal")
        success=True
        return result
    finally:
        if token is not None:
            _context.reset(token)
        if not persistent or not success:
            frappe.db.rollback(save_point=sp)
