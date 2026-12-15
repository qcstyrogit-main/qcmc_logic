"""ERP-Local reservation round-trip. All inserted rows are rolled back."""
from unittest.mock import patch

import frappe
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector
from qcmc_logic import physical_count_reservation_v2 as registry


def run():
    if frappe.local.site != "erp.qcstyro.local":
        raise RuntimeError("ERP-Local only")
    name = "MAT-RECO-2026-00044"
    wh = "FG - Sta Clara"
    item = "EIEHB1BL50"
    location = "B3GFAR2L1C1"
    scope = CountScope(wh, Mode.PARTIAL, (Selector(item, location),))
    if frappe.db.exists(registry.DOCTYPE, {"reconciliation": name}):
        raise RuntimeError("Existing reservation must not be modified by test")
    if registry._enabled():
        raise RuntimeError("Test expects persisted feature flag disabled")
    before = frappe.db.count(registry.DOCTYPE)
    checks = []
    try:
        try:
            registry.reserve_scope(name, scope)
        except ValueError as exc:
            assert "disabled" in str(exc)
            checks.append("disabled_by_default")
        else:
            raise AssertionError("Feature flag bypass")
        with patch.object(registry, "_enabled", return_value=True):
            first = registry.reserve_scope(name, scope)
            assert first["created"]
            checks.append("saved_reservation")
            second = registry.reserve_scope(name, scope)
            assert not second["created"] and first["reservation"] == second["reservation"]
            checks.append("idempotent_retry")
            assert name in registry._conflicts_locked(CountScope(wh, Mode.FULL))
            checks.append("full_scope_conflict")
            assert name in registry.movement_conflicts(wh, item, location)
            assert name in registry.movement_conflicts(wh, item, None)
            checks.append("movement_intersection_and_unknown_location")
            assert name not in registry.movement_conflicts(wh, item, "B3GFAR2L1C10")
            checks.append("unaffected_location")
            try:
                registry.reserve_scope(name, CountScope(wh, Mode.FULL))
            except ValueError as exc:
                assert "cannot be replaced" in str(exc)
                checks.append("scope_change_rejected")
            else:
                raise AssertionError("Scope changed")
            try:
                registry.release_closed(name, wh, "Test")
            except ValueError as exc:
                assert "submitted or cancelled" in str(exc)
                checks.append("early_release_rejected")
            else:
                raise AssertionError("Draft reservation released")
    finally:
        frappe.db.rollback()
    assert frappe.db.count(registry.DOCTYPE) == before
    assert not frappe.db.exists(registry.DOCTYPE, {"reconciliation": name})
    checks.append("rollback_no_reservation_retained")
    assert frappe.db.get_value("Stock Reconciliation", name, "docstatus") == 0
    checks.append("draft_preserved")
    return {"checks": checks, "passed": len(checks), "feature_enabled": registry._enabled(),
            "persisted_reservations": before, "stock_posted": False}
