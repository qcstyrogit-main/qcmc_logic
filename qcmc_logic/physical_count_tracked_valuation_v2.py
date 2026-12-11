"""Conservative native tracked valuation evidence and posting verification.

Only exact bundle-backed history is eligible. Heterogeneous costs within a
batch require a separate native layer policy; no average-rate inference.
This module never posts or authorizes operational reconciliation.
"""
from collections import defaultdict
from decimal import Decimal
import frappe
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_tracked_identity_v2 import native_facts

CENT=Decimal("0.01")
def value_state(rows,book,stock_value,*,serial_required):
    balances=defaultdict(lambda:Decimal(0));values=defaultdict(lambda:Decimal(0))
    rates=defaultdict(set)
    for row in rows:
        actual=quantity(row["actual_qty"])
        entries=row["entries"]
        if not entries or not actual:raise ValueError("Bundle-backed nonzero valuation evidence required")
        qsum=Decimal(0);vsum=Decimal(0)
        for e in entries:
            k=(e["batch"],e["serial"]);q=quantity(e["qty"]);v=quantity(e["value"])
            if q*actual<=0 or v*q<0 or (serial_required and abs(q)!=1):
                raise ValueError("Invalid tracked bundle valuation direction")
            qsum+=q;vsum+=v
            balances[k]+=q;values[k]+=v
            if q>0:rates[k].add(v/q)
            if balances[k]<0 or values[k]<-CENT or (serial_required and balances[k] not in (0,1)):
                raise ValueError("Negative or duplicate tracked valuation history")
        if abs(qsum-actual)>EPSILON or abs(vsum-quantity(row["value_delta"]))>CENT:
            raise ValueError("Bundle valuation disagrees with native ledger")
    if abs(sum(balances.values(),Decimal(0))-quantity(book))>EPSILON or abs(sum(values.values(),Decimal(0))-quantity(stock_value))>CENT:
        raise ValueError("Tracked valuation totals disagree with warehouse ledger")
    result=[]
    for (b,s),q in sorted(balances.items()):
        v=values[b,s]
        if not q:
            if abs(v)>CENT:raise ValueError("Zero identity retains stock value")
            continue
        if not s and len(rates[b,s])!=1:raise ValueError("Heterogeneous batch valuation requires native layer verification")
        rate=v/q
        if rate<0:raise ValueError("Negative tracked valuation")
        if not s and abs(rate-next(iter(rates[b,s])))>CENT:raise ValueError("Batch rate disagrees with native remaining value")
        result.append({"batch":b,"serial":s,"quantity":q,"value":v,"rate":rate})
    return {"quantity":quantity(book),"stock_value":quantity(stock_value),"identities":result,"posting_authorized":False}

def inspect(item,warehouse):
    facts,book,flags=native_facts(item,warehouse)
    rows=[]
    for f in facts:
        sle=frappe.get_doc("Stock Ledger Entry",f["ledger"])
        if not sle.serial_and_batch_bundle:raise ValueError("Legacy tracked valuation requires review")
        bundle=frappe.get_doc("Serial and Batch Bundle",sle.serial_and_batch_bundle)
        entries=[{"batch":e.batch_no or "","serial":e.serial_no or "","qty":e.qty,"value":e.stock_value_difference} for e in bundle.entries]
        rows.append({"ledger":sle.name,"actual_qty":sle.actual_qty,"value_delta":sle.stock_value_difference,"entries":entries})
    latest=frappe.db.get_value("Stock Ledger Entry",{"item_code":item,"warehouse":warehouse,"is_cancelled":0},
        ["name","stock_value"],order_by="posting_datetime desc, creation desc, name desc",as_dict=True)
    state=value_state(rows,book,latest.stock_value if latest else 0,serial_required=flags["serial_required"])
    state["evidence_sha256"]=_digest(_serialize(rows))
    return state

def shortage_contract(state,batch,serial,qty):
    q=quantity(qty)
    matches=[r for r in state["identities"] if (r["batch"],r["serial"])==(batch,serial)]
    if len(matches)!=1 or q<=0 or q>matches[0]["quantity"] or (serial and q!=1):
        raise ValueError("Shortage identity or quantity unavailable")
    rate=matches[0]["rate"]
    return {"batch":batch,"serial":serial,"quantity":q,"rate":rate,"value_delta":-q*rate,
        "target_quantity":state["quantity"]-q,"target_stock_value":state["stock_value"]-q*rate,"posting_authorized":False}

