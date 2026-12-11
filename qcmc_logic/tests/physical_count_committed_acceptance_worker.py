"""Commit/cancel only in a disposable private MariaDB copy."""
import os,sys,json
from uuid import uuid4
from time import sleep,monotonic
from threading import Thread,Event
from queue import Queue
from decimal import Decimal
from unittest.mock import patch
from contextlib import contextmanager,ExitStack
import frappe
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic import physical_count_tracked_excess_v2 as excess
from qcmc_logic import physical_count_tracked_persistent_v2 as persistent
from qcmc_logic import physical_count_tracked_publication_v2 as pub
from qcmc_logic import physical_count_tracked_operational_v2 as op
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.tests.physical_count_concurrent_receipt_v2_local_check import _receipt
from qcmc_logic.physical_count_identity_claim_v2 import claim_new
from qcmc_logic.api import physical_count_tracked_desk_v2 as desk

@contextmanager
def conn(sites,actor=None,enabled=False):
    frappe.init(site="erp.qcstyro.local",sites_path=sites,force=True)
    try:
        if not frappe.conf.get("pcv2_disposable_acceptance") or frappe.conf.db_name!="pcv2_acceptance" or not str(frappe.conf.db_socket).startswith(os.path.dirname(sites)+"/"):
            raise RuntimeError("Disposable database identity required")
        frappe.connect()
        if frappe.db.sql("select database()")[0][0]!="pcv2_acceptance":raise RuntimeError("Wrong database")
        frappe.set_user("Administrator")
        frappe.flags.mute_emails=True
        with ExitStack() as stack:
            if enabled:
                for mod in (registry,journal,reserved,persistent,desk):
                    stack.enter_context(patch.object(mod,"_enabled" if mod is registry else "enabled",return_value=True))
                stack.enter_context(patch.object(desk,"posting_enabled",return_value=True))
                # Role simulation only; same warehouse lock as real access.
                stack.enter_context(patch.object(journal,"_access",side_effect=lambda warehouse,role="Stock User":(registry._lock_warehouse(warehouse) or actor)))
            yield int(frappe.db.sql("select connection_id()")[0][0])
    finally:
        try:
            if getattr(frappe.local,"db",None):frappe.db.rollback()
        finally:frappe.destroy()

