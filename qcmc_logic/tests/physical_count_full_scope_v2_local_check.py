"""ERP-Local full warehouse lifecycle; all writes rolled back."""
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
        make_location(empty_loc)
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
        assert full.discover(wh)==sorted(codes)
        checks.append("actual_warehouse_discovery_all_items")
        # Read-only check of the real warehouse; never reserve or count it.
        try:
            full.discover(ref.set_warehouse)
        except ValueError as exc:
            assert "pilot limit" in str(exc)
            checks.append("real_large_warehouse_rejected_without_truncation")
        else:
            # A small warehouse is equally valid; assert no truncation.
            assert len(full.discover(ref.set_warehouse))<=full.MAX_ITEMS
            checks.append("real_warehouse_candidate_limit_checked")
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=ref.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1;doc.workflow_state="Draft";doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=ref.expense_account,ref.cost_center
        doc.append("items",{"item_code":codes[0],"warehouse":wh,"qty":10,"valuation_rate":10,"stock_uom":source.stock_uom})
        doc.insert(ignore_permissions=True);parent_name=doc.name
        sleep(1.2)
        with patch.object(registry,"_enabled",return_value=True):
            started=lifecycle.start(parent_name,wh,"Full Warehouse",[])
            assert started["items"]==2
            retry=lifecycle.start(parent_name,wh,"Full Warehouse",[])
            assert not retry["created"] and not retry["baseline_created"]
            checks.append("full_baseline_capture_and_retry")
            assert registry.movement_conflicts(wh,"UNRELATED-SKU","OTHER-LOCATION")==[parent_name]
            checks.append("full_scope_locks_all_warehouse_movements")
            entry=lambda sku:{"identity":{"item":sku,"warehouse":wh,"location":loc},
                "event":{"event_id":str(uuid4()),"action":"RECOUNT","source":"Manual",
                    "quantity":10,"expected_previous":0,"uom":source.stock_uom,"reason":"Synthetic verification"}}
            journal.record(parent_name,wh,[entry(codes[0])])
            base=frappe.db.get_value(baseline.DOCTYPE,{"reservation":parent_name},
                ["reservation","warehouse","captured_at","snapshot_json","snapshot_sha256"],as_dict=True)
            snapshot=baseline._verify(base)
            assert inspection.inspect(snapshot,{})["missing"]==[empty_loc]
            try:
                inspection.record(parent_name,empty_loc,str(uuid4()),"Counted","Synthetic check")
            except ValueError as exc:
                assert "conflicts" in str(exc)
            else: raise AssertionError("Nonempty claim without counts accepted")
            iid=str(uuid4())
            assert not inspection.record(parent_name,empty_loc,iid,"Empty","Physically checked synthetic empty rack")["replayed"]
            assert inspection.record(parent_name,empty_loc,iid,"Empty","Physically checked synthetic empty rack")["replayed"]
            assert inspection.inspect(snapshot,{})["confirmed"]==[empty_loc]
            assert frappe.session.user in inspection.participants(parent_name)
            checks.append("explicit_empty_location_inspection_and_retry")
            doc.reload();doc.workflow_state="For Recon";doc.save(ignore_permissions=True)
            with patch.object(review,"_participants",return_value={"synthetic-counter"}):
                p=lifecycle.close_preflight(parent_name)
                assert p["full_warehouse_coverage"]["expected_pairs"]==2
                assert p["full_warehouse_coverage"]["counted_pairs"]==1
                assert p["plan"] is None
                checks.append("missing_item_blocks_close")
                review.record_correction(parent_name,str(uuid4()),codes[1],loc,None,"10","Synthetic missed count")
                p=lifecycle.close_preflight(parent_name)
                assert p["full_warehouse_coverage"]["counted_pairs"]==2
                assert len(p["plan"]["main_items"])==2 and not p["plan"]["receipts"] and not p["plan"]["issues"]
                assert not p["posting_authorized"]
                assert p["full_warehouse_coverage"]["location_inspections"]["confirmed"]==[empty_loc]
                checks.append("complete_full_scope_zero_net_candidate")
                from qcmc_logic import physical_count_close_v2 as close
                from qcmc_logic.physical_count_final_distribution_v2 import final_distribution
                from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE as AUDIT
                frappe.db.savepoint("pcv2_zero_final_snapshot")
                def no_native(rows):
                    raise AssertionError("Zero net must not post native stock")
                def persist(plan,voucher):
                    assert voucher is None
                    close.save_audit(parent_name,wh,plan,voucher)
                def verify(plan,voucher):
                    saved=final_distribution(parent_name)
                    assert set(saved["items"])==set(codes)
                    assert all(saved["items"][sku]["locations"]=={loc:10} for sku in codes)
                    assert not saved["global_balance_applied"]
                close.execute(p["plan"],no_native,persist,verify,lambda plan,voucher:None)
                assert frappe.db.exists(AUDIT,parent_name)
                frappe.db.rollback(save_point="pcv2_zero_final_snapshot")
                assert not frappe.db.exists(AUDIT,parent_name)
                checks.append("zero_net_final_distribution_audit_no_stock_posting")
                frappe.db.savepoint("pcv2_stale_inspection")
                review.record_correction(parent_name,str(uuid4()),codes[0],empty_loc,None,"1","Synthetic changed count")
                stale=lifecycle.close_preflight(parent_name)
                assert stale["plan"] is None
                assert any(b["code"]=="FULL_WAREHOUSE_LOCATION_INSPECTION_STALE" for b in stale["blockers"])
                frappe.db.rollback(save_point="pcv2_stale_inspection")
                checks.append("changed_count_invalidates_empty_inspection")
                make_location(new_loc)
                p=lifecycle.close_preflight(parent_name)
                assert p["plan"] is None
                assert any(b["code"]=="FULL_WAREHOUSE_LOCATION_UNIVERSE_CHANGED" for b in p["blockers"])
                checks.append("new_location_invalidates_manifest")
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
            "reviewer_independence_simulated":True,"posting_authorized":False}
