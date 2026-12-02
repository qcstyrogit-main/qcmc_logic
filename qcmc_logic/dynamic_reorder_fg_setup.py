"""Idempotent FG quarterly configuration on the existing reorder DocTypes."""
import frappe
from qcmc_logic.dynamic_reorder_fg_quarter import SCOPE_FIELD, ENABLE_FIELD, TIME_FIELD, EFFECTIVE_FIELD, AUTO_FIELD

def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    create_custom_fields({
        "Reorder Policy Mapping":[dict(fieldname=SCOPE_FIELD,label="Quarterly FG Plant TIL",fieldtype="Check",default="0",insert_after="replenishment_warehouse",description="Use previous-quarter dispatch on January, April, July and October 7. QC/MC consolidated FG plants only.")],
        "Reorder Schedule Settings":[
            dict(fieldname="custom_fg_quarterly_section",label="FG Plant Quarterly TIL",fieldtype="Section Break",insert_after="schedule_overview"),
            dict(fieldname=ENABLE_FIELD,label="Enable Quarterly FG Plant Calculations",fieldtype="Check",default="0",insert_after="custom_fg_quarterly_section",description="Runs on the 7th of January, April, July and October. Saves recommendations for review by default. Flagged plant mappings use this schedule instead of the general schedule."),
            dict(fieldname=TIME_FIELD,label="FG Quarterly Execution Time (Manila)",fieldtype="Time",default="02:00:00",insert_after=ENABLE_FIELD),
            dict(fieldname=EFFECTIVE_FIELD,label="First Eligible FG Quarterly Date",fieldtype="Date",read_only=1,insert_after=TIME_FIELD),
            dict(fieldname=AUTO_FIELD,label="Auto Apply Eligible Quarterly TIL",fieldtype="Check",default="0",insert_after=EFFECTIVE_FIELD,description="Opt-in only. Existing approved managed rows, positive demand, classified dispatch, within policy limits; policy must allow automatic updating and not require approval. Simulation and native auto reorder must be off. No Material Requests generated here.")]},update=True)
    for dt in ("Reorder Policy Mapping","Reorder Schedule Settings"):
        frappe.clear_cache(doctype=dt)

def configure_local():
    """Prepare real local mappings and an explicitly reviewed preview schedule only."""
    if frappe.local.site!="erp.qcstyro.local" or frappe.session.user!="Administrator":
        frappe.throw("Local Administrator only")
    from qcmc_logic.dynamic_reorder_fg_quarter import validate_plant,validate_schedule
    from qcmc_logic.dynamic_reorder_policy import mapping_warehouses
    from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
    install()
    base=frappe.get_doc("Reorder Policy","2k30hl0c0r")
    assert base.inventory_category=="FG" and base.inventory_type=="INDUSTRIAL" and base.enabled
    mc=frappe.get_doc("Reorder Policy Mapping","f6p9o9s0po")
    assert set(mapping_warehouses(mc))=={"FG - MC1","FG - MC2"} and mc.enabled
    mc.set(SCOPE_FIELD,1)
    validate_plant(mc,base)
    mc.save()
    title="QC Plant - Guyong & Sta Clara (Industrial)"
    name=frappe.db.get_value("Reorder Policy Mapping",{"mapping_name":title},"name")
    qc=frappe.get_doc("Reorder Policy Mapping",name) if name else frappe.get_doc(dict(
        doctype="Reorder Policy Mapping",mapping_name=title,company="QC Styropackaging Corporation",policy=base.name,
        enabled=1,warehouses=[dict(warehouse="FG - Guyong"),dict(warehouse="FG - Sta Clara")],
        replenishment_warehouse="FG - Guyong",automatic_draft_replenishment=0))
    assert qc.policy==base.name and qc.enabled and not qc.automatic_draft_replenishment and qc.replenishment_warehouse=="FG - Guyong"
    qc.set(SCOPE_FIELD,1)
    validate_plant(qc,base)
    qc.save() if name else qc.insert()
    food=frappe.get_doc("Reorder Policy","fe6h68ou91")
    assert food.inventory_category=="FG" and food.inventory_type=="FOOD PACKAGING" and food.enabled
    food_mappings=[]
    for company,title,warehouses,dest in [
        ("QC Styropackaging Corporation","QC Plant - Guyong & Sta Clara (Food Packaging)",["FG - Guyong","FG - Sta Clara"],"FG - Guyong"),
        ("Multiplast Corporation","MC Plant - MC1 & MC2 (Food Packaging)",["FG - MC1","FG - MC2"],"FG - MC1")]:
        name=frappe.db.get_value("Reorder Policy Mapping",{"mapping_name":title},"name")
        mapping=frappe.get_doc("Reorder Policy Mapping",name) if name else frappe.get_doc(dict(
            doctype="Reorder Policy Mapping",mapping_name=title,company=company,policy=food.name,
            enabled=1,warehouses=[dict(warehouse=w) for w in warehouses],
            replenishment_warehouse=dest,automatic_draft_replenishment=0))
        assert mapping.policy==food.name and mapping.company==company and mapping.enabled and not mapping.automatic_draft_replenishment and mapping.replenishment_warehouse==dest
        mapping.set(SCOPE_FIELD,1)
        validate_plant(mapping,food)
        mapping.save() if name else mapping.insert()
        food_mappings.append(mapping.name)
    schedule=frappe.get_single("Reorder Schedule Settings")
    schedule.set(ENABLE_FIELD,1)
    schedule.set(TIME_FIELD,"02:00:00")
    validate_schedule(schedule)
    schedule.save()
    assert frappe.db.get_single_value("Reorder Settings","preview_only")
    sync_jobs()
    frappe.db.commit()
    return dict(mc=mc.name,qc=qc.name,food_mappings=food_mappings,enabled=schedule.get(ENABLE_FIELD),time=str(schedule.get(TIME_FIELD)),
                effective=str(schedule.get(EFFECTIVE_FIELD)),srf_unchanged=True)
