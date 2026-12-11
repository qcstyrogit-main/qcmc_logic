"""Two real local connections; native master uniqueness across warehouse scopes.
Only UUID-named test Serial No masters are written; no stock movement.
One synthetic master is committed to prove a waiting transaction cannot
claim it, then removed in a separate verified cleanup transaction.
"""
from threading import Thread,Event
from queue import Queue
from time import monotonic,sleep
from uuid import uuid4
import frappe
from qcmc_logic.physical_count_identity_claim_v2 import claim_new
from qcmc_logic.physical_count_reservation_v2 import _lock_warehouse

def run():
    site=frappe.local.site
    if site!="erp.qcstyro.local":raise RuntimeError("Local test only")
    from qcmc_logic.physical_count_reservation_v2 import _enabled
    if _enabled():raise RuntimeError("Feature must remain disabled")
    item=frappe.db.get_value("Item",{"has_serial_no":1,"has_batch_no":0,"disabled":0,"is_stock_item":1},"name")
    whs=frappe.get_all("Warehouse",filters={"is_group":0,"disabled":0},pluck="name",limit_page_length=2)
    assert item and len(whs)==2 and whs[0]!=whs[1]
    checks=[]
    for commit in (False,True):
        key="PCV2-CLAIM-"+uuid4().hex.upper()
        p={"item":item,"serial":key,"batch":""}
        held=Event();attempting=Event();release=Event();done=Event();results=Queue()
        def worker(first):
            try:
                frappe.init(site=site,sites_path="/home/qcmc_admin/frappe-bench/sites")
                frappe.connect();frappe.set_user("Administrator")
                frappe.db.sql("set session innodb_lock_wait_timeout=8")
                _lock_warehouse(whs[0 if first else 1])
                if first:
                    claim_new(p)
                    held.set()
                    if not release.wait(6):raise RuntimeError("Release signal timed out")
                    if commit:frappe.db.commit()
                    else:frappe.db.rollback()
                    results.put(("first","committed" if commit else "rolled back"))
                else:
                    if not held.wait(6):raise RuntimeError("First claim not held")
                    # Establish an ordinary-read snapshot before attempting insert.
                    visible=bool(frappe.db.exists("Serial No",key))
                    if visible:raise AssertionError("Uncommitted master visible")
                    attempting.set()
                    start=monotonic()
                    try:
                        claim_new(p)
                    except Exception as exc:
                        elapsed=monotonic()-start
                        frappe.db.rollback()
                        if not commit:raise
                        if not frappe.db.exists("Serial No",key):raise
                        error=type(exc).__name__
                        from qcmc_logic.physical_count_unknown_receipt_rehearsal_v2 import _absent
                        try:_absent(p)
                        except ValueError as retry_error:
                            if "unregistered" not in str(retry_error):raise
                        else:raise AssertionError("Fresh transaction accepted committed identity")
                        frappe.db.rollback()
                        results.put(("second","rejected",elapsed,error,"fresh transaction rejected"))
                    else:
                        elapsed=monotonic()-start
                        frappe.db.rollback()
                        if commit:raise AssertionError("Second claim succeeded against committed master")
                        results.put(("second","claimed after rollback",elapsed))
                    finally:done.set()
            except Exception as exc:
                results.put(("error",type(exc).__name__,str(exc)))
            finally:
                try:frappe.db.rollback()
                finally:frappe.destroy()
        a=Thread(target=worker,args=(True,));b=Thread(target=worker,args=(False,))
        try:
            a.start();b.start()
            assert attempting.wait(6),"Competing claim did not start"
            sleep(.5)
            assert not done.is_set(),"Competing claim did not wait for native key"
        finally:
            release.set();a.join(12);b.join(12)
            # Cleanup on separate current transaction, only exact test key.
            frappe.db.rollback()
            try:
                if frappe.db.exists("Serial No",key):
                    doc=frappe.get_doc("Serial No",key)
                    if doc.item_code!=item or doc.warehouse:raise RuntimeError("Unexpected test master ownership")
                    if frappe.db.exists("Serial and Batch Entry",{"serial_no":key}):raise RuntimeError("Unexpected test bundle reference")
                    frappe.delete_doc("Serial No",key)
                    frappe.db.commit()
                assert not frappe.db.exists("Serial No",key)
            finally:frappe.db.rollback()
        assert not a.is_alive() and not b.is_alive(),"Worker did not stop"
        outcomes=[results.get_nowait(),results.get_nowait()]
        assert not any(r[0]=="error" for r in outcomes),outcomes
        second=next(r for r in outcomes if r[0]=="second")
        assert second[2]>=.45,outcomes
        checks.append({"test":"cross_warehouse_committed_master_conflict" if commit else "cross_warehouse_rollback_releases_native_key","wait_seconds":round(second[2],3),"outcomes":outcomes})
    return {"passed":len(checks),"checks":checks,"synthetic_masters_removed":True,"stock_posted":False,"persistent_unknown_posting_enabled":False}
