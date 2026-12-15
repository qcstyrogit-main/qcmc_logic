"""Successive internal persistent close and amendment, enclosing rollback."""
from uuid import uuid4
from time import sleep
from unittest.mock import patch
import frappe
from frappe.utils import nowdate,nowtime,now_datetime
from qcmc_logic import physical_count_full_scope_v2 as full
from qcmc_logic import physical_count_lifecycle_v2 as lifecycle
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic.api import physical_count_cost_review_v2 as review

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    source=frappe.get_doc("Item","EIEHB1BL50")
    suffix=uuid4().hex[:10].upper()
    codes=["PCV2-FULL-"+suffix+"-A","PCV2-FULL-"+suffix+"-B"]
    loc="PCV2-FULL-"+suffix+"-L"
    empty_loc=loc+"-EMPTY"
    new_loc=loc+"-NEW"
    from qcmc_logic import physical_count_location_inspection_v2 as inspection
    wh=parent_name=None;receipts=[];allocations=[];checks=[]
    before=tuple(frappe.db.count(d) for d in (registry.DOCTYPE,baseline.DOCTYPE,journal.DOCTYPE,inspection.DOCTYPE))
    try:
        w=frappe.get_doc({"doctype":"Warehouse","warehouse_name":"PCV2-FULL-"+suffix,
            "company":ref.company,"parent_warehouse":frappe.db.get_value("Warehouse",ref.set_warehouse,"parent_warehouse"),
            "is_group":0,"custom_wh_code":frappe.db.get_value("Warehouse",ref.set_warehouse,"custom_wh_code")}).insert(ignore_permissions=True)
        wh=w.name
        def make_location(code):
            return frappe.get_doc({"doctype":"Storage Location","location_code":code,"location_name":code,
                "location_type":"Bin","custom_warehouse":wh,"is_group":0}).insert(ignore_permissions=True)
        make_location(loc)
        for item in codes:
            frappe.get_doc({"doctype":"Item","item_code":item,"item_name":item,"item_group":source.item_group,
                "stock_uom":source.stock_uom,"custom_inventory_group":source.custom_inventory_group,
                "is_stock_item":1,"valuation_method":"Moving Average"}).insert(ignore_permissions=True)
            d=frappe.new_doc("Stock Entry")
            d.company,d.purpose,d.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
            d.posting_date,d.posting_time=nowdate(),nowtime()
            d.apply_putaway_rule=0
            if d.meta.has_field("custom_storage_allocation_enabled"): d.custom_storage_allocation_enabled=0
            if d.meta.has_field("custom_wh_code"): d.custom_wh_code="PCOUNT"
            d.append("items",{"item_code":item,"qty":10,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                "conversion_factor":1,"t_warehouse":wh,"basic_rate":10,"set_basic_rate_manually":1,
                "expense_account":ref.expense_account,"cost_center":ref.cost_center})
            d.insert(ignore_permissions=True);receipts.append(d.name);d.submit()
            a=frappe.new_doc("Storage Allocation")
            a.company,a.warehouse,a.status=ref.company,wh,"Completed"
            a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
            a.append("items",{"item_code":item,"uom":source.stock_uom,"qty":10,"putaway_qty":10,"remaining_qty":0})
            a.append("locations",{"item_code":item,"warehouse":wh,"source_doctype":"Stock Entry","source_document":d.name,
                "source_row":d.items[0].name,"stock_uom":source.stock_uom,"actual_location":loc,"actual_qty":10,
                "original_qty":10,"suggested_qty":10,"suggested_location":loc,"status":"VERIFIED","allocation_id":str(uuid4())})
            a.flags.ignore_permissions=True;a.insert(ignore_permissions=True);allocations.append(a.name);a.submit()
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=ref.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1;doc.workflow_state="Draft";doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=ref.expense_account,ref.cost_center
        doc.append("items",{"item_code":codes[0],"warehouse":wh,"qty":10,"valuation_rate":10,"stock_uom":source.stock_uom})
        doc.insert(ignore_permissions=True);parent_name=doc.name
        sleep(1.2)
        with patch.object(registry,"_enabled",return_value=True):
            from qcmc_logic.api import physical_count_lifecycle_v2 as desk
            assert desk.availability(parent_name)["start"]
            with patch.object(desk,"check_warehouse_access",return_value=False):
                assert not desk.availability(parent_name)["available"]
                try: desk.start_count(parent_name,"Full Warehouse",[])
                except frappe.PermissionError: pass
                else: raise AssertionError("Denied warehouse start accepted")
            with patch.object(frappe,"get_roles",return_value=["Guest"]):
                try: desk.start_count(parent_name,"Full Warehouse",[])
                except frappe.PermissionError: pass
                else: raise AssertionError("Missing Stock User role accepted")
            assert not frappe.db.exists(registry.DOCTYPE,parent_name)
            checks.append("desk_role_and_warehouse_denials_no_writes")
            started=desk.start_count(parent_name,"Full Warehouse","[]")
            assert started["baseline_created"] and desk.availability(parent_name)["active"]
            assert not desk.availability(parent_name)["start"]
            checks.append("desk_start_and_availability")
            doc.reload();doc.workflow_state="For Recon";doc.save(ignore_permissions=True)
            from qcmc_logic import physical_count_close_rehearsal_v2 as rehearsal
            from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE as AUDIT
            from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance
            from qcmc_logic import physical_count_published_balance_v2 as pub
            from qcmc_logic import physical_count_cancel_rehearsal_v2 as cancel
            from qcmc_logic import physical_count_amendment_v2 as amendment
            assert not rehearsal.persistence_enabled()
            try: rehearsal.close_local(parent_name)
            except frappe.PermissionError: pass
            else: raise AssertionError("Disabled persistent close accepted")
            checks.append("persistent_flag_off")
            with patch.object(pub,"enabled",return_value=True),patch.object(rehearsal,"persistence_enabled",return_value=True):
                for sku,q in zip(codes,(8,13)):
                    review.record_correction(parent_name,str(uuid4()),sku,loc,None,str(q),"Synthetic independent count")
                assert desk.availability(parent_name)["close"]
                preview=desk.preview_close(parent_name)
                assert preview["plan_digest"] and not preview["blockers"]
                try: desk.close_count(parent_name,"0"*64)
                except ValueError as exc: assert "preview changed" in str(exc),str(exc)
                else: raise AssertionError("Stale preview accepted")
                assert frappe.db.get_value("Stock Reconciliation",parent_name,"docstatus")==0
                checks.append("desk_stale_close_preview_rejected")
                first=desk.close_count(parent_name,preview["plan_digest"])
                retry=desk.close_count(parent_name,preview["plan_digest"])
                assert retry["replayed"] and retry["native_voucher"]==first["native_voucher"]
                assert retry["publications"]==first["publications"]
                checks.append("first_close_persists_in_outer_transaction_and_retry")
                sleep(1.2)
                assert desk.availability(parent_name)["cancel"]
                restored=desk.cancel_count(parent_name,"Synthetic amendment source")
                assert restored["cancelled"] and all(pub.read(i,wh)["warehouse_qty"]==10 for i in codes)
                assert desk.cancel_count(parent_name,"Synthetic amendment source")["replayed"]
                checks.append("persistent_cancel_and_retry")
                sleep(1.2)
                assert desk.availability(parent_name)["amend"]
                a=desk.amend_count(parent_name)
                child=a["reconciliation"]
                assert not a["replayed"] and desk.amend_count(parent_name)["replayed"]
                assert frappe.db.get_value("Stock Reconciliation",child,"amended_from")==parent_name
                assert frappe.db.get_value("Stock Reconciliation",child,"workflow_state")=="Draft"
                assert not frappe.db.exists(journal.DOCTYPE,{"reconciliation":child})
                assert not frappe.db.exists(review.DOCTYPE,{"reconciliation":child})
                checks.append("fresh_amendment_baseline_and_duplicate_protection")
                amended=frappe.get_doc("Stock Reconciliation",child)
                amended.workflow_state="For Recon";amended.save()
                for sku,q in zip(codes,(9,11)):
                    review.record_correction(child,str(uuid4()),sku,loc,None,str(q),"Fresh synthetic count")
                sleep(1.2)
                next_close=desk.close_count(child,desk.preview_close(child)["plan_digest"])
                assert next_close["native_voucher"]!=first["native_voucher"]
                assert [pub.read(i,wh)["warehouse_qty"] for i in codes]==[9,11]
                assert all(len(pub._rows(wh,i))==2 for i in codes)
                checks.append("second_generation_published")
                try: amendment.create(parent_name)
                except ValueError as exc: assert "Newer reconciliation" in str(exc)
                else: raise AssertionError("Old generation amendment accepted")
                checks.append("older_generation_amendment_blocked")
                sleep(1.2)
                again=cancel.cancel_local(child,"Synthetic second reversal")
                assert all(again[i]["warehouse_qty"]==10 and again[i]["locations"]=={loc:10} for i in codes)
                assert all(len(pub._rows(wh,i))==2 for i in codes)
                assert all(pub.read(i,wh)["publication"] in next_close["publications"] for i in codes)
                checks.append("second_generation_cancel_restores_exact_prior_distribution")
    finally:
        frappe.db.rollback()
    assert wh and not frappe.db.exists("Warehouse",wh)
    assert parent_name and not frappe.db.exists("Stock Reconciliation",parent_name)
    assert all(not frappe.db.exists("Item",i) and not frappe.db.exists("Stock Ledger Entry",{"item_code":i}) for i in codes)
    assert all(not frappe.db.exists("Stock Entry",i) and not frappe.db.exists("GL Entry",{"voucher_no":i,"voucher_type":"Stock Entry"}) for i in receipts)
    assert all(not frappe.db.exists("Storage Allocation",i) for i in allocations)
    assert not frappe.db.exists("Storage Location",loc) and not frappe.db.exists("Storage Location",empty_loc)
    assert tuple(frappe.db.count(d) for d in (registry.DOCTYPE,baseline.DOCTYPE,journal.DOCTYPE,inspection.DOCTYPE))==before
    assert not frappe.db.exists("Storage Location",new_loc)
    return {"passed":len(checks),"checks":checks,"rollback_verified":True,"feature_enabled":False,
            "reviewer_independence_simulated":False,"manager_missed_counts_only":True,"posting_authorized":False}