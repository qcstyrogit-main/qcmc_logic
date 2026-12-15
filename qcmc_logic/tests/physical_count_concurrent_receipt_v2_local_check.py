"""Two independent real DB connections, synthetic local native receipts.
Commit only isolated test item masters and deliberately retained identity claims.
All stock, allocation and GL writes are rolled back; test masters are deleted.
"""
from threading import Thread,Event
from queue import Queue
from time import monotonic,sleep
from uuid import uuid4
from decimal import Decimal
import frappe
from frappe.utils import nowdate,nowtime,now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic.physical_count_identity_claim_v2 import claim_new
from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _verify_gl

def _receipt(item,identity,kind,wh,loc,ref,uom):
    q=1 if kind=="serial" else 3
    d=frappe.new_doc("Stock Entry")
    d.company,d.purpose,d.stock_entry_type=ref["company"],"Material Receipt","Material Receipt"
    d.posting_date,d.posting_time=nowdate(),nowtime()
    d.apply_putaway_rule=0
    if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
    if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
    d.append("items",{"item_code":item,"qty":q,"uom":uom,"stock_uom":uom,"conversion_factor":1,
        "t_warehouse":wh,"basic_rate":10,"set_basic_rate_manually":1,
        "expense_account":ref["expense_account"],"cost_center":ref["cost_center"],"use_serial_batch_fields":1,
        "batch_no":identity if kind=="batch" else "","serial_no":identity if kind=="serial" else ""})
    d.insert(ignore_permissions=True);d.submit()
    a=frappe.new_doc("Storage Allocation")
    a.company,a.warehouse,a.status=ref["company"],wh,"Completed"
    a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
    a.append("items",{"item_code":item,"uom":uom,"qty":q,"putaway_qty":q,"remaining_qty":0})
    a.append("locations",{"item_code":item,"warehouse":wh,"source_doctype":"Stock Entry","source_document":d.name,
        "source_row":d.items[0].name,"stock_uom":uom,"actual_location":loc,"actual_qty":q,
        "original_qty":q,"suggested_qty":q,"suggested_location":loc,"status":"VERIFIED","allocation_id":str(uuid4())})
    a.insert(ignore_permissions=True);a.submit()
    state=ownership(item,wh)
    expected={"batch":identity if kind=="batch" else "","serial":identity if kind=="serial" else "","location":loc,"quantity":q}
    assert state["warehouse_qty"]==q and state["identity_balances"]==[expected],state
    v=valuation(item,wh)
    assert v["quantity"]==q and v["stock_value"]==q*10,v
    _verify_gl(d,Decimal(q*10))
    return {"voucher":d.name,"allocation":a.name,"qty":q,"value":q*10}

def _reserve(sid,item,wh,index):
    from unittest.mock import patch
    from qcmc_logic import physical_count_tracked_journal_v2 as journal
    from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
    from qcmc_logic import physical_count_movement_guard_v2 as guard
    with patch.object(registry,"_enabled",return_value=True),patch.object(journal,"enabled",return_value=True),patch.object(reserved,"enabled",return_value=True):
        # Exercise actual reservation and warehouse mutex; only feature gates
        # and test counter access are supplied in this isolated process.
        with patch.object(journal,"_access",side_effect=lambda warehouse,role="Stock User":(registry._lock_warehouse(warehouse) or frappe.session.user)):
            result=journal.open_capture(sid,item,wh,"concurrency-device-"+str(index),reserve_inventory=True)
            assert result["reservation_state"]=="Active"
            assert journal.open_capture(sid,item,wh,"concurrency-device-"+str(index),reserve_inventory=True)["session_id"]==sid
            try:journal.open_capture(str(uuid4()),item,wh,"overlap",reserve_inventory=True)
            except ValueError as exc:
                if "open diagnostic" not in str(exc) and "reserved" not in str(exc):raise
            else:raise AssertionError("Overlapping reservation accepted")
        try:guard.enforce_touches({(wh,item,None)})
        except frappe.ValidationError as exc:
            if "reserved by Physical Count" not in str(exc):raise
        else:raise AssertionError("Reserved item movement allowed")
        assert registry.movement_conflicts(wh,item)==["Tracked:"+sid]

