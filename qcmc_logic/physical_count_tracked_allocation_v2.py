"""Exact identity allocation validation; no operational write authority."""
import json
from collections import defaultdict
from decimal import Decimal
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON

def parse(raw,batch_required,serial_required):
    try: rows=json.loads(raw) if isinstance(raw,str) else raw
    except (ValueError,TypeError) as exc:raise ValueError("Invalid explicit tracked allocation JSON") from exc
    if not isinstance(rows,list) or not rows or len(rows)>10000:
        raise ValueError("Explicit tracked identities required")
    identities=defaultdict(Decimal)
    for r in rows:
        if not isinstance(r,dict) or set(r)!={"batch","serial","quantity"}:
            raise ValueError("Invalid explicit tracked allocation identity")
        b,s=r["batch"],r["serial"]
        if not isinstance(b,str) or not isinstance(s,str) or b!=b.strip() or s!=s.strip() or bool(b)!=batch_required or bool(s)!=serial_required:
            raise ValueError("Invalid explicit batch/serial identity")
        q=quantity(r["quantity"])
        if q<=0 or (serial_required and q!=1) or (b,s) in identities:
            raise ValueError("Invalid or duplicate explicit identity quantity")
        identities[b,s]=q
    return dict(identities)

def distribute(entries,allocations,*,batch_required,serial_required):
    """All rows must explicitly account for the exact native identity multiset."""
    expected=defaultdict(Decimal)
    for b,s,q in entries:expected[b,s]+=quantity(q)
    total=defaultdict(Decimal)
    result=[]
    for a in allocations:
        identities=parse(a.get("identity_json"),batch_required,serial_required)
        if abs(sum(identities.values(),Decimal(0))-quantity(a["actual_qty"]))>EPSILON:
            raise ValueError("Explicit identity quantities differ from allocation row")
        for (b,s),q in identities.items():
            total[b,s]+=q
            result.append((a["completed_at"],b,s,a["actual_location"],q))
    if set(total)!=set(expected) or any(abs(total[k]-expected[k])>EPSILON for k in expected):
        raise ValueError("Explicit allocation identity totals differ from native receipt")
    return result
