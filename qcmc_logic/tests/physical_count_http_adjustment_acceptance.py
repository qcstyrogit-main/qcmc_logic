"""Real HTTP shortage, location transfer, and three-leg mixed adjustment."""
from uuid import uuid4
from time import sleep
from decimal import Decimal
import frappe
from frappe.utils import nowdate,nowtime,now_datetime
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.tests.physical_count_concurrent_receipt_v2_local_check import _receipt
from qcmc_logic.physical_count_identity_claim_v2 import claim_new
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
from qcmc_logic.physical_count_tracked_mixed_v2 import _cancelled
from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _verify_gl
from qcmc_logic import physical_count_tracked_publication_v2 as pub

def second_receipt(item,batch,wh,loc,cfg,uom):
    d=frappe.new_doc("Stock Entry")
    d.company,d.purpose,d.stock_entry_type=cfg["company"],"Material Receipt","Material Receipt"
    d.posting_date,d.posting_time=nowdate(),nowtime();d.apply_putaway_rule=0
    if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
    if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
    d.append("items",{"item_code":item,"qty":2,"uom":uom,"stock_uom":uom,"conversion_factor":1,"t_warehouse":wh,
        "basic_rate":20,"basic_amount":40,"set_basic_rate_manually":1,"expense_account":cfg["expense_account"],"cost_center":cfg["cost_center"],"use_serial_batch_fields":1,"batch_no":batch})
    d.insert(ignore_permissions=True);d.submit()
    a=frappe.new_doc("Storage Allocation")
    a.company,a.warehouse,a.status=cfg["company"],wh,"Completed"
    a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
    a.append("items",{"item_code":item,"uom":uom,"qty":2,"putaway_qty":2,"remaining_qty":0})
    a.append("locations",{"item_code":item,"warehouse":wh,"source_doctype":"Stock Entry","source_document":d.name,
        "source_row":d.items[0].name,"stock_uom":uom,"actual_location":loc,"actual_qty":2,"original_qty":2,"suggested_qty":2,"suggested_location":loc,"status":"VERIFIED","allocation_id":str(uuid4())})
    a.insert(ignore_permissions=True);a.submit()
    _verify_gl(d,Decimal(40))

