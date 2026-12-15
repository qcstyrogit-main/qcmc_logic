"""Shared native posting legs; caller holds reservation and savepoint.
No public or commit entry point. Each leg verifies native value and ledger.
"""
from collections import defaultdict
from decimal import Decimal
from uuid import uuid4
import frappe
from frappe.utils import nowdate,nowtime,now_datetime
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect,shortage_contract,verify_issue,verify_receipt

def issue(s,warehouse,meta,company,b,serial,loc,q,expense_account,cost_center,value):
    from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _ctx,_verify_gl
    contract=shortage_contract(value,b,serial,q)
    pick=frappe.new_doc("Pick List")
    pick.company,pick.purpose,pick.parent_warehouse=company,"Material Issue",warehouse
    pick.pick_manually=1;pick.use_serial_batch_fields=1
    pick.append("locations",{"item_code":s.item,"warehouse":warehouse,"location":loc,"qty":float(q),"stock_qty":float(q),"picked_qty":float(q),
        "uom":meta.stock_uom,"stock_uom":meta.stock_uom,"conversion_factor":1,"batch_no":b,"serial_no":serial,"use_serial_batch_fields":1})
    # Count-derived source evidence, not an assertion of a scanner pick.
    pick.insert();pick.submit()
    d=frappe.new_doc("Stock Entry")
    d.company,d.purpose,d.stock_entry_type=company,"Material Issue","Material Issue"
    d.posting_date,d.posting_time=nowdate(),nowtime()
    d.pick_list=pick.name;d.from_warehouse=warehouse;d.apply_putaway_rule=0
    if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
    d.append("items",{"item_code":s.item,"qty":float(q),"uom":meta.stock_uom,"stock_uom":meta.stock_uom,
        "conversion_factor":1,"s_warehouse":warehouse,"location":loc,"expense_account":expense_account,
        "cost_center":cost_center,"use_serial_batch_fields":1,"batch_no":b,"serial_no":serial})
    d.insert()
    ctx={"doc":d,"method":"before_submit","item":s.item,"warehouse":warehouse,"location":loc,"qty":q,
        "batch":b,"serial":serial,"pick":pick.name,"session":s.name}
    token=_ctx.set(ctx)
    try:d.submit()
    finally:_ctx.reset(token)
    after=inspect(s.item,warehouse)
    ledger=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},
        fields=["item_code","warehouse","actual_qty","stock_value_difference"])
    if len(ledger)!=1 or ledger[0].item_code!=s.item or ledger[0].warehouse!=warehouse or quantity(ledger[0].actual_qty)!=-q:
        raise ValueError("Tracked adjustment ledger footprint mismatch")
    verify_issue(value,contract,after,ledger[0].stock_value_difference)
    _verify_gl(d,contract["value_delta"])
    return d,pick,ctx,contract,after

