"""Reject historical replay at actual submit and actual native worker startup."""
import frappe
from frappe.utils import get_datetime
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.tests.physical_count_queued_repost_acceptance import enqueue_repost
from qcmc_logic.physical_count_repost_guard_v2 import BLOCKER
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.physical_count_tracked_operational_v2 import read
from qcmc_logic.physical_count_baseline_v2 import _digest,_serialize

def snapshot(item,warehouse):
    sl=frappe.get_all("Stock Ledger Entry",filters={"item_code":item,"warehouse":warehouse},fields=["name","voucher_type","voucher_no","actual_qty","stock_value_difference","stock_value","valuation_rate","serial_and_batch_bundle","is_cancelled"],order_by="name")
    vouchers=sorted({r.voucher_no for r in sl})
    bundles=sorted({r.serial_and_batch_bundle for r in sl if r.serial_and_batch_bundle})
    gl=frappe.get_all("GL Entry",filters={"voucher_no":["in",vouchers]},fields=["name","voucher_no","account","debit","credit","is_cancelled"],order_by="name")
    entries=frappe.get_all("Serial and Batch Entry",filters={"parent":["in",bundles]},fields=["name","parent","batch_no","serial_no","qty","incoming_rate","stock_value_difference","is_cancelled"],order_by="name")
    return _digest(_serialize({"sl":sl,"gl":gl,"entries":entries,"valuation":valuation(item,warehouse),"location":read(item,warehouse)}))

def run(sites,checks,item,warehouse,company,closing_voucher,adjustment_time,manager,publication):
    with conn(sites):
        first=frappe.get_all("Stock Ledger Entry",filters={"item_code":item,"warehouse":warehouse,"is_cancelled":0},fields=["voucher_type","voucher_no","posting_date","posting_time","posting_datetime"],order_by="posting_datetime, creation",limit=1)[0]
        assert first.voucher_no!=closing_voucher
        assert get_datetime(first.posting_datetime)<get_datetime(str(adjustment_time.posting_date)+" "+str(adjustment_time.posting_time))
        original=snapshot(item,warehouse)
        safe={"doctype":"Repost Item Valuation","based_on":"Item and Warehouse","item_code":item,"warehouse":warehouse,"company":company,"posting_date":adjustment_time.posting_date,"posting_time":adjustment_time.posting_time}
        for data,label in (({**safe,"posting_date":first.posting_date,"posting_time":first.posting_time},"historical item warehouse native submission blocked"),({"doctype":"Repost Item Valuation","based_on":"Transaction","voucher_type":first.voucher_type,"voucher_no":first.voucher_no,"company":company,"posting_date":adjustment_time.posting_date,"posting_time":adjustment_time.posting_time},"historical transaction native submission blocked despite later header time")):
            frappe.db.savepoint("pcv2_repost_negative")
            try:
                d=frappe.get_doc(data);d.insert(ignore_permissions=True)
                try:d.submit()
                except frappe.ValidationError as exc:assert BLOCKER in str(exc),str(exc)
                else:raise AssertionError(label+" unexpectedly accepted")
            finally:frappe.db.rollback(save_point="pcv2_repost_negative")
            assert snapshot(item,warehouse)==original
            checks.append({"test":label,"verified":True})
        # Emulate an already submitted pre-guard job by changing only private
        # fixture metadata after a normal safe submission. No stock writes.
        stale=frappe.get_doc(safe);stale.insert(ignore_permissions=True);stale.submit()
        later=frappe.get_doc(safe);later.insert(ignore_permissions=True);later.submit()
        frappe.db.set_value(stale.doctype,stale.name,{"posting_date":first.posting_date,"posting_time":first.posting_time})
        stale_name,later_name=stale.name,later.name
        # Private copy only: never send notification emails from synthetic
        # failure tests; the isolated sites tree has no bundled email assets.
        assert frappe.conf.get("pcv2_disposable_acceptance")
        for name in frappe.get_all("Email Account",filters={"enable_outgoing":1},pluck="name"):
            frappe.db.set_value("Email Account",name,"enable_outgoing",0)
        frappe.db.commit()
    enqueue_repost(sites,stale_name,manager,expected_status="Failed")
    with conn(sites):
        assert snapshot(item,warehouse)==original
        assert frappe.db.get_value("Repost Item Valuation",later_name,"status")=="Queued","Blocked replay skipped valid queued job"
        v=valuation(item,warehouse);assert v["quantity"]==4 and v["stock_value"]==40
        assert read(item,warehouse)["publication"]==publication
        checks.append({"test":"legacy unsafe queued native worker fails before ledger or GL mutation; later queued job retained","verified":True})
    enqueue_repost(sites,later_name,manager)
    with conn(sites):
        v=valuation(item,warehouse);assert v["quantity"]==4 and v["stock_value"]==40
        assert read(item,warehouse)["publication"]==publication
        checks.append({"test":"later valid queued repost still completes after historical denial","verified":True})
