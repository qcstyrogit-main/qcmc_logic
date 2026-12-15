"""Diagnostic identity-level tracked review. No inventory posting authority."""
from collections import defaultdict
from decimal import Decimal
from qcmc_logic.inventory_balance_v2 import quantity

def fmt(q):return format(quantity(q).normalize(),"f")
def key(row):return (row["batch"],row["serial"],row["location"])

def project(details,changes,*,locations,serial_required):
    rows={}
    for r in details:
        k=key(r)
        if k in rows:raise ValueError("Duplicate original identity")
        rows[k]={"batch":k[0],"serial":k[1],"location":k[2],
            "book":fmt(r["baseline"]),"original":None if r["actual"] is None else fmt(r["actual"]),
            "effective":None if r["actual"] is None else fmt(r["actual"])}
    identities={k[:2] for k in rows}
    for group in changes:
        seen=set()
        for ch in group:
            k=key(ch)
            if k in seen or k[:2] not in identities or k[2] not in locations:
                raise ValueError("Invalid or duplicate correction identity")
            seen.add(k)
            r=rows.setdefault(k,{"batch":k[0],"serial":k[1],"location":k[2],"book":"0","original":None,"effective":None})
            expected=ch["expected"]
            if expected is not None:expected=fmt(expected)
            if r["effective"]!=expected:raise ValueError("Effective count changed; refresh review")
            n=quantity(ch["corrected"])
            if n<0 or (serial_required and n not in (0,1)):raise ValueError("Invalid corrected quantity")
            r["effective"]=fmt(n)
        serials=defaultdict(Decimal)
        for r in rows.values():
            if r["serial"] and r["effective"] is not None:serials[r["serial"]]+=quantity(r["effective"])
        if any(q>1 for q in serials.values()):raise ValueError("Duplicate corrected serial ownership")
    result=[]
    for k,r in sorted(rows.items()):
        if r["effective"] is None:raise ValueError("Incomplete tracked count")
        r["variance"]=fmt(quantity(r["effective"])-quantity(r["book"]))
        result.append(r)
    return result

def plan(rows):
    """Net only within the exact identity; never offset different batches/serials."""
    groups=defaultdict(list)
    for r in rows:groups[(r["batch"],r["serial"])].append(r)
    result=[]
    for (b,s),rs in sorted(groups.items()):
        book=sum((quantity(r["book"]) for r in rs),Decimal(0))
        actual=sum((quantity(r["effective"]) for r in rs),Decimal(0))
        loss=sum((-quantity(r["variance"]) for r in rs if quantity(r["variance"])<0),Decimal(0))
        gain=sum((quantity(r["variance"]) for r in rs if quantity(r["variance"])>0),Decimal(0))
        if s and (book not in (0,1) or actual not in (0,1)):raise ValueError("Duplicate serial ownership")
        result.append({"batch":b,"serial":s,"book":fmt(book),"actual":fmt(actual),"delta":fmt(actual-book),
            "redistribution_qty":fmt(min(loss,gain)),"shortage_qty":fmt(max(loss-gain,Decimal(0))),
            "excess_qty":fmt(max(gain-loss,Decimal(0))),"location_changes":[{"location":r["location"],"delta":r["variance"]} for r in rs if quantity(r["variance"])],
            "native_candidate":"Material Issue" if loss>gain else "Material Receipt" if gain>loss else "Location redistribution" if gain else "None",
            "valuation_verified":False})
    return {"identities":result,"net_qty":fmt(sum((quantity(r["delta"]) for r in result),Decimal(0))),
        "shortage_qty":fmt(sum((quantity(r["shortage_qty"]) for r in result),Decimal(0))),
        "excess_qty":fmt(sum((quantity(r["excess_qty"]) for r in result),Decimal(0))),
        "redistribution_qty":fmt(sum((quantity(r["redistribution_qty"]) for r in result),Decimal(0))),
        "posting_authorized":False,"blockers":["TRACKED_NATIVE_POSTING_UNVERIFIED","NO_OPERATIONAL_RESERVATION","IDENTITY_VALUATION_UNVERIFIED"]}
