"""Independent native tracked valuation rehearsal; all transactions rolled back."""
from uuid import uuid4
from time import sleep
from decimal import Decimal
from collections import defaultdict
import frappe
from frappe.utils import nowdate,nowtime,now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect,shortage_contract,verify_issue
from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
from qcmc_logic.inventory_balance_v2 import quantity

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local disabled feature only")
    ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    source=frappe.get_doc("Item","EIEHB1BL50")
    wh=ref.set_warehouse
    loc="B3GFAR2L1C10"
    suffix=uuid4().hex[:10].upper()
    items=["PCV2-VALUE-B-"+suffix,"PCV2-VALUE-S-"+suffix]
    batches=[items[0]+"-1",items[0]+"-2"]
    serials=[items[1]+"-1",items[1]+"-2"]
    receipts=[];allocs=[];picks=[];checks=[];results=[]
    def native(kind,sku,q,b,s,rate=None,pick=None):
        d=frappe.new_doc("Stock Entry")
        d.company,d.purpose,d.stock_entry_type=ref.company,kind,kind
        d.posting_date,d.posting_time=nowdate(),nowtime();d.apply_putaway_rule=0
        if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
        if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
        if pick:d.pick_list=pick;d.from_warehouse=wh
        row={"item_code":sku,"qty":q,"uom":source.stock_uom,"stock_uom":source.stock_uom,"conversion_factor":1,
            "expense_account":ref.expense_account,"cost_center":ref.cost_center,"use_serial_batch_fields":1,"batch_no":b,"serial_no":s}
        row["t_warehouse" if kind=="Material Receipt" else "s_warehouse"]=wh
        if rate is not None:row.update(basic_rate=rate,set_basic_rate_manually=1)
        if kind=="Material Issue":row["location"]=loc
        d.append("items",row);d.insert(ignore_permissions=True);receipts.append(d.name);d.submit()
        return d
    def allocate(sku,d,q):
        a=frappe.new_doc("Storage Allocation")
        a.company,a.warehouse,a.status=ref.company,wh,"Completed"
        a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
        a.append("items",{"item_code":sku,"uom":source.stock_uom,"qty":q,"putaway_qty":q,"remaining_qty":0})
        a.append("locations",{"item_code":sku,"warehouse":wh,"source_doctype":"Stock Entry","source_document":d.name,
            "source_row":d.items[0].name,"stock_uom":source.stock_uom,"actual_location":loc,"actual_qty":q,
            "original_qty":q,"suggested_qty":q,"suggested_location":loc,"status":"VERIFIED","allocation_id":str(uuid4())})
        a.insert(ignore_permissions=True);a.submit();allocs.append(a.name)
    def gl_verify(d,delta):
        rows=frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},
            fields=["account","cost_center","debit","credit"])
        assert rows, "Missing GL entries"
        assert abs(sum(quantity(r.debit)-quantity(r.credit) for r in rows))<=Decimal("0.01")
        assert abs(sum(quantity(r.debit) for r in rows)-abs(quantity(delta)))<=Decimal("0.01")
        def totals(entries):
            t=defaultdict(lambda:Decimal(0))
            for r in entries:t[(r.get("account"),r.get("cost_center") or "")]+=quantity(r.get("debit") or 0)-quantity(r.get("credit") or 0)
            return t
        a,b=totals(rows),totals(d.get_gl_entries(d.get_inventory_account_map()))
        assert all(abs(a[k]-b[k])<=Decimal("0.01") for k in set(a)|set(b))
    try:
        for sku,identities,is_serial in ((items[0],batches,False),(items[1],serials,True)):
            frappe.get_doc({"doctype":"Item","item_code":sku,"item_name":sku,"item_group":source.item_group,
                "stock_uom":source.stock_uom,"custom_inventory_group":source.custom_inventory_group,"is_stock_item":1,
                "valuation_method":"FIFO","has_batch_no":int(not is_serial),"has_serial_no":int(is_serial)}).insert(ignore_permissions=True)
            q=1 if is_serial else 3
            for identity,rate in zip(identities,(10,30)):
                if not is_serial:frappe.get_doc({"doctype":"Batch","batch_id":identity,"item":sku}).insert(ignore_permissions=True)
                d=native("Material Receipt",sku,q,"" if is_serial else identity,identity if is_serial else "",rate)
                allocate(sku,d,q)
                sleep(1.1)
            before=inspect(sku,wh)
            assert before["stock_value"]==q*40 and before["quantity"]==q*2,before
            assert sorted(x["rate"] for x in before["identities"])==[10,30],before
            checks.append(("serial" if is_serial else "batch")+"_native_identity_cost_evidence")
            b="" if is_serial else identities[1];s=identities[1] if is_serial else ""
            contract=shortage_contract(before,b,s,1)
            assert contract["value_delta"]==-30,contract
            pick=frappe.new_doc("Pick List")
            pick.company,pick.purpose,pick.parent_warehouse=ref.company,"Material Issue",wh
            pick.pick_manually=1;pick.use_serial_batch_fields=1
            pick.append("locations",{"item_code":sku,"warehouse":wh,"location":loc,"qty":1,"stock_qty":1,"picked_qty":1,
                "uom":source.stock_uom,"stock_uom":source.stock_uom,"conversion_factor":1,"batch_no":b,"serial_no":s,"use_serial_batch_fields":1})
            pick.insert(ignore_permissions=True);pick.submit();picks.append(pick.name)
            sp="pcv2_tracked_issue_"+uuid4().hex
            frappe.db.savepoint(sp)
            issue=native("Material Issue",sku,1,b,s,pick=pick.name)
            after=inspect(sku,wh)
            delta=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":issue.name,"is_cancelled":0},"stock_value_difference")
            verify_issue(before,contract,after,delta)
            assert ownership(sku,wh)["warehouse_qty"]==q*2-1
            gl_verify(issue,delta)
            checks.append(("serial" if is_serial else "batch")+"_native_shortage_and_gl_verified")
            issue.cancel()
            restored=inspect(sku,wh)
            assert restored["identities"]==before["identities"] and restored["stock_value"]==before["stock_value"]
            checks.append(("serial" if is_serial else "batch")+"_native_cancel_restores_identity_values")
            results.append({"type":"serial" if is_serial else "batch","original_value":before["stock_value"],"issue_value":delta,"remaining_value":after["stock_value"],"restored_value":restored["stock_value"]})
            frappe.db.rollback(save_point=sp)
            assert not frappe.db.exists("Stock Entry",issue.name)
            assert inspect(sku,wh)==before
            from qcmc_logic.physical_count_tracked_valuation_v2 import receipt_contract,verify_receipt
            sleep(1.1)
            sp="pcv2_tracked_receipt_"+uuid4().hex
            frappe.db.savepoint(sp)
            new_serial=sku+"-EXCESS" if is_serial else ""
            receipt=receipt_contract(before,b,new_serial,1,30,"Synthetic explicit receipt cost")
            excess=native("Material Receipt",sku,1,b,new_serial,30)
            added=inspect(sku,wh)
            delta=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":excess.name,"is_cancelled":0},"stock_value_difference")
            verify_receipt(before,receipt,added,delta)
            gl_verify(excess,delta)
            checks.append(("serial" if is_serial else "batch")+"_native_excess_and_gl_verified")
            excess.cancel()
            assert inspect(sku,wh)["identities"]==before["identities"] and inspect(sku,wh)["stock_value"]==before["stock_value"]
            checks.append(("serial" if is_serial else "batch")+"_native_excess_cancel_restores_values")
            results[-1]["excess_value"]=delta
            results[-1]["after_excess_value"]=added["stock_value"]
            frappe.db.rollback(save_point=sp)
            assert not frappe.db.exists("Stock Entry",excess.name)
            if is_serial:assert not frappe.db.exists("Serial No",new_serial)
            assert inspect(sku,wh)==before
    finally:frappe.db.rollback()
    assert all(not frappe.db.exists("Item",i) and not frappe.db.exists("Stock Ledger Entry",{"item_code":i}) for i in items)
    assert all(not frappe.db.exists("Stock Entry",d) and not frappe.db.exists("GL Entry",{"voucher_no":d,"voucher_type":"Stock Entry"}) for d in receipts)
    assert all(not frappe.db.exists("Storage Allocation",a) for a in allocs)
    assert all(not frappe.db.exists("Pick List",p) for p in picks)
    return {"passed":len(checks),"checks":checks,"results":results,"rollback_verified":True,"posting_enabled":False}
