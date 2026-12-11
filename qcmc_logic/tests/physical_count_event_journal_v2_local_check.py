"""Rollback-only ERP-Local event journal integration test."""
from uuid import uuid4
from unittest.mock import patch

import frappe
from frappe.utils import nowdate, nowtime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector


def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("ERP-Local with feature disabled only")
    original=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    wh=original.set_warehouse
    item="EIEHB1BL50"
    uom=frappe.db.get_value("Item",item,"stock_uom")
    location="B3GFAR2L1C1"
    before=(frappe.db.count(journal.DOCTYPE),frappe.db.count(registry.DOCTYPE))
    name=None
    def event(action,quantity,previous,source,reason=""):
        return {"identity":{"item":item,"warehouse":wh,"location":location},
                "event":{"event_id":str(uuid4()),"action":action,"quantity":quantity,
                         "expected_previous":previous,"source":source,"uom":uom,"reason":reason}}
    try:
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company=original.company
        doc.set_warehouse=wh
        doc.purpose="Stock Reconciliation"
        doc.custom_physical_count=1
        doc.workflow_state="Draft"
        doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=original.expense_account,original.cost_center
        doc.append("items",{"item_code":item,"warehouse":wh,"qty":7549860,
                            "valuation_rate":172.91272019,"stock_uom":uom})
        doc.insert(ignore_permissions=True)
        name=doc.name
        with patch.object(registry,"_enabled",return_value=True):
            registry.reserve_scope(name,CountScope(wh,Mode.PARTIAL,(Selector(item=item),)))
            first=event("ADD",10,0,"Scanner")
            second=event("DEDUCT",3,10,"Manual")
            third=event("RECOUNT",0,7,"Excel","Verified empty")
            result=journal.record(name,wh,[first,second,third])
            assert result["event_count"]==3 and result["balances"][0]["quantity"]=="0"
            retry=journal.record(name,wh,[first])
            assert retry["event_count"]==3 and retry["outcomes"][0]["replayed"]
            try:
                journal.record(name,wh,[event("ADD",5,0,"Manual"),event("DEDUCT",6,5,"Scanner")])
            except ValueError as exc:
                assert "negative" in str(exc)
            else:
                raise AssertionError("Invalid batch accepted")
            assert frappe.db.count(journal.DOCTYPE,{"reconciliation":name})==3
            changed={**first,"event":{**first["event"],"quantity":11}}
            try:
                journal.record(name,wh,[changed])
            except ValueError as exc:
                assert "reused" in str(exc)
            else:
                raise AssertionError("Changed replay accepted")
            assert frappe.db.count(journal.DOCTYPE,{"reconciliation":name})==3
            assert frappe.db.get_value("Stock Reconciliation",name,"docstatus")==0
    finally:
        frappe.db.rollback()
    assert (frappe.db.count(journal.DOCTYPE),frappe.db.count(registry.DOCTYPE))==before
    assert name and not frappe.db.exists("Stock Reconciliation",name)
    assert frappe.db.get_value("Stock Reconciliation",original.name,"docstatus")==0
    return {"journal_events":3,"sources":["Scanner","Manual","Excel"],"final_count":0,
            "retry_replayed":True,"changed_retry_blocked":True,"invalid_batch_atomic":True,
            "all_test_rows_rolled_back":True,"feature_enabled":False}
