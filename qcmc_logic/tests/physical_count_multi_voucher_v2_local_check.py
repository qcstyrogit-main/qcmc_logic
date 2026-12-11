"""Mixed native voucher atomicity acceptance. ERP-Local, rollback only.

Uses synthetic native stock and an audit-link parent. Does not submit a
Physical Count parent or bypass the operational reservation gate.
"""
from uuid import uuid4
from time import sleep
from unittest.mock import patch
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_multi_voucher_v2 as multi
from qcmc_logic import physical_count_close_v2 as close
from qcmc_logic.physical_count_final_distribution_v2 import final_distribution
from qcmc_logic.physical_count_fifo_v2 import inspect_fifo
from qcmc_logic.physical_count_fifo_adjustment_v2 import adjustment
from qcmc_logic.physical_count_net_posting_v2 import plan_item
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector
from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance
from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE as AUDIT

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local disabled feature only")
    ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    source=frappe.get_doc("Item","EIEHB1BL50")
    wh=ref.set_warehouse
    locs=["B3GFAR2L1C10","B3GFAR2L1C11"]
    suffix=uuid4().hex[:10].upper()
    codes=["PCV2-MULTI-"+suffix+"-"+s for s in ("MA","OUT","IN","ZERO")]
    docs=[];picks=[];parent=None;checks=[]
    count_before=frappe.db.count(multi.DOCTYPE)
    def stock(kind,rows,pick=None):
        d=frappe.new_doc("Stock Entry")
        d.company,d.purpose,d.stock_entry_type=ref.company,kind,kind
        d.posting_date,d.posting_time=nowdate(),nowtime();d.apply_putaway_rule=0
        if d.meta.has_field("custom_storage_allocation_enabled"): d.custom_storage_allocation_enabled=0
        if d.meta.has_field("custom_wh_code"): d.custom_wh_code="PCOUNT"
        if pick:
            d.pick_list=pick.name;d.from_warehouse=wh
        for sku,q,rate in rows:
            r={"item_code":sku,"qty":float(q),"uom":source.stock_uom,"stock_uom":source.stock_uom,
                "conversion_factor":1,"expense_account":ref.expense_account,"cost_center":ref.cost_center}
            r["t_warehouse" if kind=="Material Receipt" else "s_warehouse"]=wh
            if rate is not None:r.update(basic_rate=float(rate),set_basic_rate_manually=1)
            d.append("items",r)
        d.insert(ignore_permissions=True);docs.append((d.doctype,d.name));d.submit()
        return d
    try:
        for sku,method in zip(codes,("Moving Average","FIFO","FIFO","FIFO")):
            frappe.get_doc({"doctype":"Item","item_code":sku,"item_name":sku,"item_group":source.item_group,
                "stock_uom":source.stock_uom,"custom_inventory_group":source.custom_inventory_group,
                "is_stock_item":1,"valuation_method":method}).insert(ignore_permissions=True)
        stock("Material Receipt",[(sku,5,10) for sku in codes])
        sleep(1.1)
        stock("Material Receipt",[(sku,5,10 if sku==codes[0] else 20) for sku in codes])
        sleep(1.1)
        scope=CountScope(wh,Mode.PARTIAL,tuple(Selector(item=i) for i in codes))
        rows=[]
        for sku,counts,method in zip(codes,({locs[0]:4,locs[1]:5},{locs[0]:0,locs[1]:4},
                {locs[0]:8,locs[1]:5},{locs[0]:4,locs[1]:6}),
                ("Stock Reconciliation","Material Issue","Material Receipt",None)):
            old={"warehouse_qty":10,"locations":{locs[0]:5,locs[1]:5},"valuation_rate":10 if sku==codes[0] else 15}
            row=plan_item(scope,sku,old,old,counts)
            row["native_method"]=method
            if method in ("Material Issue","Material Receipt"):
                contract=adjustment(inspect_fifo(sku,wh),row["warehouse_delta"],
                    **({"receipt_rate":30,"reason":"Synthetic reviewed rate"} if method=="Material Receipt" else {}))
                row["fifo_contract"]=contract;row["estimated_value_delta"]=contract["value_delta"]
            rows.append(row)
        plan={"main_items":rows,"native_voucher_mode":"multi"}
        def native_reco(rows,submit=True):
            d=frappe.new_doc("Stock Reconciliation")
            d.company,d.purpose=ref.company,"Stock Reconciliation"
            d.custom_physical_count=0;d.set_warehouse=wh
            d.posting_date,d.posting_time=nowdate(),nowtime()
            d.expense_account,d.cost_center=ref.expense_account,ref.cost_center
            for r in rows:
                d.append("items",{"item_code":r["item_code"],"warehouse":wh,"qty":float(r["target_qty"]),
                    "valuation_rate":float(r["valuation_rate"]),"stock_uom":source.stock_uom})
            d.insert(ignore_permissions=True);docs.append((d.doctype,d.name))
            if submit:d.submit()
            return d
        parent=native_reco([rows[0]],False).name
        def post(method,rows):
            if method=="Stock Reconciliation":return native_reco(rows)
            if method=="Material Issue":
                pick=frappe.new_doc("Pick List")
                pick.company,pick.purpose,pick.parent_warehouse=ref.company,"Material Issue",wh
                pick.pick_manually=1
                for row in rows:
                    for loc,delta in row["location_deltas"].items():
                        if delta<0:
                            pick.append("locations",{"item_code":row["item_code"],"warehouse":wh,"location":loc,
                                "qty":float(-delta),"stock_qty":float(-delta),"picked_qty":float(-delta),
                                "uom":source.stock_uom,"stock_uom":source.stock_uom,"conversion_factor":1})
                pick.insert(ignore_permissions=True);picks.append(pick.name);pick.submit()
                return stock(method,[(r["item_code"],-r["warehouse_delta"],None) for r in rows],pick)
            return stock(method,[(r["item_code"],r["warehouse_delta"],r["fifo_contract"]["receipt_rate"]) for r in rows])
        def balances():
            return [float(_warehouse_ledger_balance(sku,wh).qty_after_transaction) for sku in codes]
        def check_rollback(start):
            assert balances()==[10,10,10,10],balances()
            assert not frappe.db.exists(AUDIT,parent)
            assert not frappe.db.exists(multi.DOCTYPE,{"reconciliation":parent})
            assert all(not frappe.db.exists(t,n) for t,n in docs[start:])
        start=len(docs)
        def fail_last(method,rows):
            if method=="Material Receipt": raise RuntimeError("Injected last voucher failure")
            return post(method,rows)
        try:multi.execute(parent,wh,plan,fail_last,lambda p,d:None)
        except RuntimeError as exc:assert "last voucher" in str(exc)
        else:raise AssertionError("Expected injected failure")
        check_rollback(start)
        checks.append("later_voucher_failure_rolls_back_earlier_native_transactions")
        sleep(1.1)
        start=len(docs)
        def fail_final(p,d):raise RuntimeError("Injected finalization failure")
        try:multi.execute(parent,wh,plan,post,fail_final)
        except RuntimeError as exc:assert "finalization" in str(exc)
        else:raise AssertionError("Expected injected failure")
        check_rollback(start)
        checks.append("finalization_failure_rolls_back_all_vouchers_and_manifest")
        sleep(1.1)
        def final(p,d):
            saved=final_distribution(parent)
            assert len(saved["native_vouchers"])==3 and len(saved["items"])==4
            assert balances()==[9,4,13,10]
        native=multi.execute(parent,wh,plan,post,final)
        assert set(native)=={"Stock Reconciliation","Material Issue","Material Receipt"}
        audit,payload=close.load_audit(parent)
        refs=close.voucher_references(audit,payload)
        assert len(refs)==3
        checks.append("actual_three_native_vouchers_and_four_final_distributions")
        with patch.object(registry,"_enabled",return_value=True):
            from qcmc_logic.physical_count_cancel_rehearsal_v2 import guard_cancel
            for r in refs:
                try:guard_cancel(frappe.get_doc(r["voucher_type"],r["voucher_name"]))
                except ValueError as exc:assert "controlled cancellation" in str(exc)
                else:raise AssertionError("Direct native cancellation accepted")
        checks.append("all_native_vouchers_protected_by_cancel_guard")
        frappe.db.savepoint("pcv2_multi_tamper")
        key=frappe.db.get_value(multi.DOCTYPE,{"reconciliation":parent},"name")
        frappe.db.set_value(multi.DOCTYPE,key,"payload_json","{}")
        try:close.voucher_references(audit,payload)
        except ValueError as exc:assert "checksum" in str(exc)
        else:raise AssertionError("Manifest tampering accepted")
        frappe.db.rollback(save_point="pcv2_multi_tamper")
        checks.append("corrupt_manifest_rejected")
        sleep(1.1)
        def verify_restored(a,p):
            assert balances()==[10,10,10,10]
            for sku in codes[1:]:
                state=inspect_fifo(sku,wh)
                assert state["layers"]==[(5,10),(5,20)] and state["stock_value"]==150
        def fail_cancel(a,p):raise RuntimeError("Injected reversal failure")
        try:close.cancel_audit(parent,"Synthetic reversal",lambda a,p:([],[]),fail_cancel,verify_restored)
        except RuntimeError as exc:assert "reversal" in str(exc)
        else:raise AssertionError("Expected reversal failure")
        assert balances()==[9,4,13,10]
        assert all(frappe.db.get_value(r["voucher_type"],r["voucher_name"],"docstatus")==1 for r in refs)
        checks.append("multi_voucher_reversal_failure_restores_all_postings")
        close.cancel_audit(parent,"Synthetic reversal",lambda a,p:([],[]),lambda a,p:None,verify_restored)
        assert close.load_audit(parent)[0].close_state=="Cancelled"
        assert all(frappe.db.get_value(r["voucher_type"],r["voucher_name"],"docstatus")==2 for r in refs)
        assert all(frappe.db.get_value("Pick List",r["pick_list"],"docstatus")==2 for r in refs if r["pick_list"])
        checks.append("all_vouchers_cancelled_and_fifo_layers_restored")
    finally:
        frappe.db.rollback()
    assert all(not frappe.db.exists("Item",i) and not frappe.db.exists("Stock Ledger Entry",{"item_code":i}) for i in codes)
    assert all(not frappe.db.exists(t,n) and not frappe.db.exists("GL Entry",{"voucher_type":t,"voucher_no":n}) for t,n in docs)
    assert all(not frappe.db.exists("Pick List",n) for n in picks)
    assert frappe.db.count(multi.DOCTYPE)==count_before
    assert not frappe.db.exists(AUDIT,parent)
    return {"passed":len(checks),"checks":checks,"native_vouchers":3,"items":4,"before":[10,10,10,10],
        "after":[9,4,13,10],"restored":[10,10,10,10],"rollback_verified":True,"operational_close_enabled":False}
