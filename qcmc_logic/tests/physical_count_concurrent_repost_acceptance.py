"""Actual concurrent native repost submission and persistent tracked actions.

Run only against private clone. First operation retains transaction locks
until the second attempts the competing action. Fresh retries distinguish
a genuine policy denial from a native stale-snapshot/deadlock rejection.
"""
from threading import Thread,Event
from queue import Queue
from time import sleep,monotonic
import frappe
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.physical_count_repost_guard_v2 import BLOCKER
from qcmc_logic import physical_count_tracked_publication_v2 as pub
from qcmc_logic.api import physical_count_tracked_desk_v2 as desk

def race(sites,first_actor,first,second_actor,second,expected):
    held,attempted,released,done=Event(),Event(),Event(),Event()
    results=Queue()
    def a():
        try:
            with conn(sites) as cid:
                frappe.set_user(first_actor)
                result=first()
                held.set()
                assert released.wait(10),"Private transaction release timeout"
                frappe.db.commit()
                results.put(("first",cid,result))
        except BaseException as exc:results.put(("first-error",type(exc).__name__,str(exc)));held.set()
    def b():
        try:
            assert held.wait(10)
            with conn(sites) as cid:
                frappe.set_user(second_actor)
                attempted.set();start=monotonic()
                try:second()
                except (ValueError,frappe.ValidationError,frappe.QueryDeadlockError) as exc:
                    assert expected in str(exc) or isinstance(exc,frappe.QueryDeadlockError),str(exc)
                    frappe.db.rollback()
                    results.put(("second",cid,round(monotonic()-start,3),type(exc).__name__))
                else:raise AssertionError("Competing transaction unexpectedly succeeded")
        except BaseException as exc:results.put(("second-error",type(exc).__name__,str(exc)))
        finally:done.set()
    t,u=Thread(target=a),Thread(target=b)
    t.start();u.start()
    try:
        assert held.wait(10) and attempted.wait(10),"Private race barrier not reached"
        sleep(.4);assert not done.is_set(),("Competing operation did not wait",list(results.queue))
    finally:released.set();t.join(15);u.join(15)
    assert not t.is_alive() and not u.is_alive()
    pair=[results.get_nowait(),results.get_nowait()]
    one=next((x for x in pair if x[0]=="first"),None)
    two=next((x for x in pair if x[0]=="second"),None)
    assert one and two and one[1]!=two[1] and two[2]>=.35,pair
    # Retry with fresh transaction; an explicit policy denial is mandatory.
    with conn(sites):
        frappe.set_user(second_actor)
        try:second()
        except (ValueError,frappe.ValidationError) as exc:assert expected in str(exc),str(exc)
        else:raise AssertionError("Fresh competing transaction unexpectedly succeeded")
    return one[2],{"wait_seconds":two[2],"competing_outcome":two[3],"fresh_policy_denial":True}

def draft(sites,item,warehouse,company,posting_date,posting_time):
    with conn(sites):
        d=frappe.get_doc({"doctype":"Repost Item Valuation","based_on":"Item and Warehouse","item_code":item,"warehouse":warehouse,"company":company,"posting_date":posting_date,"posting_time":posting_time})
        d.insert(ignore_permissions=True);frappe.db.commit()
        return d.name

def submit(name):
    d=frappe.get_doc("Repost Item Valuation",name);d.submit()
    return d.name

def submit_before_close(sites,name,manager,request):
    return race(sites,"Administrator",lambda:submit(name),manager,lambda:desk.close(**request),"Outstanding native valuation repost prevents tracked closing")[1]

def close_before_submit(sites,name,manager,request):
    return race(sites,manager,lambda:desk.close(**request),"Administrator",lambda:submit(name),BLOCKER)

def submit_before_cancel(sites,name,manager,request):
    return race(sites,"Administrator",lambda:submit(name),manager,lambda:desk.cancel(**request),"Outstanding native valuation repost prevents tracked cancellation")[1]

def cancel_before_submit(sites,name,manager,request):
    return race(sites,manager,lambda:desk.cancel(**request),"Administrator",lambda:submit(name),BLOCKER)
