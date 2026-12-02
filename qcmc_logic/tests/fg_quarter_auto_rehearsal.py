"""Real local automatic apply, with temporary opt-ins and complete rollback."""
import frappe
from datetime import datetime,date
from unittest.mock import patch
from qcmc_logic.dynamic_reorder_fg_quarter import scheduled,ZONE,AUTO_FIELD,SCOPE_FIELD
from qcmc_logic.dynamic_reorder_batch import BATCH,RESULT
from qcmc_logic.dynamic_reorder_audit import key,HISTORY

def run():
    assert frappe.local.site=="erp.qcstyro.local" and frappe.session.user=="Administrator"
    assert frappe.db.get_single_value("Reorder Settings","preview_only")
    assert not frappe.db.get_single_value("Reorder Schedule Settings",AUTO_FIELD)
    before=frappe.db.sql("SELECT name,warehouse_reorder_level,warehouse_reorder_qty,custom_reorder_history FROM `tabItem Reorder` ORDER BY name")
    before_policy=frappe.db.get_value("Reorder Policy","2k30hl0c0r",["automatic_update_enabled","approval_required"])
    mr=frappe.db.count("Material Request")
    history_count=frappe.db.count(HISTORY)
    day=date(2027,1,7)
    names=[key("fg-quarter-v1",str(day),r) for r in frappe.get_all("Reorder Policy Mapping",filters={SCOPE_FIELD:1,"enabled":1},pluck="name")]
    assert not any(frappe.db.exists(BATCH,n) for n in names)
    name=key("fg-quarter-v1",str(day),"f6p9o9s0po")
    try:
        with patch.object(frappe.db,"commit",return_value=None),patch("qcmc_logic.dynamic_reorder_clock.business_now",return_value=datetime(2027,1,7,2,tzinfo=ZONE)),patch("qcmc_logic.dynamic_reorder_clock.business_date",return_value=day),patch("qcmc_logic.dynamic_reorder_service.business_date",return_value=day),patch("qcmc_logic.dynamic_reorder_audit.business_date",return_value=day),patch.object(frappe,"enqueue",return_value=None),patch.object(frappe,"publish_realtime",return_value=None),patch.object(frappe,"sendmail",return_value=None):
            frappe.db.set_single_value("Reorder Settings","preview_only",0)
            frappe.db.set_single_value("Reorder Schedule Settings",AUTO_FIELD,1)
            frappe.db.set_value("Reorder Policy","2k30hl0c0r",dict(approval_required=0,automatic_update_enabled=1))
            first=scheduled()
            assert first["failed"]==0,first
            row=frappe.db.get_value(RESULT,{"batch":name,"item_code":"EIB1048"},["status","approval_history","reason","snapshot"],as_dict=True)
            assert row.status=="Approved",dict(result=first,row=row)
            h=frappe.get_doc(HISTORY,row.approval_history)
            s=frappe.parse_json(h.details)
            assert s["application_mode"]=="FG Quarterly Automatic"
            actual=frappe.db.get_value("Item Reorder",h.reorder_row,["warehouse_reorder_level","warehouse_reorder_qty","custom_reorder_history"],as_dict=True)
            assert actual.warehouse_reorder_level==h.recommended_level and actual.warehouse_reorder_qty==h.recommended_qty and actual.custom_reorder_history==h.name
            second=scheduled()
            assert all(r["status"]=="Already Calculated" for r in second["batches"]),second
            assert frappe.db.count("Material Request")==mr
            assert frappe.db.count(HISTORY)==history_count+1
            output=dict(actual=actual,history=h.name,result=first,repeat=second)
    finally:
        frappe.db.rollback()
        frappe.clear_document_cache("Item","EIB1048")
        frappe.clear_document_cache("Reorder Policy","2k30hl0c0r")
        frappe.clear_document_cache("Reorder Settings","Reorder Settings")
        frappe.clear_document_cache("Reorder Schedule Settings","Reorder Schedule Settings")
    assert frappe.db.get_single_value("Reorder Settings","preview_only")
    assert not frappe.db.get_single_value("Reorder Schedule Settings",AUTO_FIELD)
    assert frappe.db.get_value("Reorder Policy","2k30hl0c0r",["automatic_update_enabled","approval_required"])==before_policy
    assert frappe.db.sql("SELECT name,warehouse_reorder_level,warehouse_reorder_qty,custom_reorder_history FROM `tabItem Reorder` ORDER BY name")==before
    assert frappe.db.count(HISTORY)==history_count and frappe.db.count("Material Request")==mr
    assert not any(frappe.db.exists(BATCH,n) for n in names)
    return dict(output,rolled_back=True)
