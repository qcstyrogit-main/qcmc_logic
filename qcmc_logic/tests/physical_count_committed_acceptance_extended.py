"""Additional committed closing routes; only called in the disposable worker."""
from uuid import uuid4
from time import sleep
from decimal import Decimal
from unittest.mock import patch
from types import SimpleNamespace
import frappe
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic import physical_count_tracked_persistent_v2 as persistent
from qcmc_logic import physical_count_tracked_publication_v2 as pub
from qcmc_logic import physical_count_tracked_operational_v2 as op
from qcmc_logic import physical_count_tracked_zero_close_v2 as zero
from qcmc_logic import physical_count_unknown_persistent_v2 as unknown
from qcmc_logic import physical_count_identity_investigation_v2 as investigation
from qcmc_logic import physical_count_identity_acquisition_v2 as acquisition
from qcmc_logic import physical_count_tracked_redistribution_v2 as relocation
from qcmc_logic import physical_count_tracked_mixed_v2 as mixed
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
from qcmc_logic.tests.physical_count_concurrent_receipt_v2_local_check import _receipt
from qcmc_logic.physical_count_identity_claim_v2 import claim_new
from qcmc_logic.api import physical_count_tracked_desk_v2 as desk

def run(sites,conn):
    results=[];ids=[];fixtures=[]
    with conn(sites) as c:
        ids.append(c)
        ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
        source=frappe.get_doc("Item","EIEHB1BL50")
        wh=ref.set_warehouse;loc="B3GFAR2L1C10";loc2="B3GFAR2L1C11";uom=source.stock_uom
        cfg={"company":ref.company,
             "expense_account":frappe.db.get_value("Account",{"company":ref.company,"root_type":"Expense","is_group":0,"disabled":0},"name"),
             "cost_center":frappe.db.get_value("Cost Center",{"company":ref.company,"is_group":0,"disabled":0},"name")}
        counter="Administrator"
        managers=frappe.get_all("User",filters={"enabled":1,"name":["not in",[counter,"Guest"]]},pluck="name",limit_page_length=2)
        assert len(managers)==2
        manager,approver=managers
        employee=frappe.db.get_value("Employee",{"status":"Active"},"name");assert employee
        item_defaults={"item_group":source.item_group,"stock_uom":uom,"custom_inventory_group":source.custom_inventory_group,"is_stock_item":1,"valuation_method":"FIFO"}
    for route in ("unknown_batch","unknown_serial","shortage","redistribution","mixed","zero"):
        serial=route=="unknown_serial";kind="serial" if serial else "batch"
        item="PCV2-COMMIT-"+uuid4().hex[:12].upper();fixtures.append(item)
        known=item+"-KNOWN";new=item+"-NEW";sid=str(uuid4());aid=str(uuid4());oid=str(uuid4());did=str(uuid4())
        original=1 if serial else 3
        desired={loc:original}
        if route=="shortage":desired={loc:2}
        if route=="redistribution":desired={loc:1,loc2:2}
        if route=="mixed":desired={loc:1,loc2:1}
        if route.startswith("unknown"):desired={loc:original+1}
        native_route="unknown" if route.startswith("unknown") else route
        closer=approver if native_route=="unknown" else manager
        with conn(sites) as c:
            ids.append(c)
            frappe.get_doc({"doctype":"Item","item_code":item,"item_name":item,**item_defaults,"has_serial_no":int(serial),"has_batch_no":int(not serial)}).insert(ignore_permissions=True)
            claim_new({"item":item,"batch":"" if serial else known,"serial":known if serial else ""})
            initial=_receipt(item,known,kind,wh,loc,cfg,uom)
            ref_sle=frappe.db.get_value("Stock Ledger Entry",{"voucher_no":initial["voucher"],"item_code":item,"is_cancelled":0},"name")
            assert ref_sle
            frappe.db.commit()
        with conn(sites,counter,True) as c:
            ids.append(c)
            opened=journal.open_capture(sid,item,wh,"extended-"+route,reserve_inventory=True)
            counts={loc:original} if native_route=="unknown" else desired
            events=[{"event_id":str(uuid4()),"baseline_sha256":opened["baseline"]["sha256"],"item":item,"warehouse":wh,"location":l,
                "batch":"" if serial else known,"serial":known if serial else "","uom":uom,"quantity":str(n),"expected_previous":"0","action":"ADD","reason":""} for l,n in counts.items()]
            journal.sync_capture(sid,wh,events);manifest=[e["event_id"] for e in events]
            if native_route=="unknown":investigation.observe(sid,wh,oid,"" if serial else new,new if serial else "",loc,"1","Synthetic committed unknown identity")
            else:journal.finalize_capture(sid,wh,manifest,0)
            frappe.db.commit()
        with conn(sites,manager,True) as c:
            ids.append(c)
            if native_route=="unknown":
                data=investigation.investigate(sid,wh)["observations"][0]
                investigation.decide(sid,wh,did,oid,data["evidence"]["evidence_sha256"],"Potential excess","Verified comparable receipt",proposed_rate=10,source_reference=ref_sle)
            else:
                r=review.review(sid,wh);digest=r["plan_digest"]
                review.decide(sid,wh,str(uuid4()),digest,"Reviewed","Synthetic independently reviewed count")
                if route=="mixed":mixed.approve(sid,wh,aid,digest,cfg["expense_account"],cfg["cost_center"],{},"Synthetic mixed shortage and transfer")
            frappe.db.commit()
        if native_route=="unknown":
            with conn(sites,approver,True) as c:
                ids.append(c)
                approved=acquisition.approve(sid,wh,aid,oid,did,cfg["expense_account"],cfg["cost_center"],"Synthetic acquisition document","Independent synthetic acquisition attestation")
                digest=approved["approval_sha256"];frappe.db.commit()
            with conn(sites,counter,True) as c,patch.object(unknown,"enabled",return_value=True):
                ids.append(c);unknown.acknowledge(sid,wh,aid,manifest,0);frappe.db.commit()
        sleep(1.1)
        with conn(sites,closer,True) as c,patch.object(unknown,"enabled",return_value=True),patch.object(relocation,"active_employee",return_value=SimpleNamespace(name=employee)):
            ids.append(c)
            closed=desk.close(sid,wh,native_route,digest,aid,cfg["expense_account"],cfg["cost_center"],confirm=True)
            assert closed["state"]=="Closed" and closed["reservation_released"]
            sha=closed["publication_sha256"];vouchers=closed["native_vouchers"]
            frappe.db.commit()
        def check(expected,state):
            q=sum(expected.values())
            v=valuation(item,wh);assert v["quantity"]==q and v["stock_value"]==q*10,v
            locs={}
            for row in ownership(item,wh)["identity_balances"]:locs[row["location"]]=locs.get(row["location"],0)+row["quantity"]
            assert locs==expected,locs
            assert frappe.db.get_value(reserved.DOCTYPE,sid,"reservation_state")=="Released"
            if route=="zero":
                assert zero.read(journal._row(sid,wh))["state"]==("Closed" if state=="Published" else "Cancelled")
                assert not vouchers and not frappe.db.exists(pub.PUBLICATION,sid)
                assert frappe.db.count("Stock Ledger Entry",{"item_code":item,"is_cancelled":0})==1
            else:
                assert pub.read(sid)["state"]==state
                assert op.locations(op.read(item,wh))==expected
            from qcmc_logic.warehouse_capacity import get_physical_quantities
            from qcmc_logic.api.stock_reconciliation import _get_physical_location_balances
            assert {l:n for (i,l,u),n in get_physical_quantities(wh).items() if i==item}==expected
            assert {r.location:r.quantity for r in _get_physical_location_balances(wh) if r.item_code==item}==expected
            if not serial and route!="zero":
                from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity
                from qcmc_logic.overrides.pick_list import get_location_balances
                from qcmc_logic.api.location_transfer import _source_balance
                for identity in ([known,new] if native_route=="unknown" else [known]):
                    expected_identity=op.locations(op.read(item,wh),identity)
                    assert {r.location:r.available_qty for r in get_location_balances(item,wh,identity)}==expected_identity
                    for l in (loc,loc2):
                        assert _current_inventory_quantity(item,wh,l,identity)==expected_identity.get(l,0)
                        assert _source_balance(frappe.get_doc("Item",item),wh,frappe.get_doc("Storage Location",l),identity)==expected_identity.get(l,0)
        with conn(sites,closer,True) as c,patch.object(unknown,"enabled",return_value=True):
            ids.append(c);check(desired,"Published")
            retry=desk.close(sid,wh,native_route,digest,aid,cfg["expense_account"],cfg["cost_center"],confirm=True)
            assert retry["replayed"]
            assert all(frappe.db.get_value("Stock Entry",v["voucher"],"docstatus")==1 for v in vouchers)
            if native_route=="unknown":assert frappe.db.exists("Serial No" if serial else "Batch",new)
        with conn(sites,closer,True) as c,patch.object(unknown,"enabled",return_value=True):
            ids.append(c)
            cancelled=desk.cancel(sid,wh,sha,"Synthetic committed route cancellation",confirm=True)
            assert cancelled["state"]=="Cancelled";frappe.db.commit()
        with conn(sites,closer,True) as c,patch.object(unknown,"enabled",return_value=True):
            ids.append(c);check({loc:original},"Restored")
            assert desk.cancel(sid,wh,sha,"Synthetic committed route cancellation",confirm=True)["replayed"]
            from qcmc_logic.physical_count_tracked_mixed_v2 import _cancelled
            for v in vouchers:_cancelled(frappe.get_doc("Stock Entry",v["voucher"]))
            if native_route=="unknown":assert frappe.db.exists("Serial No" if serial else "Batch",new)
        results.append({"route":route,"original_qty":original,"closed_qty":sum(desired.values()),"cancelled_qty":original,"original_value":original*10,"closed_value":sum(desired.values())*10,"cancelled_value":original*10,"native_vouchers":len(vouchers),"closed_locations":desired,"exact_retries":True,"financial_restoration":True,"retained_unknown_master":native_route=="unknown"})
        print("Committed route verified: "+route,flush=True)
    return {"passed":len(results),"routes":results,"connections":ids,"fixtures":fixtures}