def run():
    site=frappe.local.site
    if site!="erp.qcstyro.local" or registry._enabled():raise RuntimeError("Local disabled feature only")
    ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    source=frappe.get_doc("Item","EIEHB1BL50")
    cfg={k:ref.get(k) for k in ("company","expense_account","cost_center")}
    uom=source.stock_uom
    wh0=ref.set_warehouse
    loc0="B3GFAR2L1C10"
    assert frappe.db.exists("Storage Location",{"name":loc0,"custom_warehouse":wh0,"is_group":0,"disabled":0})
    other=None
    for wh in frappe.get_all("Warehouse",filters={"company":ref.company,"is_group":0,"disabled":0,"name":["!=",wh0]},pluck="name",limit_page_length=0):
        loc=frappe.db.get_value("Storage Location",{"custom_warehouse":wh,"is_group":0,"disabled":0},"name")
        if loc:other=(wh,loc);break
    assert other,"Second same-company warehouse with location required"
    targets=[(wh0,loc0),other]
    checks=[]
    for kind,commit_claim,same_scope in (("serial",False,False),("batch",False,False),("serial",True,False),("batch",True,False),("serial",False,True)):
        item="PCV2-CONCUR-"+kind.upper()+"-"+uuid4().hex[:12].upper()
        identity=item+"-IDENTITY"
        dt="Serial No" if kind=="serial" else "Batch"
        claim={"item":item,"serial":identity if kind=="serial" else "","batch":identity if kind=="batch" else ""}
        held,attempting,release,done=Event(),Event(),Event(),Event()
        outcomes=Queue()
        threads=[]
        session_ids=[str(uuid4()),str(uuid4())]
        try:
            frappe.get_doc({"doctype":"Item","item_code":item,"item_name":item,"item_group":source.item_group,
                "stock_uom":uom,"custom_inventory_group":source.custom_inventory_group,"is_stock_item":1,
                "valuation_method":"FIFO","has_serial_no":int(kind=="serial"),"has_batch_no":int(kind=="batch")}).insert(ignore_permissions=True)
            frappe.db.commit()
            def worker(index):
                try:
                    frappe.init(site=site,sites_path="/home/qcmc_admin/frappe-bench/sites")
                    frappe.connect();frappe.set_user("Administrator")
                    frappe.db.sql("set session innodb_lock_wait_timeout=12")
                    conn=frappe.db.sql("select connection_id()")[0][0]
                    wh,loc=targets[0 if same_scope else index]
                    if same_scope and index==1:
                        if not held.wait(10):raise RuntimeError("First reservation not held")
                        assert not frappe.db.exists(dt,identity),"Uncommitted identity visible"
                        attempting.set()
                        start=monotonic()
                        registry._lock_warehouse(wh)
                        waited=monotonic()-start
                        claim_new(claim)
                        result=_receipt(item,identity,kind,wh,loc,cfg,uom)
                        _reserve(session_ids[index],item,wh,index)
                        frappe.db.rollback()
                        outcomes.put({"worker":index,"connection":conn,"result":result,"wait_seconds":round(waited,3),"rolled_back":True,"reservation_recreated":True})
                        return
                    registry._lock_warehouse(wh)
                    if index==0:
                        claim_new(claim)
                        frappe.db.savepoint("pcv2_native_receipt")
                        result=_receipt(item,identity,kind,wh,loc,cfg,uom)
                        if same_scope:_reserve(session_ids[index],item,wh,index)
                        held.set()
                        if not release.wait(10):raise RuntimeError("Release timeout")
                        if commit_claim:
                            frappe.db.rollback(save_point="pcv2_native_receipt")
                            assert not frappe.db.exists("Stock Ledger Entry",{"item_code":item})
                            frappe.db.commit()
                        else:
                            frappe.db.rollback()
                        outcomes.put({"worker":index,"connection":conn,"result":result,"rolled_back":True,"master_committed":commit_claim})
                    else:
                        if not held.wait(10):raise RuntimeError("First receipt not held")
                        assert not frappe.db.exists(dt,identity),"Uncommitted identity visible"
                        assert not frappe.db.exists("Stock Ledger Entry",{"item_code":item}),"Uncommitted receipt visible"
                        attempting.set();start=monotonic()
                        try:
                            claim_new(claim)
                        except Exception as exc:
                            waited=monotonic()-start
                            frappe.db.rollback()
                            if not commit_claim:raise
                            if not frappe.db.exists(dt,identity):raise
                            from qcmc_logic.physical_count_unknown_receipt_rehearsal_v2 import _absent
                            try:_absent(claim)
                            except ValueError as err:
                                if "unregistered" not in str(err):raise
                            else:raise AssertionError("Committed identity accepted on fresh attempt")
                            assert not frappe.db.exists("Stock Ledger Entry",{"item_code":item})
                            frappe.db.rollback()
                            outcomes.put({"worker":index,"connection":conn,"outcome":"Rejected committed identity","error_type":type(exc).__name__,"wait_seconds":round(waited,3),"rolled_back":True})
                        else:
                            waited=monotonic()-start
                            if commit_claim:raise AssertionError("Duplicate committed identity accepted")
                            result=_receipt(item,identity,kind,wh,loc,cfg,uom)
                            frappe.db.rollback()
                            outcomes.put({"worker":index,"connection":conn,"result":result,"wait_seconds":round(waited,3),"rolled_back":True})
                except Exception as exc:
                    outcomes.put({"worker":index,"error":type(exc).__name__,"message":str(exc)})
                    held.set()
                finally:
                    if index==1:done.set()
                    try:frappe.db.rollback()
                    finally:frappe.destroy()
            threads=[Thread(target=worker,args=(i,)) for i in (0,1)]
            threads[0].start();threads[1].start()
            assert attempting.wait(12),"Competing receipt did not reach claim"
            sleep(.5)
            assert not done.is_set(),"Competing receipt did not wait"
            release.set()
            for t in threads:t.join(20)
            assert all(not t.is_alive() for t in threads),"Receipt worker did not stop"
            results=[outcomes.get_nowait(),outcomes.get_nowait()]
            assert not any("error" in r for r in results),results
            assert len({r["connection"] for r in results})==2
            second=next(r for r in results if r["worker"]==1)
            assert second["wait_seconds"]>=.45,results
            frappe.db.rollback()
            assert bool(frappe.db.exists(dt,identity))==commit_claim
            assert not frappe.db.exists("Stock Ledger Entry",{"item_code":item})
            for r in results:
                if "result" not in r:continue
                v=r["result"]["voucher"];a=r["result"]["allocation"]
                assert not frappe.db.exists("Stock Entry",v) and not frappe.db.exists("Storage Allocation",a)
                assert not frappe.db.exists("GL Entry",{"voucher_type":"Stock Entry","voucher_no":v})
            from qcmc_logic import physical_count_tracked_journal_v2 as journal
            from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
            for sid in session_ids:
                assert not frappe.db.exists(journal.SESSION,sid) and not frappe.db.exists(reserved.DOCTYPE,sid)
            checks.append({"kind":kind,"committed_identity_conflict":commit_claim,"same_scope_reservation":same_scope,"results":results,"rollback_verified":True})
        finally:
            release.set()
            for t in threads:
                if t.is_alive():t.join(25)
            if any(t.is_alive() for t in threads):raise RuntimeError("Worker still active; fixture retained for review: "+item)
            frappe.db.rollback()
            if frappe.db.exists("Item",item):
                if frappe.db.exists("Stock Ledger Entry",{"item_code":item}):
                    raise RuntimeError("Unexpected persisted fixture ledger; retained: "+item)
                if frappe.db.exists(dt,identity):
                    doc=frappe.get_doc(dt,identity)
                    field="serial_no" if kind=="serial" else "batch_no"
                    if not commit_claim or (doc.item_code if kind=="serial" else doc.item)!=item or (kind=="serial" and doc.warehouse) or frappe.db.exists("Serial and Batch Entry",{field:identity}):
                        raise RuntimeError("Unexpected persisted fixture identity evidence; retained: "+item)
                    frappe.delete_doc(dt,identity)
                frappe.delete_doc("Item",item)
                frappe.db.commit()
            assert not frappe.db.exists("Item",item) and not frappe.db.exists(dt,identity)
            frappe.db.rollback()
    return {"passed":len(checks),"checks":checks,"independent_connections":True,"synthetic_item_masters_removed":True,"stock_committed":False,"feature_enabled":False}