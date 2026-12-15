"""Native serial outbound and committed batch outbound in isolated database."""
from time import sleep
from uuid import uuid4
from decimal import Decimal
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.tests.physical_count_historical_repost_acceptance import snapshot
from qcmc_logic.physical_count_tracked_operational_v2 import read,locations
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.physical_count_delivery_v2 import DOCTYPE

def make_pick(item,wh,loc,batch,serial,company,customer,uom,*,submit=True):
    p=frappe.new_doc("Pick List")
    p.company=company;p.customer=customer;p.purpose="Delivery";p.parent_warehouse=wh
    p.pick_manually=1;p.use_serial_batch_fields=1
    p.append("locations",{"item_code":item,"warehouse":wh,"location":loc,"qty":1,"stock_qty":1,"picked_qty":1,"uom":uom,"stock_uom":uom,"conversion_factor":1,"batch_no":batch,"serial_no":serial,"use_serial_batch_fields":1})
    p.insert()
    if submit:p.submit()
    return p

def make_delivery(item,wh,batch,serial,company,customer,uom,pick):
    d=frappe.new_doc("Delivery Note")
    d.company=company;d.customer=customer;d.posting_date=nowdate();d.posting_time=nowtime();d.set_posting_time=1;d.set_warehouse=wh
    d.custom_dr_number="PC"+uuid4().hex[:8]
    cc=frappe.db.get_value("Company",company,"cost_center")
    d.append("items",{"item_code":item,"warehouse":wh,"qty":1,"rate":20,"uom":uom,"stock_uom":uom,"conversion_factor":1,"cost_center":cc,"use_serial_batch_fields":1,"batch_no":batch,"serial_no":serial,"against_pick_list":pick.name,"pick_list_item":pick.locations[0].name})
    d.insert();return d

