"""ERP-Local manual and real XLSX integration; all test rows rolled back."""
from io import BytesIO
from base64 import b64encode
from uuid import uuid4
from unittest.mock import patch
import frappe
from frappe.utils import nowdate,nowtime
from openpyxl import Workbook
from qcmc_logic.api import physical_count_manual_v2 as api
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector

def workbook(rows):
    book=Workbook()
    book.active.title="Physical Count"
    book.active.append(api.HEADERS)
    for row in rows:
        book.active.append(row)
    out=BytesIO()
    book.save(out)
    return b64encode(out.getvalue()).decode()

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    original=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    wh,item,loc=original.set_warehouse,"EIEHB1BL50","B3GFAR2L1C1"
    uom=frappe.db.get_value("Item",item,"stock_uom")
    before=(frappe.db.count(journal.DOCTYPE),frappe.db.count(registry.DOCTYPE))
    name=None
    checks=[]
    try:
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=original.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1
        doc.workflow_state="Draft"
        doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=original.expense_account,original.cost_center
        doc.append("items",{"item_code":item,"warehouse":wh,"qty":7549860,
                            "valuation_rate":172.91272019,"stock_uom":uom})
        doc.insert(ignore_permissions=True)
        name=doc.name
        assert not api.availability(name)["available"]
        with patch.object(registry,"_enabled",return_value=True):
            registry.reserve_scope(name,CountScope(wh,Mode.PARTIAL,(Selector(item=item),)))
            assert api.availability(name)["available"]
            row={"item":item,"location":loc,"uom":uom,"quantity":10,"expected_previous":0,"action":"ADD"}
            eid=str(uuid4())
            preview=api.manual_preview(name,row,eid)
            assert preview["valid"] and frappe.db.count(journal.DOCTYPE,{"reconciliation":name})==0
            checks.append("manual_preview_no_write")
            api.manual_confirm(name,row,eid,preview["preview_digest"])
            checks.append("manual_confirm_persisted")
            valid=workbook([[item,loc,uom,3,10,"DEDUCT",None,None]])
            invalid=workbook([[item,loc,uom,3,10,"DEDUCT",None,None],
                              [item,"INVALID-LOCATION",uom,1,0,"ADD",None,None]])
            report=api.excel_preview(name,invalid)
            assert not report["valid"] and report["errors"][0]["row"]==3
            assert frappe.db.count(journal.DOCTYPE,{"reconciliation":name})==1
            checks.append("xlsx_row_error_no_write")
            report=api.excel_preview(name,valid)
            assert report["valid"]
            other={**row,"quantity":2,"expected_previous":10}
            other_id=str(uuid4())
            other_preview=api.manual_preview(name,other,other_id)
            api.manual_confirm(name,other,other_id,other_preview["preview_digest"])
            try:
                api.excel_confirm(name,valid,report["preview_digest"])
            except ValueError:
                pass
            else:
                raise AssertionError("Stale import accepted")
            assert frappe.db.count(journal.DOCTYPE,{"reconciliation":name})==2
            checks.append("stale_import_rejected")
            zero=workbook([[item,loc,uom,0,12,"RECOUNT","Verified empty",None]])
            report=api.excel_preview(name,zero)
            assert report["valid"]
            result=api.excel_confirm(name,zero,report["preview_digest"])
            assert result["balances"][0]["quantity"]=="0"
            checks.append("xlsx_explicit_zero_persisted")
            replay=api.excel_preview(name,zero)
            assert replay["outcomes"][0]["replayed"]
            api.excel_confirm(name,zero,replay["preview_digest"])
            assert frappe.db.count(journal.DOCTYPE,{"reconciliation":name})==3
            checks.append("xlsx_same_file_retry_no_duplicate")
            formula=workbook([[item,loc,uom,"=1+2",0,"ADD",None,None]])
            assert not api.excel_preview(name,formula)["valid"]
            checks.append("formula_rejected")
            api.template(name)
            assert frappe.response["filecontent"][:2]==b"PK"
            checks.append("downloadable_xlsx_template")
            from qcmc_logic.physical_count_baseline_v2 import capture
            capture(name,wh)
            blind=api.blind_rows(name)
            assert len(blind["rows"])==120
            assert all(set(row)=={"item","location","uom"} for row in blind["rows"])
            checks.append("blind_sheet_no_book_quantities")
    finally:
        frappe.db.rollback()
    assert (frappe.db.count(journal.DOCTYPE),frappe.db.count(registry.DOCTYPE))==before
    assert name and not frappe.db.exists("Stock Reconciliation",name)
    assert frappe.db.get_value("Stock Reconciliation",original.name,"docstatus")==0
    return {"passed":len(checks),"checks":checks,"rollback_verified":True,"feature_enabled":False}
