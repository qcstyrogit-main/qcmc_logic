"""Supersede only safely replaceable Reorder Management requests.
All methods run in the caller's transaction. No commits, no direct-entry hooks.
"""
from decimal import Decimal
import frappe
from frappe.utils import getdate
from qcmc_logic.dynamic_reorder_calculation import number
from qcmc_logic.dynamic_reorder_clock import business_date


def downstream_active(name, request_type):
    # Lock the downstream rows too; drafts or in-transit stock must never be
    # stranded by a request closure. Completed WT receipts remain untouched.
    if request_type == "Transfer":
        if frappe.db.sql("""
            SELECT wt.name FROM `tabWarehouse Transfer` wt
            JOIN `tabWarehouse Transfer Details` d ON d.parent=wt.name
            WHERE (d.material_request=%s OR d.reference_doc=%s)
              AND wt.docstatus IN (0,1)
              AND (wt.docstatus=0 OR COALESCE(wt.transfer_status,'')!='Received')
            FOR UPDATE
        """, (name,name)):
            return True
        if frappe.db.sql("""
            SELECT pl.name FROM `tabPick List` pl
            LEFT JOIN `tabPick List Item` d ON d.parent=pl.name
            WHERE (pl.material_request=%s OR d.material_request=%s)
              AND pl.docstatus IN (0,1)
              AND COALESCE(pl.status,'') NOT IN ('Completed','Cancelled')
              AND NOT EXISTS (SELECT 1 FROM `tabWarehouse Transfer` wt
                   WHERE wt.name=pl.custom_warehouse_transfer AND wt.docstatus=1 AND wt.transfer_status='Received')
            FOR UPDATE
        """, (name,name)):
            return True
        # Native stock entry routes: conservatively protect transit or drafts.
        return bool(frappe.db.sql("""
            SELECT se.name FROM `tabStock Entry` se
            JOIN `tabStock Entry Detail` d ON d.parent=se.name
            WHERE d.material_request=%s AND se.docstatus IN (0,1)
              AND (se.docstatus=0 OR COALESCE(se.add_to_transit,0)=1)
            FOR UPDATE
        """, (name,)))
    if request_type == "Manufacture":
        return bool(frappe.db.sql("""
            SELECT name FROM `tabWork Order` WHERE material_request=%s
            AND docstatus IN (0,1) AND COALESCE(status,'') NOT IN ('Completed','Closed','Cancelled')
            FOR UPDATE
        """, (name,)))
    if request_type == "Purchase":
        return bool(frappe.db.sql("""
            SELECT po.name FROM `tabPurchase Order` po JOIN `tabPurchase Order Item` d ON d.parent=po.name
            WHERE d.material_request=%s AND po.docstatus IN (0,1)
              AND COALESCE(po.status,'') NOT IN ('Completed','Closed','Cancelled')
              AND (po.docstatus=0 OR COALESCE(d.received_qty,0)<d.qty)
            FOR UPDATE
        """, (name,)))
    return True


def replacement_plan(history, item_code, request_type, names, automatic=False, regional=False):
    """Return (replaceable submitted documents, blockers); never close a manual MR."""
    old, blockers = [], []
    native_type = "Material Transfer" if request_type=="Transfer" else request_type
    today = business_date()
    for name in sorted(set(names)):
        mr = frappe.get_doc("Material Request", name, for_update=True)
        if mr.docstatus==2 or mr.status in ("Stopped","Cancelled","Received","Issued","Transferred","Manufactured"):
            continue
        if (mr.docstatus!=1 or mr.status not in ("Pending","Partially Received","Partially Ordered","Submitted","Open")
                or mr.company!=history.company or mr.material_request_type!=native_type
                or not mr.get("custom_replenishment_history")
                or mr.get("custom_replenishment_mapping")!=history.mapping
                or len(mr.items)!=1):
            blockers.append(name); continue
        line=mr.items[0]
        if line.item_code!=item_code or line.warehouse!=history.warehouse:
            blockers.append(name); continue
        # Verify provenance against the historical calculation, not a copied tag.
        prior=frappe.db.get_value("Reorder Calculation History",mr.custom_replenishment_history,
            ["company","mapping","item_code","warehouse"],as_dict=True,for_update=True)
        if not prior or (prior.company,prior.mapping,prior.item_code,prior.warehouse)!=(history.company,history.mapping,item_code,history.warehouse):
            blockers.append(name); continue
        # One live request per item/destination/day. The generic 15-minute
        # background checker also requires a newer approved calculation to replace.
        if (not mr.transaction_date or getdate(mr.transaction_date)>=today
                or (automatic and not regional and mr.custom_replenishment_history==history.name)):
            blockers.append(name); continue
        if number(line.stock_qty or 0)<=number(line.ordered_qty or 0):
            blockers.append(name); continue
        if mr.get("transfer_status")=="In Transit" or downstream_active(name,request_type):
            blockers.append(name); continue
        old.append(mr)
    return old, blockers


def projected_without_superseded(history, item_code, old):
    """Replace the indented component with current native outstanding demand,
    excluding old MRs. Correct stale Bin.indented_qty after partial WT receipts.
    Already received stock and every other projected component are preserved.
    """
    if not old:
        raise ValueError("No replacement requests")
    scope=tuple(frappe.parse_json(history.details or "{}").get("warehouses") or [])
    if not scope or history.warehouse not in scope:
        frappe.throw("Approved warehouse scope missing")
    bins=frappe.db.sql("""
        SELECT warehouse,projected_qty,indented_qty FROM `tabBin`
        WHERE item_code=%s AND warehouse IN %s FOR UPDATE
    """,(item_code,scope),as_dict=True)
    outstanding=frappe.db.sql("""
        SELECT mr.name,mr.material_request_type,d.stock_qty,d.ordered_qty
        FROM `tabMaterial Request` mr JOIN `tabMaterial Request Item` d ON d.parent=mr.name
        WHERE d.item_code=%s AND d.warehouse IN %s AND mr.docstatus=1
          AND mr.status!='Stopped' AND d.stock_qty>d.ordered_qty
        FOR UPDATE
    """,(item_code,scope),as_dict=True)
    excluding={mr.name for mr in old}
    pending=Decimal(0)
    for row in outstanding:
        if row.name in excluding:continue
        qty=number(row.stock_qty or 0)-number(row.ordered_qty or 0)
        if row.material_request_type=="Material Issue":pending-=qty
        elif row.material_request_type in ("Purchase","Manufacture","Customer Provided","Material Transfer"):pending+=qty
    return sum((number(b.projected_qty or 0)-number(b.indented_qty or 0) for b in bins),Decimal(0))+pending


def close_superseded(old, replacement):
    for mr in old:
        # Native close updates indented/projected quantities and retains all
        # submitted transaction history, including completed partial receipts.
        mr.update_status("Stopped")
        mr.add_comment("Comment","Reorder Management: remaining quantity closed; replaced by "+replacement.name)
        replacement.add_comment("Comment","Supersedes outstanding Material Request "+mr.name)
