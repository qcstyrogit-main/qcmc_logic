"""ERP-Local checkpoint replay test with an actual submitted transfer."""
from uuid import uuid4
from unittest.mock import patch
from time import sleep
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic import physical_count_checkpoint_v2 as checkpoint
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector
from qcmc_logic.inventory_balance_v2 import quantity

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    reco,wh,item="MAT-RECO-2026-00044","FG - Sta Clara","EIEHB1BL50"
    source,target="B3GFAR2L1C10","B3GFAR2L1C11"
    assert not frappe.db.exists(registry.DOCTYPE,{"reconciliation":reco})
    before=tuple(frappe.db.count(d) for d in (registry.DOCTYPE,baseline.DOCTYPE,"Location Transfer"))
    company=frappe.db.get_value("Warehouse",wh,"company")
    employee=frappe.db.get_value("Employee",{"status":"Active","company":company},"name")
    transfer_name=None
    checks=[]
    frappe.db.rollback()
    try:
        with patch.object(registry,"_enabled",return_value=True):
            r=registry.reserve_scope(reco,CountScope(wh,Mode.PARTIAL,(Selector(item,"B3GFAR2L1C1"),)))
            snapshot=baseline.capture(r["reservation"],wh)["snapshot"]
            first=checkpoint.inspect_checkpoint(snapshot,item)
            assert first["replayed_transfers"]==[]
            assert first["integrity"]["overallocated_qty"]==234000
            checks.append("initial_checkpoint_matches_signed_projection")
            assert first["locations"][source]>=1
            # A transfer on the same stored second is intentionally ambiguous.
            sleep(1.1)
            transfer=frappe.get_doc({"doctype":"Location Transfer","request_id":str(uuid4()),
                "company":company,"warehouse":wh,"item_code":item,"quantity":1,
                "uom":frappe.db.get_value("Item",item,"stock_uom"),"source_location":source,
                "target_location":target,"employee":employee,"erpnext_user":frappe.session.user,
                "device_id":"PCV2-CHECKPOINT-TEST","transferred_at":now_datetime()})
            transfer.flags.ignore_permissions=True
            transfer.insert(ignore_permissions=True)
            transfer_name=transfer.name
            transfer.submit()
            after=checkpoint.inspect_checkpoint(snapshot,item)
            assert after["replayed_transfers"]==[transfer.name]
            assert after["locations"][source]==first["locations"][source]-1
            assert after["locations"][target]==first["locations"][target]+1
            assert after["integrity"]["warehouse_qty"]==first["integrity"]["warehouse_qty"]
            assert after["integrity"]["overallocated_qty"]==234000
            checks.append("actual_transfer_replayed_without_ledger_change")
            transfer.cancel()
            try:
                checkpoint.inspect_checkpoint(snapshot,item)
            except ValueError as exc:
                assert "Unsupported" in str(exc)
            else:
                raise AssertionError("Cancelled new transfer was silently accepted")
            checks.append("actual_cancelled_transfer_requires_review")
    finally:
        frappe.db.rollback()
    assert tuple(frappe.db.count(d) for d in (registry.DOCTYPE,baseline.DOCTYPE,"Location Transfer"))==before
    assert transfer_name and not frappe.db.exists("Location Transfer",transfer_name)
    assert frappe.db.get_value("Stock Reconciliation",reco,"docstatus")==0
    return {"passed":len(checks),"checks":checks,"rollback_verified":True,
            "source":source,"target":target,"quantity":1,"warehouse_qty":str(after["integrity"]["warehouse_qty"]),
            "remaining_overallocated":str(after["integrity"]["overallocated_qty"]),"feature_enabled":False}