def transfer(s,warehouse,sku,company,employee,actor,m,before):
    from qcmc_logic.physical_count_tracked_redistribution_v2 import _operate,_value_equal,valuation
    q=quantity(m["qty"]);request=str(uuid4())
    d=frappe.new_doc("Stock Entry")
    d.company=company;d.purpose=d.stock_entry_type="Material Transfer"
    d.from_warehouse=d.to_warehouse=warehouse;d.apply_putaway_rule=0
    d.append("items",{"item_code":s.item,"s_warehouse":warehouse,"t_warehouse":warehouse,"qty":float(q),"transfer_qty":float(q),
        "uom":sku.stock_uom,"stock_uom":sku.stock_uom,"conversion_factor":1,"location":m["source"],"to_location":m["target"],
        "batch_no":m["batch"],"serial_no":m["serial"]})
    d.insert()
    matches=[v for v in before["identities"] if (v["batch"],v["serial"])==(m["batch"],m["serial"])]
    if len(matches)!=1 or matches[0]["quantity"]<q:raise ValueError("Verified transfer valuation required")
    ctx={"session":s.name,"warehouse":warehouse,"item":s.item,"move":m,"entry":d.name,"verified_rate":matches[0]["rate"]}
    _operate(d,"before_submit",ctx)
    t=frappe.get_doc({"doctype":"Location Transfer","request_id":request,"stock_entry":d.name,"company":company,
        "warehouse":warehouse,"item_code":s.item,"item_name":sku.item_name,"quantity":float(q),"uom":sku.stock_uom,
        "source_location":m["source"],"target_location":m["target"],"batch_no":m["batch"],"serial_nos":m["serial"],
        "employee":employee.name,"erpnext_user":actor,"device_id":"PCV2 reviewed redistribution","transferred_at":now_datetime()})
    t.insert(ignore_permissions=True);_operate(t,"before_submit",ctx)
    _value_equal(before,valuation(s.item,warehouse))
    ledger=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},
        fields=["actual_qty","stock_value_difference"])
    if len(ledger)!=2 or sorted(quantity(r.actual_qty) for r in ledger)!=[-q,q] or abs(sum((quantity(r.stock_value_difference) for r in ledger),Decimal(0)))>Decimal("0.01"):raise ValueError("Redistribution ledger legs mismatch")
    gl=frappe.get_all("GL Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},fields=["account","cost_center","debit","credit"])
    from collections import defaultdict
    totals=defaultdict(Decimal)
    for g in gl:totals[(g.account,g.cost_center or "")]+=quantity(g.debit)-quantity(g.credit)
    if any(abs(v)>Decimal("0.01") for v in totals.values()):raise ValueError("Redistribution changed GL account balances")
    return d,t,ctx

def receipt(s,warehouse,uom,company,before,contract,p,*,fail_after_receipt=False,new_identity=False):
    from qcmc_logic.physical_count_tracked_receipt_rehearsal_v2 import _operate,_verify_gl
    q=float(contract["quantity"])
    d=frappe.new_doc("Stock Entry")
    d.company,d.purpose,d.stock_entry_type=company,"Material Receipt","Material Receipt"
    d.posting_date,d.posting_time=nowdate(),nowtime();d.apply_putaway_rule=0
    if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
    if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
    d.append("items",{"item_code":s.item,"qty":q,"uom":uom,"stock_uom":uom,"conversion_factor":1,
        "t_warehouse":warehouse,"basic_rate":float(contract["rate"]),"basic_amount":float(contract["value_delta"]),"set_basic_rate_manually":1,
        "expense_account":p["expense_account"],"cost_center":p["cost_center"],"use_serial_batch_fields":1,"batch_no":p["batch"],"serial_no":p.get("serial","")})
    d.insert()
    _operate(d,"before_submit",p)
    ledger=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},
        fields=["item_code","warehouse","actual_qty","stock_value_difference","location","voucher_detail_no"])
    if len(ledger)!=1 or ledger[0].item_code!=s.item or ledger[0].warehouse!=warehouse or quantity(ledger[0].actual_qty)!=contract["quantity"] or ledger[0].voucher_detail_no!=d.items[0].name or ledger[0].location:
        raise ValueError("Tracked receipt ledger footprint mismatch")
    after=inspect(s.item,warehouse)
    if new_identity:
        from qcmc_logic.physical_count_tracked_valuation_v2 import verify_new_identity_receipt
        verify_new_identity_receipt(before,contract,after,ledger[0].stock_value_difference)
    else:verify_receipt(before,contract,after,ledger[0].stock_value_difference)
    _verify_gl(d,contract["value_delta"])
    if fail_after_receipt:raise RuntimeError("Injected tracked receipt failure")
    a=frappe.new_doc("Storage Allocation")
    a.company,a.warehouse,a.status=company,warehouse,"Completed"
    a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
    a.append("items",{"item_code":s.item,"uom":uom,"qty":q,"putaway_qty":q,"remaining_qty":0})
    a.append("locations",{"item_code":s.item,"warehouse":warehouse,"source_doctype":"Stock Entry","source_document":d.name,
        "source_row":d.items[0].name,"stock_uom":uom,"actual_location":p["location"],"actual_qty":q,"original_qty":q,
        "suggested_qty":q,"suggested_location":p["location"],"status":"VERIFIED","allocation_id":str(uuid4())})
    a.insert();_operate(a,"before_submit",p,receipt=d.name,source_row=d.items[0].name)
    return d,a,after