def verify_issue(before,contract,after,ledger_delta):
    expected=shortage_contract(before,contract["batch"],contract["serial"],contract["quantity"])
    if contract!=expected:raise ValueError("Tracked shortage contract changed")
    if abs(quantity(ledger_delta)-contract["value_delta"])>CENT or abs(after["stock_value"]-contract["target_stock_value"])>CENT or after["quantity"]!=contract["target_quantity"]:
        raise ValueError("Tracked issue quantity or value differs from contract")
    expected_rows={(r["batch"],r["serial"]):(r["quantity"],r["value"]) for r in before["identities"]}
    k=(contract["batch"],contract["serial"])
    q,v=expected_rows[k]
    expected_rows[k]=(q-contract["quantity"],v+contract["value_delta"])
    expected_rows={k:v for k,v in expected_rows.items() if v[0]}
    actual={(r["batch"],r["serial"]):(r["quantity"],r["value"]) for r in after["identities"]}
    if set(actual)!=set(expected_rows) or any(actual[k][0]!=v[0] or abs(actual[k][1]-v[1])>CENT for k,v in expected_rows.items()):
        raise ValueError("Other tracked identity valuation changed")
    return True

def receipt_contract(state,batch,serial,qty,rate,reason):
    q,rate=quantity(qty),quantity(rate)
    if q<=0 or rate<=0 or not isinstance(reason,str) or not reason.strip():
        raise ValueError("Positive explicit receipt rate and reason required")
    matches=[r for r in state["identities"] if (r["batch"],r["serial"])==(batch,serial)]
    if serial:
        if q!=1 or matches:
            raise ValueError("Serial excess must be an individually verified absent identity")
    elif not batch or len(matches)!=1 or matches[0]["rate"]!=rate:
        raise ValueError("Only existing homogeneous batch receipt rate is verified")
    return {"batch":batch,"serial":serial,"quantity":q,"rate":rate,"reason":reason.strip(),"value_delta":q*rate,
        "target_quantity":state["quantity"]+q,"target_stock_value":state["stock_value"]+q*rate,"posting_authorized":False}

def verify_receipt(before,contract,after,ledger_delta):
    if contract!=receipt_contract(before,contract["batch"],contract["serial"],contract["quantity"],contract["rate"],contract["reason"]):
        raise ValueError("Tracked receipt contract changed")
    return _verify_receipt_delta(before,contract,after,ledger_delta)

def new_identity_contract(state,batch,serial,qty,rate,reason):
    q,rate=quantity(qty),quantity(rate)
    if bool(batch)==bool(serial) or q<=0 or serial and q!=1 or rate<=0 or not isinstance(reason,str) or not reason.strip():
        raise ValueError("Exact new batch-only or serial-only receipt required")
    if any((r["batch"],r["serial"])==(batch,serial) for r in state["identities"]):
        raise ValueError("Identity already has local stock")
    return {"batch":batch,"serial":serial,"quantity":q,"rate":rate,"reason":reason.strip(),"value_delta":q*rate,
        "target_quantity":state["quantity"]+q,"target_stock_value":state["stock_value"]+q*rate,"posting_authorized":False}

def verify_new_identity_receipt(before,contract,after,ledger_delta):
    if contract!=new_identity_contract(before,contract["batch"],contract["serial"],contract["quantity"],contract["rate"],contract["reason"]):
        raise ValueError("New identity receipt contract changed")
    return _verify_receipt_delta(before,contract,after,ledger_delta)

def _verify_receipt_delta(before,contract,after,ledger_delta):
    if abs(quantity(ledger_delta)-contract["value_delta"])>CENT or abs(after["stock_value"]-contract["target_stock_value"])>CENT or after["quantity"]!=contract["target_quantity"]:
        raise ValueError(f"Tracked receipt quantity or value differs from contract: quantity {after['quantity']} expected {contract['target_quantity']}, stock value {after['stock_value']} expected {contract['target_stock_value']}, ledger delta {ledger_delta} expected {contract['value_delta']}")
    expected={(r["batch"],r["serial"]):(r["quantity"],r["value"]) for r in before["identities"]}
    k=(contract["batch"],contract["serial"])
    q,v=expected.get(k,(Decimal(0),Decimal(0)))
    expected[k]=(q+contract["quantity"],v+contract["value_delta"])
    actual={(r["batch"],r["serial"]):(r["quantity"],r["value"]) for r in after["identities"]}
    if set(actual)!=set(expected) or any(actual[k][0]!=v[0] or abs(actual[k][1]-v[1])>CENT for k,v in expected.items()):
        raise ValueError("Other tracked identity valuation changed")
    return True

def preview(state,candidate):
    """Price verified shortages only; excess cost must be explicitly reviewed."""
    rows=[]
    for r in candidate["identities"]:
        b,s=r["batch"],r["serial"]
        shortage,excess=quantity(r["shortage_qty"]),quantity(r["excess_qty"])
        if shortage:
            contract=shortage_contract(state,b,s,shortage)
            rows.append({"batch":b,"serial":s,"status":"Verified shortage estimate","contract":contract})
        elif excess:
            rows.append({"batch":b,"serial":s,"status":"Explicit excess valuation and identity approval required","contract":None})
        else:
            rows.append({"batch":b,"serial":s,"status":"No warehouse quantity adjustment","contract":None})
    return {"evidence_sha256":state["evidence_sha256"],"stock_value":state["stock_value"],"identities":rows,
        "posting_authorized":False}
