"""Local-only authenticated Desk location inspection endpoints."""
import frappe
from qcmc_logic import physical_count_location_inspection_v2 as service
from qcmc_logic import physical_count_reservation_v2 as registry

@frappe.whitelist()
def availability(reconciliation):
    if frappe.local.site!="erp.qcstyro.local" or not registry._enabled():
        return {"available":False}
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    doc.check_permission("read")
    return {"available":bool(doc.docstatus==0 and doc.workflow_state=="Draft"
        and "Stock User" in frappe.get_roles()
        and frappe.db.exists(registry.DOCTYPE,{"reconciliation":doc.name,"count_mode":"Full Warehouse","reservation_state":"Active"}))}

@frappe.whitelist(methods=["POST"])
def record(reconciliation,location,inspection_id,state,reason):
    return service.record(reconciliation,location,inspection_id,state,reason)
