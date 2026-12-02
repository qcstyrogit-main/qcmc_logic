"""FG quarterly dispatch, classified by voucher and stock ledger identity."""
from decimal import Decimal
import frappe
from qcmc_logic.dynamic_reorder_demand import monthly_demand, aggregate_movements
from qcmc_logic.dynamic_reorder_fg_quarter import SOURCES


def plant_monthly_demand(company,warehouses,items,start,end,deduct_returns=True):
    if not warehouses or not items:
        return {}
    params=(company,tuple(warehouses),tuple(items),start,end)
    bounds="s.company=%s AND s.warehouse IN %s AND s.item_code IN %s AND s.posting_date BETWEEN %s AND %s AND s.is_cancelled=0"
    columns="s.name id,s.item_code,s.warehouse,s.posting_date,s.actual_qty,s.is_cancelled,v.docstatus"
    # Use WT header endpoints for consolidation, not the intermediate transit warehouse.
    wt_types="'Warehouse Transfer','Intercompany Warehouse Transfer','Provincial Warehouse Transfer'"
    wts=frappe.db.sql(f"""
        SELECT {columns},v.is_return,'Plant WTS Out' source_type,
        wt.source_warehouse source,wt.target_warehouse target
        FROM `tabStock Ledger Entry` s JOIN `tabStock Entry` v ON v.name=s.voucher_no
        JOIN `tabWarehouse Transfer` wt ON v.name IN (wt.source_stock_entry,wt.target_stock_entry)
        WHERE s.voucher_type='Stock Entry' AND v.docstatus=1 AND wt.docstatus=1 AND {bounds}
        AND wt.transfer_type IN ({wt_types}) AND s.warehouse=wt.source_warehouse
        AND NOT EXISTS (SELECT 1 FROM `tabStock Ledger Entry` direct
        WHERE direct.voucher_type='Warehouse Transfer' AND direct.voucher_no=wt.name
        AND direct.item_code=s.item_code AND direct.warehouse=s.warehouse
        AND direct.is_cancelled=0 AND SIGN(direct.actual_qty)=SIGN(s.actual_qty))
    """,params,as_dict=True)
    flag="v.is_return" if frappe.get_meta("Warehouse Transfer").has_field("is_return") else "0"
    wts.extend(frappe.db.sql(f"""
        SELECT {columns},{flag} is_return,'Plant WTS Out' source_type,
        v.source_warehouse source,v.target_warehouse target
        FROM `tabStock Ledger Entry` s JOIN `tabWarehouse Transfer` v ON v.name=s.voucher_no
        WHERE s.voucher_type='Warehouse Transfer' AND v.docstatus=1 AND {bounds}
        AND v.transfer_type IN ({wt_types}) AND s.warehouse=v.source_warehouse
    """,params,as_dict=True))
    # Generic Material Issue is not automatically production. Require explicit purpose.
    # Count only a plant FG ledger exit; later consumption in WIP is outside the scope.
    prod=frappe.db.sql(f"""
        SELECT {columns},v.is_return,'Plant Issuance to Production' source_type,
        d.s_warehouse source,d.t_warehouse target
        FROM `tabStock Ledger Entry` s JOIN `tabStock Entry` v ON v.name=s.voucher_no
        JOIN `tabStock Entry Detail` d ON d.name=s.voucher_detail_no AND d.parent=v.name
        WHERE s.voucher_type='Stock Entry' AND v.docstatus=1 AND {bounds}
        AND NOT EXISTS (SELECT 1 FROM `tabWarehouse Transfer` wt
        WHERE v.name IN (wt.source_stock_entry,wt.target_stock_entry))
        AND (v.purpose IN ('Material Transfer for Manufacture','Material Consumption for Manufacture','Manufacture')
        OR (v.purpose='Material Issue' AND LOWER(TRIM(COALESCE(v.custom_other_purpose,''))) IN
            ('issuance to prod','issuance to production','issue to production','production issuance')))
    """,params,as_dict=True)
    # Unclassified external exits are not dispatch; surface them to block unattended application.
    ambiguous=frappe.db.sql(f"""
        SELECT {columns},v.is_return,'Unclassified FG Exit' source_type,
        d.s_warehouse source,d.t_warehouse target
        FROM {chr(96)}tabStock Ledger Entry{chr(96)} s JOIN {chr(96)}tabStock Entry{chr(96)} v ON v.name=s.voucher_no
        JOIN {chr(96)}tabStock Entry Detail{chr(96)} d ON d.name=s.voucher_detail_no AND d.parent=v.name
        WHERE s.voucher_type='Stock Entry' AND v.docstatus=1 AND {bounds}
        AND s.actual_qty<0 AND COALESCE(v.is_return,0)=0
        AND NOT EXISTS (SELECT 1 FROM {chr(96)}tabWarehouse Transfer{chr(96)} wt
        WHERE v.name IN (wt.source_stock_entry,wt.target_stock_entry))
        AND (v.purpose='Material Transfer' OR (v.purpose='Material Issue' AND
          LOWER(TRIM(COALESCE(v.custom_other_purpose,''))) NOT IN
            ('issuance to prod','issuance to production','issue to production','production issuance')))
    """,params,as_dict=True)
    unknown=aggregate_movements(ambiguous,warehouses,("Unclassified FG Exit",),False)
    groups={
        "dr":monthly_demand(company,warehouses,items,start,end,deduct_returns,sources=("Delivery Note",)),
        "wts_out":aggregate_movements(wts,warehouses,SOURCES,deduct_returns),
        "issuance_to_prod":aggregate_movements(prod,warehouses,SOURCES,deduct_returns)}
    result={}
    for category, data in groups.items():
        for key,value in data.items():
            row=result.setdefault(key,dict(gross=Decimal(0),returns=Decimal(0),net=Decimal(0)))
            for field in ("gross","returns","net"):
                row[field]+=value[field]
            row[category]=value["net"]
    for key,value in unknown.items():
        row=result.setdefault(key,dict(gross=Decimal(0),returns=Decimal(0),net=Decimal(0)))
        row["unclassified_out"]=value["gross"]
    return result
