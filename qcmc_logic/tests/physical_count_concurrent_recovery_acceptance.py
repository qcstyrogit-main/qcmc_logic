"""Concurrent real-role recovery in disposable DB; no simulated permissions."""
from threading import Thread,Event
from queue import Queue
from time import monotonic,sleep
import frappe
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic import physical_count_lost_device_v2 as lost

def compete(sites,scope,request,manager,contender):
    held,attempted,release,done=Event(),Event(),Event(),Event()
    outcomes=Queue()
    def first():
        try:
            with conn(sites) as cid:
                frappe.set_user(manager)
                r=lost.release(**request)
                assert not r["replayed"]
                held.set()
                if not release.wait(8):raise RuntimeError("Recovery barrier timed out")
                frappe.db.commit()
                outcomes.put(("first",cid,r["audit_sha256"]))
        except BaseException as exc:outcomes.put(("first-error",type(exc).__name__,str(exc)));held.set()
    def second():
        try:
            if not held.wait(8):raise RuntimeError("First recovery missing")
            with conn(sites) as cid:
                frappe.set_user(contender)
                assert not frappe.db.exists(lost.DOCTYPE,scope["session_id"]),"Uncommitted audit visible"
                attempted.set();started=monotonic()
                try:
                    r=lost.release(**request)
                    assert contender==manager and r["replayed"],"Duplicate or different-manager recovery accepted"
                    frappe.db.commit();outcomes.put(("replay",cid,r["audit_sha256"],monotonic()-started))
                except (frappe.QueryDeadlockError,ValueError,frappe.db.InternalError) as exc:
                    frappe.db.rollback()
                    # A stale repeatable-read snapshot may fail closed. Fresh
                    # requests must see the one actual committed recovery.
                    if not any(x in str(exc) for x in ("Conflicting lost device recovery retry","Lost device recovery release mismatch","retry","1020","1213","1205","Deadlock")) and not isinstance(exc,frappe.QueryDeadlockError):
                        raise
                    outcomes.put(("rejected",cid,type(exc).__name__,monotonic()-started))
        except BaseException as exc:outcomes.put(("second-error",type(exc).__name__,str(exc)))
        finally:done.set()
    a,b=Thread(target=first),Thread(target=second)
    a.start();b.start()
    try:
        assert held.wait(8) and attempted.wait(8),"Concurrent recovery did not reach barrier"
        sleep(.4);assert not done.is_set(),"Contender did not wait for original device/warehouse lock"
    finally:release.set();a.join(12);b.join(12)
    assert not a.is_alive() and not b.is_alive()
    results=[outcomes.get_nowait(),outcomes.get_nowait()]
    results.sort(key=lambda x:x[0])
    one=next((x for x in results if x[0]=="first"),None)
    other=next((x for x in results if x[0] in ("replay","rejected")),None)
    assert one and other and one[1]!=other[1],results
    if other[0]=="replay":assert other[2]==one[2]
    with conn(sites):
        assert frappe.db.count(lost.DOCTYPE,{"capture_session":scope["session_id"]})==1
        frappe.set_user(manager)
        r=lost.release(**request);assert r["replayed"] and r["audit_sha256"]==one[2]
    if contender!=manager:
        with conn(sites):
            frappe.set_user(contender)
            try:lost.release(**request)
            except ValueError as exc:assert "Conflicting lost device recovery retry" in str(exc)
            else:raise AssertionError("Different manager recovery replay accepted")
    return {"state":"Abandoned","audit_sha256":one[2],"contender_outcome":other[0],"wait_seconds":round(other[3],3)}
