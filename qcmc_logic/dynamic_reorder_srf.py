"""Provincial SRF scheduling, using the existing guarded transfer MR engine."""
from datetime import datetime
from qcmc_logic.dynamic_reorder_schedule import ZONE, WEEKDAYS, parse_time

SETTINGS = "SRF Schedule Settings"
HISTORY = "SRF Execution History"
REGIONS = ("Luzon", "Visayas", "Mindanao")
DEFAULTS = {"Luzon": "Friday", "Visayas": "Friday", "Mindanao": "Thursday"}


def region_config(doc, region):
    if region not in REGIONS:
        raise ValueError("Invalid SRF region")
    prefix = region.lower()
    weekday = doc.get(prefix + "_weekday") or DEFAULTS[region]
    clock = parse_time(doc.get(prefix + "_time") or "14:00:00")
    if weekday not in WEEKDAYS or clock.second or clock.microsecond or clock.tzinfo:
        raise ValueError("Choose a weekday and HH:MM Philippine time")
    return weekday, clock


def due_slot(now, doc, region):
    """Only the current business day's slot; no past-day catch-up."""
    if now.tzinfo is None:
        raise ValueError("Timezone-aware clock required")
    now = now.astimezone(ZONE)
    weekday, clock = region_config(doc, region)
    slot = datetime.combine(now.date(), clock, tzinfo=ZONE)
    if now.weekday() != WEEKDAYS.index(weekday) or now < slot:
        return None
    effective = doc.get("effective_from_iso")
    if not effective:
        return None
    activated = datetime.fromisoformat(str(effective))
    return slot if activated.tzinfo and slot > activated else None


def execution_key(slot, region, calculation):
    import hashlib
    return hashlib.sha256(("srf-v1|" + slot.date().isoformat() + "|" + region + "|" + calculation).encode()).hexdigest()


def validate_settings(doc, method=None):
    import frappe
    from frappe.utils import cint
    from qcmc_logic.dynamic_reorder_clock import business_now
    if frappe.session.user != "Administrator":
        frappe.throw("Only Administrator can configure SRF scheduling", frappe.PermissionError)
    try:
        for region in REGIONS:
            region_config(doc, region)
    except (TypeError, ValueError) as exc:
        frappe.throw(str(exc))
    old = doc.get_doc_before_save()
    fields = ["enabled", "finalize_requests"] + [
        region.lower() + suffix for region in REGIONS for suffix in ("_weekday", "_time")]
    if not old or not old.get("effective_from_iso") or any(str(old.get(f)) != str(doc.get(f)) for f in fields):
        doc.effective_from_iso = business_now().isoformat()
    else:
        doc.effective_from_iso = old.effective_from_iso
    if cint(doc.finalize_requests) and not cint(doc.enabled):
        frappe.throw("Enable regional scheduling before enabling finalization")


def regional_enabled():
    import frappe
    from frappe.utils import cint
    return bool(frappe.db.exists("DocType", SETTINGS)
                and cint(frappe.db.get_single_value(SETTINGS, "enabled")))


def scheduled_srf():
    """Run only approved provincial transfers; commit request and audit atomically."""
    import frappe
    from frappe.utils import cint, now_datetime
    from qcmc_logic.dynamic_reorder_clock import business_now
    from qcmc_logic.dynamic_reorder_replenishment import automatic_enabled, _create_draft
    if not regional_enabled() or not automatic_enabled():
        return {"status": "Disabled"}
    if frappe.session.user != "Administrator":
        frappe.throw("Administrator required", frappe.PermissionError)
    if not frappe.db.exists("DocType", HISTORY) or not frappe.get_meta("Warehouse").has_field("custom_srf_region"):
        return {"status": "Not Installed"}
    lock = frappe.cache.lock("qcmc_consolidated_replenishment", timeout=7200)
    if not lock.acquire(blocking=False):
        return {"status": "Already Running"}
    counts = dict(checked=0, created=0, finalized=0, skipped=0, failed=0)
    try:
        settings = frappe.get_single(SETTINGS)
        for region in REGIONS:
            slot = due_slot(business_now(), settings, region)
            if not slot:
                continue
            names = frappe.db.sql("""
                SELECT h.name FROM `tabReorder Calculation History` h
                JOIN `tabItem Reorder` r ON r.name=h.reorder_row AND r.custom_reorder_history=h.name
                JOIN `tabReorder Policy Mapping` m ON m.name=h.mapping
                JOIN `tabWarehouse` w ON w.name=m.replenishment_warehouse
                WHERE h.status='Approved' AND r.custom_managed_reorder=1
                  AND m.enabled=1 AND m.automatic_draft_replenishment=1
                  AND r.material_request_type='Transfer'
                  AND w.custom_is_province=1 AND w.custom_srf_region=%s AND h.warehouse=w.name
                ORDER BY h.name
            """, (region,), pluck=True)
            for name in names:
                current = frappe.get_single(SETTINGS)
                if (not cint(current.enabled) or not automatic_enabled()
                    or current.effective_from_iso != settings.effective_from_iso
                    or due_slot(business_now(), current, region) != slot):
                    return dict(counts, status="Stopped")
                key = execution_key(slot, region, name)
                if frappe.db.exists(HISTORY, {"execution_key": key}):
                    continue
                counts["checked"] += 1
                try:
                    result = _create_draft(name, automatic=True, expected_request_type="Transfer",
                                           expected_srf_region=region)
                    request = result.get("name") if result["status"] == "Draft Created" else None
                    status = result["status"]
                    if request and cint(current.finalize_requests):
                        mr = frappe.get_doc("Material Request", request, for_update=True)
                        if (mr.docstatus != 0 or mr.material_request_type != "Material Transfer"
                            or mr.custom_replenishment_history != name):
                            frappe.throw("Generated SRF identity changed; review required")
                        mr.submit()
                        status = "Finalized"
                    frappe.get_doc(dict(doctype=HISTORY, execution_key=key, region=region,
                        scheduled_date=slot.date(), scheduled_time=slot.strftime("%H:%M:%S"),
                        calculation=name, material_request=request, status=status,
                        executed_at=now_datetime(), details=frappe.as_json(result))).insert(ignore_permissions=True)
                    frappe.db.commit()
                    counts["created" if request else "skipped"] += 1
                    if status == "Finalized":
                        counts["finalized"] += 1
                except Exception as exc:
                    frappe.db.rollback()
                    frappe.get_doc(dict(doctype=HISTORY, execution_key=key, region=region,
                        scheduled_date=slot.date(), scheduled_time=slot.strftime("%H:%M:%S"),
                        calculation=name, status="Review Required", executed_at=now_datetime(),
                        details=frappe.as_json({"reason": str(exc)[:1000]}))).insert(ignore_permissions=True)
                    frappe.db.commit()
                    counts["failed"] += 1
        return dict(counts, status="Completed")
    finally:
        lock.release()