def run(sites,call,checks,users,creds,wh,loc,uom,cfg,source_item):
    S="physical_count_tracked_scanner_v2.";D="physical_count_tracked_desk_v2.";R="physical_count_tracked_review_v2."
    loc2="B3GFAR2L1C11";fixtures=[];results=[]
    with conn(sites):
        # Use an active, unlinked employee in the disposable copy only.
        employee=frappe.db.get_value("Employee",{"status":"Active","company":cfg["company"],"user_id":["is","not set"]},"name")
        assert employee,"Unlinked employee fixture required"
        frappe.db.set_value("Employee",employee,"user_id",users["manager"])
        frappe.db.commit()
    for route in ("shortage","redistribution","mixed"):
        item="PCV2-COMMIT-"+uuid4().hex[:12].upper();fixtures.append(item);b1=item+"-B1";b2=item+"-B2"
        original={(b1,loc):3};desired={(b1,loc):2} if route=="shortage" else {(b1,loc):1,(b1,loc2):2}
        before_value=30;closed_value=20 if route=="shortage" else 30
        with conn(sites):
            src=frappe.get_doc("Item",source_item)
            frappe.get_doc({"doctype":"Item","item_code":item,"item_name":item,"item_group":src.item_group,"stock_uom":uom,
                "custom_inventory_group":src.custom_inventory_group,"is_stock_item":1,"valuation_method":"FIFO","has_batch_no":1}).insert(ignore_permissions=True)
            claim_new({"item":item,"batch":b1,"serial":""})
            _receipt(item,b1,"batch",wh,loc,cfg,uom)
            if route=="mixed":
                sleep(1.1);claim_new({"item":item,"batch":b2,"serial":""})
                second_receipt(item,b2,wh,loc,cfg,uom)
                original[(b2,loc)]=2;desired={(b1,loc):1,(b1,loc2):1,(b2,loc):3}
                before_value=70;closed_value=80
            v=valuation(item,wh);assert v["quantity"]==sum(original.values()) and v["stock_value"]==before_value
            frappe.db.commit()
        scope={"session_id":str(uuid4()),"warehouse":wh}
        opened=call(route+" open",S+"open_reserved_count",{**scope,"item":item,"device_id":"http-counter"},mobile="counter")
        events=[{"event_id":str(uuid4()),"baseline_sha256":opened["baseline"]["sha256"],"item":item,"warehouse":wh,"location":l,
                 "batch":b,"serial":"","uom":uom,"quantity":str(q),"expected_previous":"0","action":"ADD","reason":""} for (b,l),q in desired.items()]
        call(route+" sync",S+"sync",{**scope,"entries":events},mobile="counter")
        call(route+" finalize",S+"finalize",{**scope,"manifest":[e["event_id"] for e in events],"pending":0},mobile="counter")
        d=call(route+" review",D+"detail",scope,user="manager");assert d["route"]==route
        digest=d["review"]["plan_digest"];aid=str(uuid4())
        call(route+" independent decision",R+"decide",{**scope,"record_id":str(uuid4()),"expected_digest":digest,"decision":"Reviewed","reason":"Synthetic authenticated adjustment"},user="manager")
        if route=="mixed":
            a={**scope,"record_id":aid,"expected_digest":digest,"expense_account":cfg["expense_account"],"cost_center":cfg["cost_center"],"reason":"Reviewed mixed adjustment","rates":{b2:20}}
            call("mixed incorrect rate denied",D+"approve_mixed",{**a,"rates":{b2:10}},user="manager",deny=True)
            call("mixed exact approval",D+"approve_mixed",a,user="manager")
        close={**scope,"route":route,"expected_digest":digest,"approval_id":aid,"expense_account":cfg["expense_account"],"cost_center":cfg["cost_center"],"confirm":True}
        d=call(route+" close preview",D+"detail",scope,user="manager")
        if route=="redistribution" and not d["can_close"]:
            assert "Native document creation and submission permission required" in d["blockers"],d["blockers"]
            call("redistribution missing native permission denied",D+"close",close,user="manager",deny=True,expected=["PermissionError"])
            with conn(sites):
                roles=sorted({p.role for p in frappe.get_meta("Location Transfer").permissions if p.create and p.submit and p.cancel and p.permlevel==0 and p.role not in ("Administrator","All","Guest","Stock Manager","Stock User")},key=lambda r:(r=="System Manager",r))
                if roles:
                    frappe.get_doc("User",users["manager"]).add_roles(roles[0])
                else:
                    # Explicit test-only least privilege on the private copy.
                    # No production role or permission change.
                    role="PCV2 Disposable Transfer Operator"
                    frappe.get_doc({"doctype":"Role","role_name":role}).insert(ignore_permissions=True)
                    frappe.get_doc({"doctype":"Custom DocPerm","parent":"Location Transfer","parenttype":"DocType","parentfield":"permissions","role":role,"permlevel":0,"read":1,"write":1,"create":1,"submit":1,"cancel":1}).insert(ignore_permissions=True)
                    frappe.clear_cache(doctype="Location Transfer")
                    frappe.get_doc("User",users["manager"]).add_roles(role)
                import secrets
                from frappe.utils.password import set_encrypted_password
                key=secrets.token_hex(12);secret=secrets.token_hex(24)
                frappe.db.set_value("User",users["manager"],"api_key",key)
                set_encrypted_password("User",users["manager"],secret,fieldname="api_secret")
                creds["manager"]="token "+key+":"+secret
                frappe.db.commit();frappe.clear_cache(user=users["manager"])
            d=call("redistribution authorized native permission preview",D+"detail",scope,user="manager")
        assert d["can_close"],(route,d["blockers"])
        if route in ("redistribution","mixed"):
            with conn(sites):
                frappe.db.set_value("Employee",employee,"user_id",None);frappe.db.commit()
            try:
                missing=call(route+" missing active Employee preview",D+"detail",scope,user="manager")
                assert not missing["can_close"] and "An active Employee must be linked to the closing manager for Storage Location redistribution" in missing["blockers"],missing["blockers"]
                call(route+" missing active Employee actual close denied",D+"close",close,user="manager",deny=True)
                with conn(sites):
                    v=valuation(item,wh)
                    assert v["quantity"]==sum(original.values()) and v["stock_value"]==before_value
                    assert not frappe.db.exists(pub.PUBLICATION,scope["session_id"])
            finally:
                with conn(sites):
                    frappe.db.set_value("Employee",employee,"user_id",users["manager"]);frappe.db.commit()
            assert call(route+" restored Employee preview",D+"detail",scope,user="manager")["can_close"]
        sleep(1.1)
        closed=call(route+" HTTP close",D+"close",close,user="manager");assert closed["state"]=="Closed"
        assert call(route+" exact close retry",D+"close",close,user="manager")["replayed"]
        status={**scope,"device_id":"http-counter"}
        assert call(route+" scanner sees close",S+"session_status",status,mobile="counter")["state"]=="Closed"
        vouchers=closed["native_vouchers"]
        def verify(expected,value):
            v=valuation(item,wh);assert v["quantity"]==sum(expected.values()) and v["stock_value"]==value,(route,v)
            assert {(r["batch"],r["location"]):r["quantity"] for r in ownership(item,wh)["identity_balances"]}==expected
            from qcmc_logic.overrides.pick_list import get_location_balances
            from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity,_get_physical_location_balances
            from qcmc_logic.api.location_transfer import _source_balance
            from qcmc_logic.warehouse_capacity import get_physical_quantities
            byloc={l:sum(q for (b,k),q in expected.items() if k==l) for l in {l for b,l in expected}}
            assert {r.location:r.quantity for r in _get_physical_location_balances(wh) if r.item_code==item}==byloc
            assert {l:n for (i,l,u),n in get_physical_quantities(wh).items() if i==item}==byloc
            for b in {b for b,l in original}:
                assert {r.location:r.available_qty for r in get_location_balances(item,wh,b)}=={l:q for (k,l),q in expected.items() if k==b}
                for l in (loc,loc2):
                    q=expected.get((b,l),0)
                    assert _current_inventory_quantity(item,wh,l,b)==q
                    assert _source_balance(frappe.get_doc("Item",item),wh,frappe.get_doc("Storage Location",l),b)==q
        with conn(sites):
            verify(desired,closed_value)
            for v in vouchers:
                assert frappe.db.get_value("Stock Entry",v["voucher"],"docstatus")==1
                assert frappe.db.get_value("Stock Entry",v["voucher"],"owner")==users["manager"]
            p,sha=pub._load(pub.PUBLICATION,scope["session_id"])
            assert sha==closed["publication_sha256"] and pub.read(scope["session_id"])["state"]=="Published"
            if route=="mixed":assert len(p["transfers"])==len(p["issues"])==len(p["receipts"])==1
            frappe.db.rollback()
        checks.append({"test":route+" committed balances and all five readers verified","verified":True})
        # Native transaction reposts begin with the earliest adjustment leg,
        # so subsequent mixed issue and receipt are recalculated as well.
        for ref in vouchers:
            with conn(sites):
                from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost
                voucher=ref["voucher"]
                sl=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":voucher,"is_cancelled":0},["posting_date","posting_time"],as_dict=True)
                job=frappe.get_doc({"doctype":"Repost Item Valuation","based_on":"Transaction","voucher_type":"Stock Entry","voucher_no":voucher,"company":cfg["company"],"posting_date":sl.posting_date,"posting_time":sl.posting_time})
                job.insert(ignore_permissions=True);job.submit();frappe.db.commit()
                job_name=job.name
            from qcmc_logic.tests.physical_count_queued_repost_acceptance import enqueue_repost
            enqueue_repost(sites,job_name,users["manager"])
            with conn(sites):
                verify(desired,closed_value)
                assert pub.read(scope["session_id"])["state"]=="Published"
                frappe.db.commit()
            checks.append({"test":route+" queued native RQ repost "+voucher+" preserves committed balances and audit","verified":True})
        cancel={**scope,"publication_sha256":closed["publication_sha256"],"reason":"Synthetic authenticated cancellation","confirm":True}
        call(route+" HTTP cancellation",D+"cancel",cancel,user="manager")
        assert call(route+" exact cancellation retry",D+"cancel",cancel,user="manager")["replayed"]
        assert call(route+" scanner sees cancellation",S+"session_status",status,mobile="counter")["state"]=="Cancelled"
        with conn(sites):
            verify(original,before_value)
            for v in vouchers:
                _cancelled(frappe.get_doc("Stock Entry",v["voucher"]))
                for key,dt in (("pick_list","Pick List"),("allocation","Storage Allocation"),("location_transfer","Location Transfer")):
                    if key in v:assert frappe.db.get_value(dt,v[key],"docstatus")==2
            assert pub.read(scope["session_id"])["state"]=="Restored"
        checks.append({"test":route+" committed native and GL cancellation verified","verified":True})
        results.append({"route":route,"original_qty":sum(original.values()),"closed_qty":sum(desired.values()),"cancelled_qty":sum(original.values()),"original_value":before_value,"closed_value":closed_value,"cancelled_value":before_value,"native_vouchers":len(vouchers)})
    return results,fixtures
