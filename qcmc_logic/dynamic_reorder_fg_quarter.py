"""Quarterly FG plant calculation; existing batch/approval engine remains authoritative."""
from datetime import date, datetime, timedelta
from qcmc_logic.dynamic_reorder_schedule import ZONE, parse_time

METHOD = "Previous Quarter"
SOURCES = ("Delivery Note", "Plant WTS Out", "Plant Issuance to Production")
SCOPE_FIELD = "custom_fg_quarterly"
ENABLE_FIELD = "custom_fg_quarterly_enabled"
TIME_FIELD = "custom_fg_quarterly_time"
AUTO_FIELD = "custom_fg_quarterly_auto_apply"
EFFECTIVE_FIELD = "custom_fg_quarterly_effective"


def quarter_start(day):
    return date(day.year, ((day.month-1)//3)*3+1, 1)


def previous_quarter(day):
    end = quarter_start(day)-timedelta(days=1)
    return quarter_start(end),end


def latest_slot(now, clock):
    now=now.astimezone(ZONE)
    start=quarter_start(now.date())
    slot=datetime.combine(start.replace(day=7),clock,tzinfo=ZONE)
    if now < slot:
        start=quarter_start(start-timedelta(days=1))
        slot=datetime.combine(start.replace(day=7),clock,tzinfo=ZONE)
    return slot


def next_slot(now, clock):
    now=now.astimezone(ZONE)
    start=quarter_start(now.date())
    slot=datetime.combine(start.replace(day=7),clock,tzinfo=ZONE)
    if slot <= now:
        start=quarter_start(start+timedelta(days=92))
        slot=datetime.combine(start.replace(day=7),clock,tzinfo=ZONE)
    return slot


def validate_schedule(doc, method=None):
    from qcmc_logic.dynamic_reorder_clock import business_now
    import frappe
    if not frappe.get_meta(doc.doctype).has_field(ENABLE_FIELD):
        return
    try:
        clock=parse_time(doc.get(TIME_FIELD) or "02:00:00")
        if clock.second or clock.microsecond or clock.tzinfo:
            raise ValueError("FG quarterly time must use HH:MM in Philippine time")
    except (ValueError,TypeError) as exc:
        frappe.throw(str(exc))
    if doc.get(AUTO_FIELD) and not doc.get(ENABLE_FIELD):
        frappe.throw("Enable quarterly FG calculations before enabling automatic application")
    old=doc.get_doc_before_save()
    if not old or not old.get(EFFECTIVE_FIELD) or any(str(old.get(k))!=str(doc.get(k)) for k in (ENABLE_FIELD,TIME_FIELD,AUTO_FIELD)):
        doc.set(EFFECTIVE_FIELD,next_slot(business_now(),clock).date())
    else:
        doc.set(EFFECTIVE_FIELD,old.get(EFFECTIVE_FIELD))


def validate_plant(mapping, policy):
    import frappe
    from qcmc_logic.dynamic_reorder_policy import mapping_warehouses
    names=mapping_warehouses(mapping)
    if not mapping.get(SCOPE_FIELD):
        frappe.throw("Mapping is not designated for quarterly FG plant calculation")
    if policy.inventory_category!="FG" or mapping.get("transfer_source_warehouse"):
        frappe.throw("Quarterly FG calculation requires an FG plant mapping, not a provincial transfer mapping")
    allowed={"QC Styropackaging Corporation":{"FG - Guyong","FG - Sta Clara"},
             "Multiplast Corporation":{"FG - MC1","FG - MC2"}}
    if set(names)!=allowed.get(mapping.company):
        frappe.throw("Quarterly FG calculation requires the reviewed consolidated QC or MC plant warehouse scope")
    rows=frappe.get_all("Warehouse",filters={"name":["in",names]},fields=["name","warehouse_type","custom_is_province","disabled","is_group"])
    if len(rows)!=len(names) or any(r.warehouse_type!="Finished Goods" or r.custom_is_province or r.disabled or r.is_group for r in rows):
        frappe.throw("Quarterly scope must contain active non-provincial FG leaf warehouses")


def enabled():
    import frappe
    from frappe.utils import cint
    return bool(frappe.get_meta("Reorder Schedule Settings").has_field(ENABLE_FIELD) and
                cint(frappe.db.get_single_value("Reorder Schedule Settings",ENABLE_FIELD)))


def scheduled():
    """One deterministic preview batch per plant mapping and quarter; no approval or MR."""
    import frappe
    from frappe.utils import getdate
    from qcmc_logic.dynamic_reorder_clock import business_now
    from qcmc_logic.dynamic_reorder_batch import create_batch,populate,BATCH
    from qcmc_logic.dynamic_reorder_audit import key
    if not enabled() or not frappe.db.get_single_value("Reorder Settings","enabled"):
        return {"status":"Disabled"}
    if frappe.session.user!="Administrator":
        frappe.throw("Administrator required",frappe.PermissionError)
    cfg=frappe.get_single("Reorder Schedule Settings")
    now=business_now()
    slot=latest_slot(now,parse_time(cfg.get(TIME_FIELD) or "02:00:00"))
    effective=cfg.get(EFFECTIVE_FIELD)
    # Do not initiate surprise historical runs; allow recovery on the scheduled day only.
    if not effective or slot.date()<getdate(effective) or now.date()!=slot.date():
        return {"status":"Outside Schedule"}
    lock=frappe.cache.lock("qcmc_fg_quarterly",timeout=7200)
    if not lock.acquire(blocking=False):
        return {"status":"Already Running"}
    result={"status":"Completed","batches":[],"failed":0}
    try:
        for row in frappe.get_all("Reorder Policy Mapping",filters={"enabled":1,SCOPE_FIELD:1},fields=["name","company"]):
            if not enabled():
                result["status"]="Stopped"
                break
            name=key("fg-quarter-v1",str(slot.date()),row.name)
            try:
                existing=frappe.db.get_value(BATCH,name,"status")
                if existing in ("Completed","Pending Review"):
                    result["batches"].append(dict(batch=name,status="Already Calculated"))
                    continue
                # Failed attempts are not retried every 15 minutes without review.
                if existing:
                    result["batches"].append(dict(batch=name,status=existing))
                    continue
                doc=create_batch(row.company,row.name,slot.date(),trigger="FG Quarterly",name=name,period_method=METHOD)
                batch_result=populate(doc.name)
                if cfg.get(AUTO_FIELD):
                    from qcmc_logic.dynamic_reorder_fg_apply import apply_batch
                    batch_result["automatic_application"]=apply_batch(doc.name)
                    batch_result.update(frappe.db.get_value(BATCH,doc.name,["pending_items","approved_items","reverted_items","status"],as_dict=True))
                result["batches"].append(batch_result)
                frappe.db.commit()
            except Exception:
                frappe.db.rollback()
                frappe.log_error(title="FG quarterly calculation failed: "+row.name)
                # Persist a failed batch when possible, preventing endless reruns.
                if not frappe.db.exists(BATCH,name):
                    doc=create_batch(row.company,row.name,slot.date(),trigger="FG Quarterly",name=name,period_method=METHOD)
                    frappe.db.set_value(BATCH,doc.name,{"status":"Failed","last_error":"Review Error Log"})
                frappe.db.commit()
                result["failed"]+=1
        if result["failed"]:
            result["status"]="Completed with Errors"
        return result
    finally:
        lock.release()
