"""Real integrated close rehearsal, synthetic warehouse, all writes rolled back."""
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
            lifecycle.start(parent_name,wh,"Full Warehouse",[])
            doc.reload();doc.workflow_state="For Recon";doc.save(ignore_permissions=True)
            from qcmc_logic import physical_count_close_rehearsal_v2 as rehearsal
            from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE as AUDIT
            from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance
            # Manager records missed counts; no original counting participant
            # in this fixture. Actual permission and workflow checks retained.
            for sku in codes:
                review.record_correction(parent_name,str(uuid4()),sku,loc,None,"10","Synthetic independent count")
            def verify_rollback():
                assert frappe.db.get_value("Stock Reconciliation",parent_name,"docstatus")==0
                assert frappe.db.get_value("Stock Reconciliation",parent_name,"workflow_state")=="For Recon"
                assert frappe.db.get_value(registry.DOCTYPE,parent_name,"reservation_state")=="Active"
                assert not frappe.db.exists(AUDIT,parent_name)
                assert all(_warehouse_ledger_balance(sku,wh).qty_after_transaction==10 for sku in codes)
            direct=frappe.get_doc("Stock Reconciliation",parent_name)
            direct.workflow_state="Close Inventory"
            try: direct.submit()
            except (ValueError,frappe.ValidationError) as exc:
                assert "posting integration is not enabled" in str(exc),str(exc)
            else: raise AssertionError("Direct closing bypass")
            verify_rollback()
            checks.append("direct_submit_remains_blocked")
            zero=rehearsal.rehearse(parent_name)
            assert zero["parent_submitted"] and zero["reservation_released"] and zero["native_voucher"] is None
            verify_rollback()
            checks.append("actual_zero_net_parent_submit_release_rollback")
            review.record_correction(parent_name,str(uuid4()),codes[0],loc,"10","8","Synthetic shortage")
            review.record_correction(parent_name,str(uuid4()),codes[1],loc,"10","13","Synthetic excess")
            sleep(1.2)
            net=rehearsal.rehearse(parent_name)
            assert net["parent_submitted"] and net["reservation_released"] and net["native_voucher"]
            assert float(net["warehouse_balances"][codes[0]])==8
            assert float(net["warehouse_balances"][codes[1]])==13
            assert not frappe.db.exists("Stock Reconciliation",net["native_voucher"])
            assert not frappe.db.exists("GL Entry",{"voucher_no":net["native_voucher"],"voucher_type":"Stock Reconciliation"})
            verify_rollback()
            checks.append("actual_mixed_net_native_post_parent_submit_release_rollback")
            from qcmc_logic import physical_count_published_balance_v2 as published
            from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity,_get_physical_location_balances
            from qcmc_logic.warehouse_capacity import get_physical_quantities
            from qcmc_logic.inventory_balance_v2 import inspect_item
            assert not published.enabled()
            transfer_ids=[]
            def verify_publication(parent,voucher,ids):
                assert len(ids)==2
                def verify_readers(a,b):
                    assert _current_inventory_quantity(codes[0],wh,loc)==a
                    assert _current_inventory_quantity(codes[1],wh,loc)==13
                    assert _current_inventory_quantity(codes[0],wh,new_loc)==b
                    report={(r.item_code,r.location):r.quantity for r in _get_physical_location_balances(wh)}
                    capacity={(i,l):q for (i,l,u),q in get_physical_quantities(wh).items()}
                    expected={(codes[0],loc):a,(codes[1],loc):13}
                    if b: expected[(codes[0],new_loc)]=b
                    assert report==capacity==expected,(report,capacity,expected)
                    assert inspect_item(codes[0],wh)["warehouse_qty"]==8
                verify_readers(8,0)
                checks.append("published_single_bulk_capacity_and_v2_readers_agree")
                from qcmc_logic.physical_count_cancel_rehearsal_v2 import rehearse_cancel,DOCTYPE as RESTORE
                for name in (parent.name,voucher):
                    frappe.db.savepoint("pcv2_direct_cancel")
                    try:
                        frappe.get_doc("Stock Reconciliation",name).cancel()
                    except (ValueError,frappe.ValidationError) as exc:
                        assert "controlled cancellation" in str(exc),str(exc)
                    else: raise AssertionError("Direct cancellation accepted")
                    finally: frappe.db.rollback(save_point="pcv2_direct_cancel")
                checks.append("direct_parent_and_native_cancel_blocked")
                restored=rehearse_cancel(parent,"Synthetic reversal verification")
                assert all(restored[i]["warehouse_qty"]==10 and restored[i]["locations"]=={loc:10} for i in codes)
                assert all(not frappe.db.exists(RESTORE,i) for i in ids)
                verify_readers(8,0)
                checks.append("actual_native_and_parent_cancel_restores_distribution")
                try: rehearse_cancel(parent,"Synthetic injected failure",fail_after_restore=True)
                except RuntimeError as exc: assert "Injected cancellation failure" in str(exc)
                else: raise AssertionError("Expected cancellation failure")
                assert all(not frappe.db.exists(RESTORE,i) for i in ids)
                verify_readers(8,0)
                checks.append("cancellation_failure_restores_closed_state")
                frappe.db.savepoint("pcv2_cancel_pick_dependency")
                outstanding=frappe.new_doc("Pick List")
                outstanding.company,outstanding.purpose,outstanding.parent_warehouse=ref.company,"Material Issue",wh
                outstanding.pick_manually=1
                outstanding.append("locations",{"item_code":codes[0],"warehouse":wh,"location":loc,
                    "qty":1,"stock_qty":1,"picked_qty":1,"uom":source.stock_uom,"stock_uom":source.stock_uom,"conversion_factor":1})
                outstanding.insert(ignore_permissions=True);outstanding.submit()
                try: rehearse_cancel(parent,"Must reject outstanding pick")
                except ValueError as exc: assert "Subsequent inventory movements" in str(exc),str(exc)
                else: raise AssertionError("Outstanding pick dependency ignored")
                frappe.db.rollback(save_point="pcv2_cancel_pick_dependency")
                verify_readers(8,0)
                checks.append("actual_outstanding_pick_blocks_cancellation")
                frappe.db.savepoint("pcv2_cancel_reservation_dependency")
                second_count=frappe.new_doc("Stock Reconciliation")
                second_count.company,second_count.set_warehouse,second_count.purpose=ref.company,wh,"Stock Reconciliation"
                second_count.custom_physical_count=1;second_count.workflow_state="Draft"
                second_count.posting_date,second_count.posting_time=nowdate(),nowtime()
                second_count.expense_account,second_count.cost_center=ref.expense_account,ref.cost_center
                second_count.append("items",{"item_code":codes[0],"warehouse":wh,"qty":8,"valuation_rate":10,"stock_uom":source.stock_uom})
                second_count.insert(ignore_permissions=True)
                sleep(1.2)
                lifecycle.start(second_count.name,wh,"Partial Count",[{"item":codes[0]}])
                try: rehearse_cancel(parent,"Must reject overlapping count")
                except ValueError as exc: assert "Active Physical Count" in str(exc),str(exc)
                else: raise AssertionError("Active reservation dependency ignored")
                frappe.db.rollback(save_point="pcv2_cancel_reservation_dependency")
                verify_readers(8,0)
                checks.append("actual_active_reservation_blocks_cancellation")
                make_location(new_loc)
                sleep(1.2)
                transfer=frappe.get_doc({"doctype":"Location Transfer","request_id":str(uuid4()),
                    "company":ref.company,"warehouse":wh,"item_code":codes[0],"quantity":1,
                    "uom":source.stock_uom,"source_location":loc,"target_location":new_loc,
                    "employee":frappe.db.get_value("Employee",{"status":"Active","company":ref.company},"name"),
                    "erpnext_user":frappe.session.user,"device_id":"PCV2-PUBLISHED-TEST","transferred_at":now_datetime()})
                transfer.flags.ignore_permissions=True
                transfer.insert(ignore_permissions=True);transfer_ids.append(transfer.name);transfer.submit()
                verify_readers(7,1)
                checks.append("actual_post_close_transfer_replayed_once")
                try: rehearse_cancel(parent,"Must reject movement dependency")
                except ValueError as exc: assert "Subsequent inventory movements" in str(exc),str(exc)
                else: raise AssertionError("Cancellation accepted despite later transfer")
                verify_readers(7,1)
                checks.append("actual_subsequent_transfer_blocks_cancellation")
                frappe.db.savepoint("pcv2_publication_tamper")
                frappe.db.set_value(published.DOCTYPE,ids[0],"payload_json","{}")
                try: published.read(codes[0],wh)
                except ValueError as exc: assert "checksum" in str(exc)
                else: raise AssertionError("Corrupt publication silently accepted")
                frappe.db.rollback(save_point="pcv2_publication_tamper")
                verify_readers(7,1)
                checks.append("corrupt_publication_fails_closed")
                from qcmc_logic.overrides.pick_list import get_location_balances
                from qcmc_logic.api.stock_reconciliation import _get_unallocated_warehouse_balances
                frappe.db.savepoint("pcv2_receipt_after_publish")
                sleep(1.2)
                receipt=frappe.new_doc("Stock Entry")
                receipt.company,receipt.purpose,receipt.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
                receipt.posting_date,receipt.posting_time=nowdate(),nowtime()
                receipt.apply_putaway_rule=0
                if receipt.meta.has_field("custom_storage_allocation_enabled"): receipt.custom_storage_allocation_enabled=0
                if receipt.meta.has_field("custom_wh_code"): receipt.custom_wh_code="PCOUNT"
                receipt.append("items",{"item_code":codes[0],"qty":4,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                    "conversion_factor":1,"t_warehouse":wh,"basic_rate":10,"set_basic_rate_manually":1,
                    "expense_account":ref.expense_account,"cost_center":ref.cost_center})
                receipt.insert(ignore_permissions=True);receipt.submit()
                def verify_receipt(a,b,book,pending):
                    state=published.read(codes[0],wh)
                    assert state["warehouse_qty"]==book and state["pending_receipt_qty"]==pending
                    assert _current_inventory_quantity(codes[0],wh,loc)==a
                    assert _current_inventory_quantity(codes[0],wh,new_loc)==b
                    assert {(r.location,r.available_qty) for r in get_location_balances(codes[0],wh)}=={(loc,a),(new_loc,b)}
                    assert {(r.location,r.quantity) for r in _get_physical_location_balances(wh) if r.item_code==codes[0]}=={(loc,a),(new_loc,b)}
                    assert {(l,q) for (i,l,u),q in get_physical_quantities(wh).items() if i==codes[0]}=={(loc,a),(new_loc,b)}
                    unallocated={r.item_code:r.quantity for r in _get_unallocated_warehouse_balances(wh)}
                    assert unallocated.get(codes[0],0)==pending
                    assert state["balanced"]==(pending==0)
                verify_receipt(7,1,12,4)
                checks.append("actual_pending_receipt_keeps_pick_and_capacity_readers_available")
                # A new count must not lock the warehouse before the pending
                # putaway can complete. Actual atomic start must roll back.
                second=frappe.new_doc("Stock Reconciliation")
                second.company,second.set_warehouse,second.purpose=ref.company,wh,"Stock Reconciliation"
                second.custom_physical_count=1;second.workflow_state="Draft"
                second.posting_date,second.posting_time=nowdate(),nowtime()
                second.expense_account,second.cost_center=ref.expense_account,ref.cost_center
                second.append("items",{"item_code":codes[0],"warehouse":wh,"qty":12,"valuation_rate":10,"stock_uom":source.stock_uom})
                second.insert(ignore_permissions=True)
                try:
                    lifecycle.start(second.name,wh,"Full Warehouse",[])
                except ValueError as exc:
                    assert "pending receipt allocation" in str(exc),str(exc)
                else: raise AssertionError("New count reserved stock awaiting allocation")
                assert not frappe.db.exists(registry.DOCTYPE,{"reconciliation":second.name})
                assert not frappe.db.exists(baseline.DOCTYPE,{"reservation":second.name})
                checks.append("new_count_pending_receipt_rejected_without_reservation")
                allocation=frappe.new_doc("Storage Allocation")
                allocation.company,allocation.warehouse,allocation.status=ref.company,wh,"Completed"
                allocation.transaction_type="Stock Entry"
                allocation.posting_date,allocation.posting_time=nowdate(),nowtime();allocation.completed_at=now_datetime()
                allocation.append("items",{"item_code":codes[0],"uom":source.stock_uom,"qty":4,"putaway_qty":4,"remaining_qty":0})
                allocation.append("locations",{"item_code":codes[0],"warehouse":wh,"source_doctype":"Stock Entry",
                    "source_document":receipt.name,"source_row":receipt.items[0].name,"stock_uom":source.stock_uom,
                    "actual_location":new_loc,"actual_qty":4,"original_qty":4,"suggested_qty":4,
                    "suggested_location":new_loc,"status":"VERIFIED","allocation_id":str(uuid4())})
                allocation.flags.ignore_permissions=True;allocation.insert(ignore_permissions=True);allocation.submit()
                verify_receipt(7,5,12,0)
                checks.append("actual_post_close_receipt_allocation_replayed_once")
                sleep(1.2)
                pick=frappe.new_doc("Pick List")
                pick.company,pick.purpose,pick.parent_warehouse=ref.company,"Material Issue",wh
                pick.pick_manually=1
                pick.append("locations",{"item_code":codes[0],"warehouse":wh,"location":new_loc,
                    "qty":2,"stock_qty":2,"picked_qty":2,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                    "conversion_factor":1})
                pick.insert(ignore_permissions=True);pick.submit()
                issue=frappe.new_doc("Stock Entry")
                issue.company,issue.purpose,issue.stock_entry_type=ref.company,"Material Issue","Material Issue"
                issue.posting_date,issue.posting_time=nowdate(),nowtime()
                issue.pick_list=pick.name
                issue.from_warehouse=wh
                if issue.meta.has_field("custom_wh_code"): issue.custom_wh_code="PCOUNT"
                issue.append("items",{"item_code":codes[0],"qty":2,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                    "conversion_factor":1,"s_warehouse":wh,"custom_actual_storage_location":new_loc,
                    "expense_account":ref.expense_account,"cost_center":ref.cost_center})
                issue.insert(ignore_permissions=True);issue.submit()
                verify_receipt(7,3,10,0)
                checks.append("actual_post_close_material_issue_replayed_once")
                sleep(1.2)
                target=frappe.get_doc({"doctype":"Warehouse","warehouse_name":"PCV2-TARGET-"+suffix,
                    "company":ref.company,"parent_warehouse":w.parent_warehouse,"is_group":0,
                    "warehouse_type":w.warehouse_type,"custom_wh_code":w.custom_wh_code}).insert(ignore_permissions=True)
                wp=frappe.new_doc("Pick List")
                wp.company,wp.purpose,wp.parent_warehouse=ref.company,"Warehouse Transfer",wh
                wp.pick_manually=1
                wp.append("locations",{"item_code":codes[0],"warehouse":wh,"location":new_loc,
                    "qty":1,"stock_qty":1,"picked_qty":1,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                    "conversion_factor":1})
                wp.insert(ignore_permissions=True);wp.submit()
                wt=frappe.new_doc("Warehouse Transfer")
                wt.transfer_type,wt.transfer_status="Warehouse Transfer","Draft"
                wt.source_warehouse,wt.target_warehouse=wh,target.name
                wt.source_company,wt.target_company=ref.company,ref.company
                wt.date_transferred=nowdate()
                wt.append("transfer_items",{"item_code":codes[0],"uom":source.stock_uom,"issued_qty":1,
                    "received_qty":0,"against_pick_list":wp.name,"pick_list_item":wp.locations[0].name})
                wt.insert(ignore_permissions=True)
                wt.transfer_status="Transferred"
                wt.submit()
                verify_receipt(7,2,9,0)
                checks.append("actual_post_close_warehouse_transfer_out_replayed_once")
                sleep(1.2)
                customer=frappe.db.get_value("Delivery Note",{"company":ref.company,"docstatus":1},"customer")
                assert customer,"No existing customer fixture available"
                dp=frappe.new_doc("Pick List")
                dp.company,dp.purpose,dp.parent_warehouse=ref.company,"Delivery",wh
                dp.customer=customer;dp.pick_manually=1
                dp.append("locations",{"item_code":codes[0],"warehouse":wh,"location":new_loc,
                    "qty":1,"stock_qty":1,"picked_qty":1,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                    "conversion_factor":1})
                dp.insert(ignore_permissions=True);dp.submit()
                dn=frappe.new_doc("Delivery Note")
                dn.company,dn.customer=ref.company,customer
                dn.posting_date,dn.posting_time=nowdate(),nowtime()
                dn.set_warehouse=wh
                dn.append("items",{"item_code":codes[0],"qty":1,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                    "conversion_factor":1,"warehouse":wh,"rate":10,"against_pick_list":dp.name,
                    "pick_list_item":dp.locations[0].name,
                    "expense_account":frappe.db.get_value("Company",ref.company,"default_expense_account"),
                    "cost_center":ref.cost_center})
                dn.set_missing_values()
                dn.insert(ignore_permissions=True);dn.submit()
                verify_receipt(7,1,8,0)
                checks.append("actual_post_close_delivery_note_replayed_once")
                frappe.db.rollback(save_point="pcv2_receipt_after_publish")
                assert not frappe.db.exists("Delivery Note",dn.name)
                assert not frappe.db.exists("Pick List",dp.name)
                assert not frappe.db.exists("Warehouse Transfer",wt.name)
                assert not frappe.db.exists("Warehouse",target.name)
                assert not frappe.db.exists("Pick List",wp.name)
                assert not frappe.db.exists("Pick List",pick.name)
                assert not frappe.db.exists("Stock Entry",issue.name)
                assert not frappe.db.exists("Stock Entry",receipt.name)
                assert not frappe.db.exists("Storage Allocation",allocation.name)
                verify_readers(7,1)
            with patch.object(published,"enabled",return_value=True):
                pub=rehearsal.rehearse(parent_name,after_publication=verify_publication)
                assert len(pub["publications"])==2
                assert not any(frappe.db.exists(published.DOCTYPE,i) for i in pub["publications"])
                assert not any(frappe.db.exists("Location Transfer",i) for i in transfer_ids)
                verify_rollback()
                checks.append("publication_and_later_movements_rolled_back")
            try: rehearsal.rehearse(parent_name,fail_after_release=True)
            except RuntimeError as exc:
                assert "Injected failure" in str(exc)
            else: raise AssertionError("Expected failure")
            verify_rollback()
            checks.append("failure_after_release_restores_everything")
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