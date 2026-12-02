"""Local rollback-only rehearsal of all configured mappings on the next quarter slot."""
import frappe
from datetime import datetime,date
from unittest.mock import patch
from qcmc_logic.dynamic_reorder_fg_quarter import scheduled,ZONE,SCOPE_FIELD
from qcmc_logic.dynamic_reorder_batch import BATCH,RESULT
from qcmc_logic.dynamic_reorder_audit import key

def run():
    assert frappe.local.site=="erp.qcstyro.local" and frappe.session.user=="Administrator"
    assert frappe.db.get_single_value("Reorder Settings","preview_only")
    before=frappe.db.sql("SELECT name,warehouse_reorder_level,warehouse_reorder_qty,custom_reorder_history FROM `tabItem Reorder` ORDER BY name")
    mr=frappe.db.count("Material Request")
    mappings=frappe.get_all("Reorder Policy Mapping",filters={SCOPE_FIELD:1,"enabled":1},fields=["name","company","inventory_type"])
    assert len(mappings)==4
    slot=date(2027,1,7)
    names=[key("fg-quarter-v1",str(slot),r.name) for r in mappings]
    assert not any(frappe.db.exists(BATCH,n) for n in names)
    # Clock only is simulated: transactions are the real incomplete local Q4 data.
    # No commits permitted and no scheduler setting or stock data is changed.
    output=[]
    try:
        with patch("qcmc_logic.dynamic_reorder_clock.business_now",return_value=datetime(2027,1,7,2,tzinfo=ZONE)),patch("qcmc_logic.dynamic_reorder_service.business_date",return_value=slot),patch.object(frappe.db,"commit",return_value=None):
            first=scheduled()
            assert first["failed"]==0 and len(first["batches"])==4,first
            for mapping,name in zip(mappings,names):
                batch=frappe.get_doc(BATCH,name)
                assert batch.status in ("Pending Review","Completed") and not batch.failed_items
                sample=frappe.get_all(RESULT,filters={"batch":name,"item_code":["in",["EIB1048","EIEHB1BL50"]]},fields=["item_code","status","snapshot"])
                items=[]
                for r in sample:
                    s=frappe.parse_json(r.snapshot)
                    if "total_dispatch" not in s: continue
                    assert s["historical_start"]=="2026-10-01" and s["historical_end"]=="2026-12-31"
                    items.append(dict(item=r.item_code,status=r.status,dispatch=s["dispatch_breakdown"],total=s["total_dispatch"],weekly=s["weekly_average"],rol=s.get("reorder_level"),roq=s.get("reorder_qty")))
                output.append(dict(company=mapping.company,type=mapping.inventory_type,batch=name,total=batch.total_items,pending=batch.pending_items,samples=items))
            second=scheduled()
            assert all(r["status"]=="Already Calculated" for r in second["batches"]),second
            assert frappe.db.count("Material Request")==mr
            assert frappe.db.sql("SELECT name,warehouse_reorder_level,warehouse_reorder_qty,custom_reorder_history FROM `tabItem Reorder` ORDER BY name")==before
    finally:
        frappe.db.rollback()
    assert not any(frappe.db.exists(BATCH,n) for n in names)
    return dict(first=output,repeat=second,rolled_back=True)