def run(sites):
    ids=[];checks=[]
    with conn(sites) as c:
        ids.append(c)
        ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
        source=frappe.get_doc("Item","EIEHB1BL50")
        wh=ref.set_warehouse;loc="B3GFAR2L1C10";uom=source.stock_uom
        cfg={"company":ref.company,
             "expense_account":frappe.db.get_value("Account",{"company":ref.company,"root_type":"Expense","is_group":0,"disabled":0},"name"),
             "cost_center":frappe.db.get_value("Cost Center",{"company":ref.company,"is_group":0,"disabled":0},"name")}
        assert cfg["expense_account"] and cfg["cost_center"]
        item="PCV2-COMMIT-"+uuid4().hex[:12].upper();batch=item+"-B1"
        counter="Administrator"
        manager=frappe.db.get_value("User",{"enabled":1,"name":["not in",[counter,"Guest"]]},"name")
        assert manager
        frappe.get_doc({"doctype":"Item","item_code":item,"item_name":item,"item_group":source.item_group,
            "stock_uom":uom,"custom_inventory_group":source.custom_inventory_group,"is_stock_item":1,
            "valuation_method":"FIFO","has_batch_no":1}).insert(ignore_permissions=True)
        claim_new({"item":item,"batch":batch,"serial":""})
        initial=_receipt(item,batch,"batch",wh,loc,cfg,uom)
        frappe.db.commit()
    sid=str(uuid4());aid=str(uuid4())
    with conn(sites,counter,True) as c:
        ids.append(c)
        assert valuation(item,wh)["stock_value"]==30
        opened=journal.open_capture(sid,item,wh,"committed-test-device",reserve_inventory=True)
        event={"event_id":str(uuid4()),"baseline_sha256":opened["baseline"]["sha256"],"item":item,"warehouse":wh,
            "location":loc,"batch":batch,"serial":"","uom":uom,"quantity":"4","expected_previous":"0","action":"ADD","reason":""}
        journal.sync_capture(sid,wh,[event]);journal.finalize_capture(sid,wh,[event["event_id"]],0)
        frappe.db.commit()
    with conn(sites,manager,True) as c:
        ids.append(c)
        assert frappe.db.get_value(reserved.DOCTYPE,sid,"reservation_state")=="Active"
        r=review.review(sid,wh);digest=r["plan_digest"]
        review.decide(sid,wh,str(uuid4()),digest,"Reviewed","Synthetic committed excess")
        excess.approve(sid,wh,aid,digest,batch,10,"Verified synthetic rate",cfg["expense_account"],cfg["cost_center"])
        frappe.db.commit()
    def compete(operation,doctype,expected):
        held,attempting,release,done=Event(),Event(),Event(),Event()
        results=Queue()
        # Both workers act as the same independent manager. Patch only once,
        # outside threads; Frappe DB connections remain thread-local.
        with ExitStack() as stack:
            for mod in (registry,journal,reserved,persistent,desk):
                stack.enter_context(patch.object(mod,"_enabled" if mod is registry else "enabled",return_value=True))
            stack.enter_context(patch.object(desk,"posting_enabled",return_value=True))
            stack.enter_context(patch.object(journal,"_access",side_effect=lambda warehouse,role="Stock User":(registry._lock_warehouse(warehouse) or manager)))
            def worker(first):
                try:
                    with conn(sites) as c:
                        frappe.db.sql("set session innodb_lock_wait_timeout=12")
                        if first:
                            result=operation()
                            assert result["state"]==expected and not result["replayed"]
                            held.set()
                            if not release.wait(10):raise RuntimeError("Release timeout")
                            frappe.db.commit()
                            results.put({"first":True,"id":c,"result":result})
                        else:
                            if not held.wait(10):raise RuntimeError("First transaction not held")
                            assert not frappe.db.exists(doctype,sid),"Uncommitted terminal audit visible"
                            attempting.set();start=monotonic()
                            try:
                                result=operation()
                            except (ValueError,frappe.QueryDeadlockError) as exc:
                                if not isinstance(exc,frappe.QueryDeadlockError) and "retry in a fresh transaction" not in str(exc):raise
                                # Do not retry within the stale snapshot.
                                frappe.db.rollback()
                                results.put({"first":False,"id":c,"outcome":"Rejected stale snapshot","error":type(exc).__name__,"message":str(exc),"wait":round(monotonic()-start,3)})
                            else:
                                assert result["state"]==expected and result["replayed"],result
                                frappe.db.rollback()
                                results.put({"first":False,"id":c,"outcome":"Idempotent","wait":round(monotonic()-start,3)})
                except Exception as exc:
                    results.put({"first":first,"error":type(exc).__name__,"message":str(exc)})
                    held.set()
                finally:
                    if not first:done.set()
            threads=[Thread(target=worker,args=(True,)),Thread(target=worker,args=(False,))]
            try:
                for t in threads:t.start()
                assert attempting.wait(12),"Concurrent request did not start"
                sleep(.5)
                assert not done.is_set(),"Concurrent request did not wait"
            finally:
                release.set()
                for t in threads:t.join(20)
            assert all(not t.is_alive() for t in threads),"Worker did not stop"
        pair=[results.get_nowait(),results.get_nowait()]
        assert all("id" in x for x in pair),pair
        first=next(x for x in pair if x["first"]);second=next(x for x in pair if not x["first"])
        assert second["wait"]>=.45,pair
        ids.extend(x["id"] for x in pair)
        return first["result"],second
    sleep(1.1)
    closed,close_race=compete(lambda:desk.close(sid,wh,"receipt",digest,aid,confirm=True),pub.PUBLICATION,"Closed")
    sha=closed["publication_sha256"]
    assert closed["state"]=="Closed" and closed["reservation_released"] and len(closed["native_vouchers"])==1
    voucher=closed["native_vouchers"][0]["voucher"];allocation=closed["native_vouchers"][0]["allocation"]
    def check_balance(q,value,state):
        v=valuation(item,wh)
        assert v["quantity"]==q and v["stock_value"]==value,v
        view=op.read(item,wh)
        assert op.locations(view,batch)=={loc:q}
        assert pub.read(sid)["state"]==state
        assert frappe.db.get_value(reserved.DOCTYPE,sid,"reservation_state")=="Released"
        from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity,_get_physical_location_balances
        from qcmc_logic.overrides.pick_list import get_location_balances
        from qcmc_logic.warehouse_capacity import get_physical_quantities
        from qcmc_logic.api.location_transfer import _source_balance
        assert _current_inventory_quantity(item,wh,loc,batch)==q
        assert {r.location:r.available_qty for r in get_location_balances(item,wh,batch)}=={loc:q}
        assert {l:n for (i,l,u),n in get_physical_quantities(wh).items() if i==item}=={loc:q}
        assert {r.location:r.quantity for r in _get_physical_location_balances(wh) if r.item_code==item}=={loc:q}
        assert _source_balance(frappe.get_doc("Item",item),wh,frappe.get_doc("Storage Location",loc),batch)==q
    with conn(sites,manager,True) as c:
        ids.append(c);check_balance(4,40,"Published")
        assert frappe.db.get_value("Stock Entry",voucher,"docstatus")==1
        assert frappe.db.get_value("Storage Allocation",allocation,"docstatus")==1
        assert persistent.close_excess_local(sid,wh,aid,digest)["replayed"]
        assert desk.detail(sid,wh)["can_cancel"]
        checks.append("independently_committed_close_and_five_readers")
        frappe.db.rollback()
    with conn(sites,manager,True) as c:
        ids.append(c)
        try:persistent.cancel_local(sid,wh,sha,"Injected committed cancellation failure",fail_after_reverse=True)
        except RuntimeError as exc:
            assert "Injected persistent" in str(exc)
        else:raise AssertionError("Injected cancellation accepted")
        frappe.db.rollback()
    with conn(sites,manager,True) as c:
        ids.append(c);check_balance(4,40,"Published")
        assert not frappe.db.exists(pub.RESTORATION,sid)
        frappe.db.rollback()
    # A reader can establish a repeatable-read snapshot BEFORE another
    # transaction restores the publication. It must not use the obsolete
    # publication cutoff even after acquiring the warehouse mutex.
    snapshot_ready,restored=Event(),Event()
    reader_outcome=Queue()
    def stale_reader():
        try:
            with conn(sites) as c:
                assert not frappe.db.exists(pub.RESTORATION,sid)
                snapshot_ready.set()
                assert restored.wait(25),"Restoration barrier timed out"
                try:op.generation_chain(item,wh)
                except (ValueError,frappe.QueryDeadlockError) as exc:
                    assert "retry in a fresh transaction" in str(exc) or isinstance(exc,frappe.QueryDeadlockError) and "1020" in str(exc),str(exc)
                    frappe.db.rollback()
                    reader_outcome.put({"connection":c,"outcome":"Rejected stale restoration snapshot","error":type(exc).__name__})
                else:raise AssertionError("Stale reader did not reject newly committed restoration")
        except BaseException as exc:
            reader_outcome.put({"error":type(exc).__name__,"message":str(exc)})
            snapshot_ready.set()
    observer=Thread(target=stale_reader)
    observer.start()
    try:
        assert snapshot_ready.wait(8)
        cancelled,cancel_race=compete(lambda:desk.cancel(sid,wh,sha,"Synthetic committed cancellation",confirm=True),pub.RESTORATION,"Cancelled")
        assert cancelled["state"]=="Cancelled"
    finally:
        restored.set();observer.join(15)
    assert not observer.is_alive()
    stale=reader_outcome.get_nowait()
    assert stale.get("outcome")=="Rejected stale restoration snapshot",stale
    ids.append(stale["connection"])
    checks.append("concurrent_stale_restoration_snapshot_rejected")
    with conn(sites,manager,True) as c:
        ids.append(c);check_balance(3,30,"Restored")
        assert frappe.db.get_value("Stock Entry",voucher,"docstatus")==2
        assert frappe.db.get_value("Storage Allocation",allocation,"docstatus")==2
        assert persistent.cancel_local(sid,wh,sha,"Synthetic committed cancellation")["replayed"]
        rows=frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":voucher,"is_cancelled":0},fields=["account","cost_center","debit","credit"])
        from collections import defaultdict
        totals=defaultdict(Decimal)
        for r in rows:totals[(r.account,r.cost_center)]+=Decimal(str(r.debit or 0))-Decimal(str(r.credit or 0))
        assert all(abs(x)<=Decimal("0.01") for x in totals.values()),totals
        checks.extend(["failed_cancellation_preserves_committed_close","independently_committed_cancellation_and_five_readers","exact_retries_and_financial_restoration","concurrent_exact_close_requests","concurrent_exact_cancel_requests"])
        assert len(ids)==len(set(ids)),ids
    return {"passed":len(checks),"checks":checks,"independent_connections":ids,"before":{"qty":3,"value":30},"closed":{"qty":4,"value":40},"cancelled":{"qty":3,"value":30},"fixture":item,"concurrent_close":close_race,"concurrent_cancel":cancel_race,"source_database_modified":False}

if __name__=="__main__":
    sites=sys.argv[1]
    result=run(sites)
    from qcmc_logic.tests.physical_count_committed_acceptance_extended import run as extended
    result["extended"]=extended(sites,conn)
    print(json.dumps(result,default=str))