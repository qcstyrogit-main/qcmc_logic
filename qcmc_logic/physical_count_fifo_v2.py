"""Read-only FIFO valuation checks. No queue mutation or posting authority."""
import json
from decimal import Decimal
import frappe
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON

def queue_state(raw,book,value):
    try:
        layers=json.loads(raw) if isinstance(raw,str) else raw
    except (ValueError,TypeError) as exc:
        raise ValueError("Invalid native FIFO queue") from exc
    book,value=quantity(book),quantity(value)
    if not isinstance(layers,list) or book<0:
        raise ValueError("FIFO requires nonnegative native inventory and a queue")
    parsed=[]
    for row in layers:
        if not isinstance(row,(list,tuple)) or len(row)!=2:
            raise ValueError("Invalid FIFO layer")
        qty,rate=map(quantity,row)
        if qty<0 or rate<0:
            raise ValueError("Negative FIFO layer requires review")
        if qty: parsed.append((qty,rate))
    if abs(sum((q for q,r in parsed),Decimal(0))-book)>EPSILON:
        raise ValueError("FIFO queue quantity disagrees with ledger")
    if abs(sum((q*r for q,r in parsed),Decimal(0))-value)>Decimal("0.01"):
        raise ValueError("FIFO queue value disagrees with ledger")
    return {"quantity":book,"stock_value":value,"layers":parsed}

def estimate(state,delta,receipt_rate=None):
    delta=quantity(delta)
    layers=list(state["layers"])
    if delta<0:
        remaining=-delta
        cost=Decimal(0)
        for qty,rate in layers:
            take=min(remaining,qty)
            cost+=take*rate
            remaining-=take
            if not remaining: break
        if remaining>EPSILON:
            raise ValueError("FIFO issue exceeds available inventory")
        return -cost
    if delta>0:
        if receipt_rate is None or quantity(receipt_rate)<=0:
            raise ValueError("FIFO receipt needs explicit approved positive valuation")
        return delta*quantity(receipt_rate)
    return Decimal(0)

def inspect_fifo(item,warehouse):
    row=frappe.db.get_value("Stock Ledger Entry",{"item_code":item,"warehouse":warehouse,"is_cancelled":0},
        ["name","qty_after_transaction","stock_value","stock_queue"],order_by="posting_datetime desc, creation desc, name desc",as_dict=True)
    if not row:
        return {"ledger_entry":None,**queue_state([],0,0)}
    return {"ledger_entry":row.name,**queue_state(row.stock_queue or "[]",row.qty_after_transaction,row.stock_value)}

def assess(plan):
    """FIFO zero-net is safe only if the native queue is intact."""
    result={}
    blockers=[]
    for row in plan["main_items"]:
        item=row["item_code"]
        meta=frappe.db.get_value("Item",item,["valuation_method","has_batch_no","has_serial_no"],as_dict=True)
        if not meta or meta.has_batch_no or meta.has_serial_no:
            blockers.append({"item":item,"code":"TRACKED_POSTING_UNSUPPORTED"})
            continue
        method=meta.valuation_method
        if method=="Moving Average": continue
        if method!="FIFO":
            blockers.append({"item":item,"code":"EXPLICIT_VALUATION_METHOD_REQUIRED"})
            continue
        try:
            state=inspect_fifo(item,row["warehouse"])
            if state["quantity"]!=quantity(row["current_qty"]):
                raise ValueError("FIFO queue changed from plan")
            delta=quantity(row["warehouse_delta"])
            cost=estimate(state,delta) if delta<=0 else None
            result[item]={"method":"FIFO","native_queue":state,"warehouse_delta":delta,
                "fifo_estimated_value_delta":cost,"posting_supported":abs(delta)<=EPSILON}
            if delta < -EPSILON:
                from qcmc_logic.physical_count_fifo_adjustment_v2 import adjustment
                result[item]["native_adjustment_candidate"]=adjustment(state,delta)
            elif delta > EPSILON:
                result[item]["receipt_rate_approval_required"]=True
            if abs(delta)>EPSILON:
                blockers.append({"item":item,"code":"FIFO_NATIVE_ADJUSTMENT_UNVERIFIED",
                    "reason":"FIFO nonzero adjustment requires layer-preserving native posting; average-rate reconciliation is not authorized"})
        except ValueError as exc:
            blockers.append({"item":item,"code":"FIFO_QUEUE_REVIEW_REQUIRED","reason":str(exc)})
    return result,blockers
