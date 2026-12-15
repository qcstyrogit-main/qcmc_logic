"""Read-only ERP-Local acceptance probe for the V2 inventory projection."""
import frappe
from qcmc_logic.inventory_balance_v2 import inspect_item


def run():
    if frappe.local.site != "erp.qcstyro.local":
        raise ValueError("ERP-Local only")
    result = inspect_item("EIEHB1BL50", "FG - Sta Clara")
    draft = frappe.get_doc("Stock Reconciliation", "MAT-RECO-2026-00044")
    assert draft.docstatus == 0, "Test document is no longer a draft"
    locations = result.pop("locations")
    result["location_count"] = len(locations)
    result["zero_locations"] = sum(q == 0 for q in locations.values())
    result["draft_status"] = draft.docstatus
    result["draft_count_rows"] = len(draft.custom_physical_count_results)
    result["negative_locations"] = {k: str(v) for k, v in result["negative_locations"].items()}
    return {k: str(v) if hasattr(v, "as_tuple") else v for k, v in result.items()}
