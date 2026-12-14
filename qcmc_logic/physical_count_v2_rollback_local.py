"""Operator-only retirement of the unposted ERPNext Local V2 acceptance test.

Run in maintenance mode with scanners and workers quiesced. Never run on QCMC.
No stock, historical counts, scanner submissions or DocType schema are deleted.
"""
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry

SITE = "erp.qcstyro.local"
DOCUMENT = "MAT-RECO-2026-00045"
WAREHOUSE = "FG - MC2"
MARKER = "LOCAL_V2_ROLLBACK_ARCHIVE:"
FLAGS = (
    "qcmc_physical_count_v2_reservations",
    "qcmc_physical_count_v2_published_balances",
    "qcmc_physical_count_v2_persistent_close",
    "qcmc_physical_count_v2_persistent_multi_close",
    "qcmc_physical_count_v2_unknown_persistent_close",
    "qcmc_physical_count_v2_tracked_reservations",
    "qcmc_physical_count_v2_tracked_capture",
    "qcmc_physical_count_v2_tracked_persistent_close",
    "qcmc_physical_count_v2_tracked_desk",
    "qcmc_physical_count_v2_tracked_desk_posting",
)


def reject_archived(reconciliation):
    if frappe.local.site != SITE or not reconciliation:
        return
    row = frappe.db.get_value(registry.DOCTYPE, {"reconciliation": reconciliation},
                              ["reservation_state", "release_reason"], as_dict=True)
    if row and row.reservation_state == "Released" and (row.release_reason or "").startswith(MARKER):
        frappe.throw("Retired V2 acceptance test. Create a new legacy Physical Count; archived counts cannot be edited or posted.")


def _check():
    if frappe.local.site != SITE:
        raise RuntimeError("ERPNext Local only")
    if frappe.session.user != "Administrator":
        raise RuntimeError("Administrator bench execution required")
    if not int(frappe.conf.get("maintenance_mode", 0)):
        raise RuntimeError("Enable maintenance mode; stop scanners, workers and other writers first")
    registry._lock_warehouse(WAREHOUSE)
    rows = frappe.db.sql("select name,docstatus,workflow_state,set_warehouse,custom_physical_count from " + chr(96) + "tabStock Reconciliation" + chr(96) + " where name=%s for update", (DOCUMENT,), as_dict=True)
    if len(rows) != 1:
        raise RuntimeError("Expected exact test document")
    doc = rows[0]
    if doc.docstatus != 0 or doc.workflow_state != "For Recon" or doc.set_warehouse != WAREHOUSE or not doc.custom_physical_count:
        raise RuntimeError("Test document is no longer the expected unsubmitted count")
    reservations = frappe.db.sql("select name,reconciliation,warehouse,reservation_state,release_reason from " + chr(96) + "tabQCMC Physical Count Reservation" + chr(96) + " for update", as_dict=True)
    if len(reservations) != 1 or reservations[0].reconciliation != DOCUMENT or reservations[0].warehouse != WAREHOUSE:
        raise RuntimeError("Unexpected V2 reservation history")
    r = reservations[0]
    archived = r.reservation_state == "Released" and (r.release_reason or "").startswith(MARKER)
    if not archived and r.reservation_state != "Active":
        raise RuntimeError("Unexpected reservation state")
    # No V2 posting, inspection, tracked state, other V2 documents or outstanding sessions may be lost.
    tables = [row[0] for row in frappe.db.sql("select TABLE_NAME from information_schema.TABLES where TABLE_SCHEMA=DATABASE() and (TABLE_NAME like 'tabQCMC PC V2%' or TABLE_NAME like 'tabQCMC Physical Count%')")]
    expected = {"tabQCMC Physical Count Reservation": 1, "tabQCMC Physical Count Baseline": 1,
                "tabQCMC Physical Count V2 Event": 6}
    for table in tables:
        if table == "tabQCMC Physical Count Result":
            continue
        count = frappe.db.sql("select count(*) from " + chr(96) + table + chr(96))[0][0]
        if count != expected.get(table, 0):
            raise RuntimeError("Unexpected V2 records: " + table + " = " + str(count))
    if not set(expected).issubset(set(tables)):
        raise RuntimeError("Missing V2 evidence tables")
    from qcmc_logic.api.physical_count_dashboard_v2 import _events
    scope = registry._read_scope(frappe.db.get_value(registry.DOCTYPE, r.name,
                                    ["warehouse","count_mode","scope_json"], as_dict=True))
    totals, sources, actors, ids = _events(DOCUMENT, scope)
    expected_totals = {("EIB1048","B7GFR11L1A"):10000, ("VFP1.5I100","B7GFR11L3A"):0,
                       ("VFP1.5I500","B7GFR11L1A"):0, ("VFP1.5I500","B7GFR11L3A"):34800,
                       ("VFP1.5I500","MC2B7-STG"):15000, ("VFP8SM25","B7GFR11L3A"):0}
    if totals != expected_totals or sources != {"Manual":6} or len(ids)!=6:
        raise RuntimeError("Count journal differs from verified acceptance-test evidence")
    for doctype, filters in (
        ("QCMC Physical Count Result", {"parent": DOCUMENT}),
        ("Physical Count Submission", {"reconciliation": DOCUMENT}),
        ("Stock Ledger Entry", {"voucher_no": DOCUMENT}),
    ):
        if frappe.db.count(doctype, filters):
            raise RuntimeError("Unexpected linked operational rows: " + doctype)
    return r, archived


def preflight():
    r, archived = _check()
    frappe.db.rollback()
    return {"site": SITE, "document": DOCUMENT, "reservation": r.reservation_state,
            "archived": archived, "events_preserved": 6, "posting_rows": 0,
            "flags": {key: frappe.conf.get(key, 0) for key in FLAGS}}


def retire_local_test():
    r, archived = _check()
    if not archived:
        frappe.db.set_value(registry.DOCTYPE, r.name, {
            "reservation_state": "Released", "released_at": now_datetime(),
            "released_by": frappe.session.user,
            "release_reason": MARKER + " Operator approved return to pre-V2 workflow; six synthetic test count events retained; no posting."
        })
    frappe.db.commit()
    return {"document": DOCUMENT, "archived": True, "events_preserved": 6, "stock_changes": 0,
            "next": "Disable V2 site flags, reload server, then run verification"}


def verify_disabled():
    r, archived = _check()
    enabled = [key for key in FLAGS if str(frappe.conf.get(key, 0)).strip().lower() in ("1","true")]
    if not archived or enabled:
        raise RuntimeError("Rollback incomplete: archived=" + str(archived) + "; enabled=" + str(enabled))
    frappe.db.rollback()
    return {"legacy_workflow_enabled": True, "test_archived": True, "v2_flags_enabled": [],
            "six_events_retained": True, "no_stock_posting": True}
