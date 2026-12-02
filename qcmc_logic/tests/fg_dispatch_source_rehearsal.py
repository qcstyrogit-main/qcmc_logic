"""Verify real ledger source classifications; explicit purpose-tag fixture is rolled back."""
import frappe
from datetime import date
from decimal import Decimal
from qcmc_logic.dynamic_reorder_fg_demand import plant_monthly_demand

def run():
    assert frappe.local.site=="erp.qcstyro.local" and frappe.session.user=="Administrator"
    company="QC Styropackaging Corporation"
    warehouses=["FG - Sta Clara"]
    item="EIEHB1BL50"
    start,end=date(2026,10,1),date(2026,12,2)
    issue="QCQC-SC-FG-29"
    before=frappe.db.get_value("Stock Entry",issue,"custom_other_purpose")
    assert before=="TEST",before
    def read(scope):
        data=plant_monthly_demand(company,scope,[item],start,end)
        return {k:sum((v.get(k,Decimal(0)) for v in data.values()),Decimal(0)) for k in ("wts_out","dr","issuance_to_prod","net")}
    initial=read(warehouses)
    combined=read(["FG - Sta Clara","FG - Guyong"])
    assert initial["wts_out"]==65000,initial
    assert initial["dr"]==4000 and initial["issuance_to_prod"]==0,initial
    assert combined["wts_out"]==0 and combined["dr"]==4000,combined
    try:
        # Reclassify a real local TEST issue only inside this rollback transaction.
        # No new stock ledger or voucher created, no changes to inventory.
        frappe.db.set_value("Stock Entry",issue,"custom_other_purpose","Issuance to Production",update_modified=False)
        tagged=read(warehouses)
        expected=frappe.db.sql("""SELECT -SUM(actual_qty) FROM `tabStock Ledger Entry` WHERE voucher_type='Stock Entry' AND voucher_no=%s AND warehouse=%s AND item_code=%s AND is_cancelled=0 AND actual_qty<0""",(issue,warehouses[0],item))[0][0]
        assert expected==10000 and tagged["issuance_to_prod"]==expected,tagged
        assert tagged["net"]==initial["net"]+Decimal(str(expected))
    finally:
        frappe.db.rollback()
    assert frappe.db.get_value("Stock Entry",issue,"custom_other_purpose")==before
    assert read(warehouses)==initial
    return dict(single_warehouse=initial,combined_plant=combined,tagged_production_fixture=tagged,restored=True)
