"""Actual ERP-Local baseline persistence and historical SLE probe; rollback."""
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import get_datetime, now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector


def run():
    if frappe.local.site != "erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    reco, wh, item = "MAT-RECO-2026-00044", "FG - Sta Clara", "EIEHB1BL50"
    assert not frappe.db.exists(registry.DOCTYPE, {"reconciliation":reco})
    assert not frappe.db.exists(baseline.DOCTYPE, {"reservation":reco})
    counts_before = (frappe.db.count(registry.DOCTYPE), frappe.db.count(baseline.DOCTYPE))
    # Ensure the first consistent read in the capture transaction occurs after
    # acquiring the warehouse mutex; do not carry an earlier read snapshot.
    frappe.db.rollback()
    try:
        with patch.object(registry, "_enabled", return_value=True):
            reservation = registry.reserve_scope(reco, CountScope(wh, Mode.PARTIAL,(Selector(item=item),)))
            first = baseline.capture(reservation["reservation"],wh)
            assert first["created"]
            snapshot = first["snapshot"]
            second = baseline.capture(reservation["reservation"],wh)
            assert not second["created"] and second["snapshot"] == snapshot
            data = snapshot["items"][item]
            assert data["ledger"]["quantity"] == "7549860.0"
            assert len(data["locations"]) == 120
            assert not data["integrity"]["balanced"]
            prior = baseline.warehouse_at(item,wh,get_datetime(data["ledger"]["posting_datetime"])-timedelta(seconds=1))
            assert prior["ledger_entry"] != data["ledger"]["ledger_entry"]
            report = baseline.review_snapshot(snapshot,item,{"B3GFAR2L1C1":10000})
            assert "EXISTING_INVENTORY_DISCREPANCY" in report["blockers"]
            assert not report["posting_authorized"]
            saved = frappe.get_doc(baseline.DOCTYPE,reservation["reservation"])
            frappe.db.set_value(baseline.DOCTYPE,saved.name,"snapshot_json",saved.snapshot_json+" ")
            try:
                baseline.capture(reservation["reservation"],wh)
            except ValueError as exc:
                assert "checksum" in str(exc)
            else:
                raise AssertionError("Tampered snapshot accepted")
    finally:
        frappe.db.rollback()
    assert (frappe.db.count(registry.DOCTYPE),frappe.db.count(baseline.DOCTYPE)) == counts_before
    assert frappe.db.get_value("Stock Reconciliation",reco,"docstatus") == 0
    return {"snapshot_created":True,"retry_preserved_snapshot":True,"checksum_verified":True,
            "current_ledger":data["ledger"],"prior_ledger":prior,"location_count":len(data["locations"]),
            "snapshot_review_blockers":report["blockers"],"rows_rolled_back":True,
            "feature_enabled":registry._enabled(),"posting_authorized":False}