def run(sites,checks,item,wh,loc,identity,*,serial=False,commit=False):
    sleep(1.1)
    with conn(sites) as first:
        assert frappe.conf.get("pcv2_disposable_acceptance")
        before=snapshot(item,wh);v=valuation(item,wh);s=read(item,wh)
        q,value=v["quantity"],v["stock_value"];publication=s["publication"]
        company=frappe.db.get_value("Warehouse",wh,"company")
        customer=frappe.db.get_value("Delivery Note",{"company":company,"docstatus":1},"customer")
        uom=frappe.db.get_value("Item",item,"stock_uom")
        b,n=("",identity) if serial else (identity,"")
        frappe.db.savepoint("pcv2_persistent_delivery")
        try:
            p=make_pick(item,wh,loc,b,n,company,customer,uom)
            if serial:
                frappe.db.savepoint("pcv2_serial_preissue")
                try:
                    try:make_pick(item,wh,loc,b,n,company,customer,uom)
                    except (frappe.ValidationError,ValueError) as exc:
                        assert n in str(exc) or "serial" in str(exc).lower() or "stock" in str(exc).lower(),str(exc)
                        checks.append({"test":"second native submitted pick before serial issuance rejected","verified":True})
                    else:raise AssertionError("Two submitted Pick Lists claimed same unissued serial")
                finally:frappe.db.rollback(save_point="pcv2_serial_preissue")
            d=make_delivery(item,wh,b,n,company,customer,uom,p)
            d.submit()
            name,pick,row=d.name,p.name,p.locations[0].name
            audit=frappe.db.get_value(DOCTYPE,name,"payload_sha256")
            assert audit and len(audit)==64
            assert valuation(item,wh)["quantity"]==q-1 and valuation(item,wh)["stock_value"]==value-10
            s=read(item,wh);assert s["warehouse_qty"]==q-1 and s["publication"]==publication
            if serial:assert not locations(s,serial=n)
            gl=frappe.get_all("GL Entry",filters={"voucher_type":"Delivery Note","voucher_no":name,"is_cancelled":0},fields=["debit","credit"])
            assert sum(Decimal(str(g.debit)) for g in gl)==sum(Decimal(str(g.credit)) for g in gl)==10
            if serial:
                checks.append({"test":"actual serial-specific native Delivery Note removes only exact picked serial and PHP10","verified":True})
                before_duplicate=snapshot(item,wh)
                frappe.db.savepoint("pcv2_duplicate_serial")
                try:
                    try:
                        second=make_pick(item,wh,loc,b,n,company,customer,uom)
                        duplicate=make_delivery(item,wh,b,n,company,customer,uom,second)
                        duplicate.submit()
                    except (frappe.ValidationError,ValueError) as exc:
                        assert n in str(exc) or "serial" in str(exc).lower() or "stock" in str(exc).lower() or "exact verified" in str(exc),str(exc)
                    else:raise AssertionError("Already delivered serial issued twice")
                finally:frappe.db.rollback(save_point="pcv2_duplicate_serial")
                assert snapshot(item,wh)==before_duplicate
                checks.append({"test":"second native pick and delivery of issued serial denied; evidence unchanged","verified":True})
            if commit:frappe.db.commit()
        finally:
            if not commit:frappe.db.rollback(save_point="pcv2_persistent_delivery")
        if not commit:
            assert snapshot(item,wh)==before
            return
    with conn(sites) as second:
        assert second!=first
        assert frappe.db.get_value("Delivery Note",name,"docstatus")==1
        assert frappe.db.get_value("Pick List",pick,"status")=="Completed"
        assert frappe.db.get_value(DOCTYPE,name,"payload_sha256")==audit
        assert frappe.db.count(DOCTYPE,{"delivery_note":name})==1
        assert valuation(item,wh)["quantity"]==q-1 and valuation(item,wh)["stock_value"]==value-10
        s=read(item,wh);assert s["warehouse_qty"]==q-1 and s["publication"]==publication
        checks.append({"test":"committed native delivery evidence verified in fresh independent connection","verified":True})
        frappe.db.savepoint("pcv2_persistent_delivery_tamper")
        try:
            frappe.db.set_value("Pick List Item",row,"location",None)
            try:read(item,wh)
            except (frappe.ValidationError,ValueError) as exc:assert "exact verified" in str(exc) or "Delivery evidence" in str(exc)
            else:raise AssertionError("Committed modified pick accepted")
        finally:frappe.db.rollback(save_point="pcv2_persistent_delivery_tamper")
        assert read(item,wh)["warehouse_qty"]==q-1
        checks.append({"test":"committed outbound replay rejects altered native pick evidence","verified":True})
        frappe.db.savepoint("pcv2_reuse_pick")
        try:
            original=snapshot(item,wh)
            original_doc=frappe.get_doc("Delivery Note",name)
            p=frappe.get_doc("Pick List",pick)
            duplicate=make_delivery(item,wh,b,n,company,customer,uom,p)
            assert read(item,wh)["warehouse_qty"]==q-1
            try:duplicate.submit()
            except frappe.ValidationError as exc:
                assert "picked quantity" in str(exc).lower() or "exact verified single-row Pick List" in str(exc) or "already" in str(exc).lower(),str(exc)
            else:raise AssertionError("Completed Pick List was reused")
            assert not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Delivery Note","voucher_no":duplicate.name})
            assert not frappe.db.exists("GL Entry",{"voucher_type":"Delivery Note","voucher_no":duplicate.name})
            assert snapshot(item,wh)==original
            assert frappe.db.get_value(DOCTYPE,name,"payload_sha256")==audit
            checks.append({"test":"draft reuse cannot invalidate posted delivery; second native submission denied without posting","verified":True})
        finally:frappe.db.rollback(save_point="pcv2_reuse_pick")

def concurrent_serial_pick(sites,checks,item,wh,loc,serial):
    from qcmc_logic.tests.physical_count_concurrent_repost_acceptance import race
    from qcmc_logic.physical_count_serial_pick_v2 import BLOCKER
    with conn(sites):
        original=snapshot(item,wh)
        company=frappe.db.get_value("Warehouse",wh,"company")
        customer=frappe.db.get_value("Delivery Note",{"company":company,"docstatus":1},"customer")
        uom=frappe.db.get_value("Item",item,"stock_uom")
        a=make_pick(item,wh,loc,"",serial,company,customer,uom,submit=False).name
        b=make_pick(item,wh,loc,"",serial,company,customer,uom,submit=False).name
        frappe.db.commit()
    def submit(name):
        p=frappe.get_doc("Pick List",name);p.submit();return p.name
    winner,outcome=race(sites,"Administrator",lambda:submit(a),"Administrator",lambda:submit(b),BLOCKER)
    assert winner==a
    with conn(sites):
        assert frappe.db.get_value("Pick List",a,"docstatus")==1
        assert frappe.db.get_value("Pick List",b,"docstatus")==0
        assert snapshot(item,wh)==original
        frappe.get_doc("Pick List",a).cancel()
        frappe.db.commit()
    with conn(sites):
        assert frappe.db.get_value("Pick List",a,"docstatus")==2
        submit(b)
        frappe.db.commit()
    with conn(sites):
        assert frappe.db.get_value("Pick List",b,"docstatus")==1
        frappe.get_doc("Pick List",b).cancel()
        assert snapshot(item,wh)==original
        frappe.db.commit()
    checks.append({"test":"concurrent native serial Pick List submissions serialized; duplicate rejected; cancellation releases claim",**outcome})
