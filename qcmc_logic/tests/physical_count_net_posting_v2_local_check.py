"""ERP-Local native Stock Entry proof for V2 net adjustment.

Test-only synthetic item; all writes rolled back. Never invokes legacy
Physical Count posting, and never adjusts any existing SKU.
"""
from uuid import uuid4

import frappe
from frappe.utils import nowdate, nowtime
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_net_posting_v2 import plan_item
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector
from qcmc_logic import physical_count_reservation_v2 as registry


def run():
    if frappe.local.site != "erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with V2 flag disabled only")
    name = "PCV2-TEST-" + uuid4().hex[:12]
    reco = frappe.get_doc("Stock Reconciliation", "MAT-RECO-2026-00044")
    assert reco.docstatus == 0
    wh, company = reco.set_warehouse, reco.company
    source = frappe.get_doc("Item", "EIEHB1BL50")
    expense, cost_center = reco.expense_account, reco.cost_center
    assert expense and cost_center
    assert not frappe.db.exists("Item", name)
    assert frappe.db.get_value("Company",company,"enable_perpetual_inventory"), "Perpetual inventory required"
    ids = []

    def post(action, qty, rate=None):
        doc = frappe.new_doc("Stock Entry")
        doc.company, doc.purpose, doc.stock_entry_type = company, action, action
        doc.posting_date, doc.posting_time = nowdate(), nowtime()
        doc.apply_putaway_rule = 0
        if doc.meta.has_field("custom_storage_allocation_enabled"):
            doc.custom_storage_allocation_enabled = 0
        if doc.meta.has_field("custom_wh_code"):
            doc.custom_wh_code = frappe.db.get_value("Warehouse",wh,"custom_wh_code") or "PCOUNT"
        doc.remarks = "ERP-Local rollback-only Physical Count V2 test " + name
        row = {"item_code":name,"qty":float(qty),"uom":source.stock_uom,
               "stock_uom":source.stock_uom,"conversion_factor":1,
               "expense_account":expense,"cost_center":cost_center}
        row["t_warehouse" if action=="Material Receipt" else "s_warehouse"] = wh
        if rate is not None:
            row.update(basic_rate=float(rate),set_basic_rate_manually=1)
        doc.append("items",row)
        doc.insert(ignore_permissions=True)
        ids.append(doc.name)
        doc.submit()
        sle = frappe.get_all("Stock Ledger Entry",filters={"voucher_no":doc.name,"voucher_type":"Stock Entry","item_code":name,"is_cancelled":0},fields=["actual_qty","qty_after_transaction","stock_value_difference"])
        gl = frappe.get_all("GL Entry",filters={"voucher_no":doc.name,"voucher_type":"Stock Entry","is_cancelled":0},fields=["account","debit","credit"])
        assert len(sle)==1, sle
        assert len(gl)>=2, gl
        assert sum(quantity(r.debit)-quantity(r.credit) for r in gl)==0
        assert sum(quantity(r.debit) for r in gl)>0
        return {"document":doc.name,"delta":str(quantity(sle[0].actual_qty)),
                "balance":str(quantity(sle[0].qty_after_transaction)),
                "stock_value_difference":str(quantity(sle[0].stock_value_difference)),
                "gl_entries":len(gl),"gl_balanced":True}

    def reconcile_target(target, rate):
        doc = frappe.new_doc("Stock Reconciliation")
        doc.company, doc.purpose = company, "Stock Reconciliation"
        doc.custom_physical_count = 0
        doc.set_warehouse = wh
        doc.posting_date, doc.posting_time = nowdate(), nowtime()
        doc.expense_account, doc.cost_center = expense, cost_center
        doc.append("items", {"item_code":name,"warehouse":wh,"qty":float(target),
                             "valuation_rate":float(rate),"stock_uom":source.stock_uom})
        doc.insert(ignore_permissions=True)
        reconciliation_ids.append(doc.name)
        doc.submit()
        sle = frappe.get_all("Stock Ledger Entry",filters={"voucher_no":doc.name,"voucher_type":"Stock Reconciliation","item_code":name,"is_cancelled":0},fields=["actual_qty","qty_after_transaction","stock_value_difference"])
        gl = frappe.get_all("GL Entry",filters={"voucher_no":doc.name,"voucher_type":"Stock Reconciliation","is_cancelled":0},fields=["account","debit","credit"])
        assert len(sle)==1, sle
        assert len(gl)>=2, gl
        assert sum(quantity(r.debit)-quantity(r.credit) for r in gl)==0
        return {"document":doc.name,"delta":str(quantity(sle[0].actual_qty)),
                "balance":str(quantity(sle[0].qty_after_transaction)),
                "stock_value_difference":str(quantity(sle[0].stock_value_difference)),
                "gl_entries":len(gl),"gl_balanced":True}

    reconciliation_ids = []
    try:
        item = frappe.get_doc({"doctype":"Item","item_code":name,"item_name":name,
                              "item_group":source.item_group,"stock_uom":source.stock_uom,
                              "custom_inventory_group":source.custom_inventory_group,
                              "is_stock_item":1,"valuation_method":"Moving Average"})
        item.insert(ignore_permissions=True)
        seed = post("Material Receipt",100,10)
        assert quantity(seed["balance"])==100
        # Logical location distribution is a controlled fixture, not persisted.
        scope = CountScope(wh,Mode.PARTIAL,(Selector(item=name),))
        old={"warehouse_qty":100,"locations":{"A":40,"B":60},"valuation_rate":10}
        zero=plan_item(scope,name,old,old,{"A":20,"B":80})
        assert zero["posting_action"] is None
        p=plan_item(scope,name,old,old,{"A":20,"B":75})
        issue=reconcile_target(p["target_qty"],p["valuation_rate"])
        assert quantity(issue["balance"])-quantity(seed["balance"])==-5, (seed, issue)
        issue["effective_delta"] = str(quantity(issue["balance"])-quantity(seed["balance"]))
        assert quantity(issue["stock_value_difference"])==-50
        old={"warehouse_qty":95,"locations":{"A":20,"B":75},"valuation_rate":10}
        p=plan_item(scope,name,old,old,{"A":30,"B":75})
        receipt=reconcile_target(p["target_qty"],p["valuation_rate"])
        assert quantity(receipt["balance"])-quantity(issue["balance"])==10, (issue, receipt)
        receipt["effective_delta"] = str(quantity(receipt["balance"])-quantity(issue["balance"]))
        assert quantity(receipt["stock_value_difference"])==100

        from qcmc_logic import physical_count_close_v2 as close
        from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE
        from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance

        # Synthetic native draft is an audit link fixture, not a V2 workflow
        # document. No existing reconciliation is touched.
        parent = frappe.new_doc("Stock Reconciliation")
        parent.company, parent.purpose = company, "Stock Reconciliation"
        parent.custom_physical_count = 0
        parent.set_warehouse = wh
        parent.posting_date, parent.posting_time = nowdate(), nowtime()
        parent.expense_account, parent.cost_center = expense, cost_center
        parent.append("items",{"item_code":name,"warehouse":wh,"qty":110,
                               "valuation_rate":10,"stock_uom":source.stock_uom})
        parent.insert(ignore_permissions=True)
        reconciliation_ids.append(parent.name)
        loc_a,loc_b="B3GFAR2L1C10","B3GFAR2L1C11"
        old={"warehouse_qty":105,"locations":{loc_a:30,loc_b:75},"valuation_rate":10}
        proposed={"main_items":[plan_item(scope,name,old,old,{loc_a:25,loc_b:75})]}
        attempt_ids=[]
        def native(rows):
            result=reconcile_target(rows[0]["qty"],rows[0]["valuation_rate"])
            attempt_ids.append(result["document"])
            return result["document"]
        def persist(plan,voucher):
            close.save_audit(parent.name,wh,plan,voucher)
        def verify(plan,voucher):
            assert quantity(_warehouse_ledger_balance(name,wh).qty_after_transaction)==100
            audit,payload=close.load_audit(parent.name)
            assert audit.native_voucher==voucher
            assert quantity(payload["main_items"][0]["location_quantities"][loc_a])==25
            from qcmc_logic.physical_count_final_distribution_v2 import final_distribution
            final=final_distribution(parent.name)
            assert final["items"][name]["locations"]=={loc_a:25,loc_b:75}
            assert not final["global_balance_applied"]
        def fail_after_writes(plan,voucher):
            raise RuntimeError("intentional rollback test")
        try:
            close.execute(proposed,native,persist,verify,fail_after_writes)
        except RuntimeError as exc:
            assert str(exc)=="intentional rollback test"
        else:
            raise AssertionError("Expected failure")
        failed_voucher=attempt_ids[-1]
        assert not frappe.db.exists("Stock Reconciliation",failed_voucher)
        assert not frappe.db.exists(DOCTYPE,parent.name)
        assert quantity(_warehouse_ledger_balance(name,wh).qty_after_transaction)==105
        voucher=close.execute(proposed,native,persist,verify,lambda p,v:None)
        assert voucher and frappe.db.exists(DOCTYPE,parent.name)
        audit_before,payload_before=close.load_audit(parent.name)
        digest=audit_before.plan_sha256
        def verify_cancel(audit,plan):
            assert quantity(_warehouse_ledger_balance(name,wh).qty_after_transaction)==105
        try:
            close.cancel_audit(parent.name,"Test blocked",lambda a,p:(["later movement"],[]),
                               lambda a,p:None,verify_cancel)
        except ValueError as exc:
            assert "Subsequent" in str(exc)
        else:
            raise AssertionError("Cancellation dependency ignored")
        assert frappe.db.get_value("Stock Reconciliation",voucher,"docstatus")==1
        try:
            close.cancel_audit(parent.name,"Test rollback",lambda a,p:([],[]),
                               lambda a,p:None,fail_after_writes)
        except RuntimeError as exc:
            assert str(exc)=="intentional rollback test"
        else:
            raise AssertionError("Expected cancellation failure")
        assert frappe.db.get_value("Stock Reconciliation",voucher,"docstatus")==1
        assert quantity(_warehouse_ledger_balance(name,wh).qty_after_transaction)==100
        close.cancel_audit(parent.name,"Rollback-only acceptance test",lambda a,p:([],[]),
                           lambda a,p:None,verify_cancel)
        assert frappe.db.get_value("Stock Reconciliation",voucher,"docstatus")==2
        audit_after,payload_after=close.load_audit(parent.name)
        assert audit_after.close_state=="Cancelled" and audit_after.plan_sha256==digest
        assert payload_after==payload_before
        active_gl=frappe.get_all("GL Entry",filters={"voucher_type":"Stock Reconciliation","voucher_no":voucher,"is_cancelled":0},fields=["debit","credit"])
        assert sum(quantity(r.debit)-quantity(r.credit) for r in active_gl)==0
        lifecycle={"savepoint_rollback_verified":True,"audit_roundtrip":True,
                   "native_cancel_restored_qty":105,"native_voucher_cancelled":True,
                   "cancellation_dependency_fixture_blocked":True,"cancel_failure_rolled_back":True,
                   "original_plan_preserved":True,"parent_workflow_integrated":False}
    finally:
        frappe.db.rollback()
    assert not frappe.db.exists("Item",name)
    assert not frappe.db.exists("Stock Ledger Entry",{"item_code":name})
    assert all(not frappe.db.exists("Stock Entry",doc) for doc in ids)
    assert all(not frappe.db.exists("GL Entry",{"voucher_no":doc,"voucher_type":"Stock Entry"}) for doc in ids)
    assert all(not frappe.db.exists("Stock Reconciliation",doc) for doc in reconciliation_ids)
    assert all(not frappe.db.exists("GL Entry",{"voucher_no":doc,"voucher_type":"Stock Reconciliation"}) for doc in reconciliation_ids)
    assert not frappe.db.exists(DOCTYPE,parent.name)
    return {"test_item":name,"seed":seed,"zero_net_no_post":True,"net_issue":issue,
            "net_receipt":receipt,"rollback_verified":True,"location_fixture_only":True,
            "close_lifecycle":lifecycle}
