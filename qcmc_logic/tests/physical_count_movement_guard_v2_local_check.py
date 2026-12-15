"""Local real document-hook test with temporary reservation and rollbacks."""
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_movement_guard_v2 as guard
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector


def run():
    if frappe.local.site != "erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    wh, item = "FG - Sta Clara", "EIEHB1BL50"
    reco = "MAT-RECO-2026-00044"
    assert not frappe.db.exists(registry.DOCTYPE, {"reconciliation": reco})
    hooks = frappe.get_hooks("doc_events")
    for kind, events in guard.EVENTS.items():
        for event in events:
            assert guard.HOOK in hooks.get(kind, {}).get(event, []), (kind, event)
    before = frappe.db.count("Location Transfer")
    reservation_count = frappe.db.count(registry.DOCTYPE)
    company = frappe.db.get_value("Warehouse", wh, "company")
    employee = frappe.db.get_value("Employee", {"status":"Active", "company":company}, "name")
    assert employee, "No active employee fixture"
    created = []
    def make(source, target):
        doc = frappe.get_doc({
            "doctype":"Location Transfer", "request_id":str(uuid4()),
            "company":company,"warehouse":wh,"item_code":item,"quantity":1,
            "uom":frappe.db.get_value("Item",item,"stock_uom"),"source_location":source,
            "target_location":target,"employee":employee,"erpnext_user":frappe.session.user,
            "device_id":"V2-ROLLBACK-TEST","transferred_at":now_datetime(),
        })
        doc.flags.ignore_permissions = True
        doc.insert(ignore_permissions=True)
        created.append(doc.name)
        return doc
    try:
        with patch.object(registry, "_enabled", return_value=True):
            registry.reserve_scope(reco, CountScope(wh, Mode.PARTIAL,
                                                   (Selector(item,"B3GFAR2L1C1"),)))
            blocked = make("B3GFAR2L1C1", "B3GFAR2L1C10")
            frappe.db.savepoint("blocked_v2_movement")
            try:
                blocked.submit()
            except frappe.ValidationError as exc:
                assert "Inventory is reserved by Physical Count" in str(exc), str(exc)
                frappe.db.rollback(save_point="blocked_v2_movement")
            else:
                raise AssertionError("Reserved location movement submitted")
            assert frappe.db.get_value("Location Transfer", blocked.name, "docstatus") == 0
            allowed = make("B3GFAR2L1C10", "B3GFAR2L1C11")
            allowed.submit()
            assert frappe.db.get_value("Location Transfer", allowed.name, "docstatus") == 1
            allowed.cancel()
            assert frappe.db.get_value("Location Transfer", allowed.name, "docstatus") == 2
            assert reco in registry.movement_conflicts(wh,item,None)
    finally:
        frappe.db.rollback()
    assert frappe.db.count("Location Transfer") == before
    assert frappe.db.count(registry.DOCTYPE) == reservation_count
    assert all(not frappe.db.exists("Location Transfer",name) for name in created)
    assert frappe.db.get_value("Stock Reconciliation",reco,"docstatus") == 0
    return {"registered_document_types":len(guard.EVENTS),
            "actual_blocked_submit":True,"actual_unrelated_submit":True,
            "actual_unrelated_cancel":True,"unknown_location_blocked":True,
            "all_test_rows_rolled_back":True,"feature_enabled":registry._enabled()}
