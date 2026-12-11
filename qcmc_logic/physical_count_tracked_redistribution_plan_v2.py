"""Deterministic same-identity redistribution and residual adjustment planning."""
from decimal import Decimal
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_tracked_review_plan_v2 import fmt

def split(plan):
    moves=[];shortages=[];excesses=[];seen=set()
    for row in sorted(plan["identities"],key=lambda r:(r["batch"],r["serial"])):
        b,s=row["batch"],row["serial"]
        if (b,s) in seen:raise ValueError("Duplicate adjustment identity")
        seen.add((b,s))
        losses=[];gains=[];locations=set()
        for ch in sorted(row["location_changes"],key=lambda r:r["location"]):
            l=ch["location"];q=quantity(ch["delta"])
            if not l or l in locations or not q or s and abs(q)!=1:raise ValueError("Invalid identity location delta")
            locations.add(l)
            (losses if q<0 else gains).append([l,abs(q)])
        i=j=0
        moved=Decimal(0)
        while i<len(losses) and j<len(gains):
            q=min(losses[i][1],gains[j][1])
            moves.append({"batch":b,"serial":s,"source":losses[i][0],"target":gains[j][0],"qty":fmt(q)})
            moved+=q;losses[i][1]-=q;gains[j][1]-=q
            if not losses[i][1]:i+=1
            if not gains[j][1]:j+=1
        if moved!=quantity(row["redistribution_qty"]) or sum((q for l,q in losses),Decimal(0))!=quantity(row["shortage_qty"]) or sum((q for l,q in gains),Decimal(0))!=quantity(row["excess_qty"]):
            raise ValueError("Identity adjustment totals mismatch")
        shortages.extend({"batch":b,"serial":s,"location":l,"qty":fmt(q)} for l,q in losses if q)
        excesses.extend({"batch":b,"serial":s,"location":l,"qty":fmt(q)} for l,q in gains if q)
    return {"transfers":moves,"shortages":shortages,"excesses":excesses,"posting_authorized":False}
