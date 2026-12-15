"""Layer-preserving FIFO adjustment contract.

Native material issues consume the oldest layers; native material receipts
append the explicitly approved rate. This is an isolated verification
contract, not authority to post a Physical Count close.
"""
from decimal import Decimal
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON
from qcmc_logic.physical_count_fifo_v2 import estimate,queue_state

def canonical_layers(layers):
    """ERPNext may merge neighboring lots of identical cost."""
    result=[]
    for qty,rate in layers:
        qty,rate=quantity(qty),quantity(rate)
        if qty<0 or rate<0:
            raise ValueError("Negative FIFO layer")
        if not qty:
            continue
        if result and result[-1][1]==rate:
            result[-1]=(result[-1][0]+qty,rate)
        else:
            result.append((qty,rate))
    return result

def adjustment(state,delta,*,receipt_rate=None,reason=None):
    delta=quantity(delta)
    state=queue_state(state["layers"],state["quantity"],state["stock_value"])
    if delta>0 and (not isinstance(reason,str) or not reason.strip()):
        raise ValueError("FIFO excess requires documented rate approval")
    if delta<=0 and receipt_rate is not None:
        raise ValueError("Receipt rate is only valid for FIFO excess")
    cost=estimate(state,delta,receipt_rate)
    layers=list(state["layers"])
    if delta<0:
        remain=-delta
        next_layers=[]
        for q,r in layers:
            take=min(q,remain)
            remain-=take
            if q>take: next_layers.append((q-take,r))
        layers=next_layers
    elif delta>0:
        layers.append((delta,quantity(receipt_rate)))
    layers=canonical_layers(layers)
    target=state["quantity"]+delta
    value=state["stock_value"]+cost
    expected=queue_state(layers,target,value)
    return {"action":"Material Issue" if delta<0 else "Material Receipt" if delta>0 else None,
        "before":state,"after":expected,"delta":delta,"value_delta":cost,
        "receipt_rate":quantity(receipt_rate) if delta>0 else None,
        "receipt_rate_reason":reason.strip() if delta>0 else None,
        "posting_authorized":False}

def verify(contract,actual,ledger_value_delta):
    """Do not accept matching warehouse totals with changed cost layers."""
    expected=contract["after"]
    actual=queue_state(actual["layers"],actual["quantity"],actual["stock_value"])
    if abs(actual["quantity"]-expected["quantity"])>EPSILON:
        raise ValueError("FIFO quantity differs from reviewed adjustment")
    if abs(actual["stock_value"]-expected["stock_value"])>Decimal("0.01"):
        raise ValueError("FIFO stock value differs from reviewed adjustment")
    if canonical_layers(actual["layers"])!=canonical_layers(expected["layers"]):
        raise ValueError("FIFO cost layers differ from reviewed adjustment")
    if abs(quantity(ledger_value_delta)-contract["value_delta"])>Decimal("0.01"):
        raise ValueError("FIFO ledger value delta differs from reviewed adjustment")
    return True
