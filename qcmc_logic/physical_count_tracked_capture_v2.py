"""Tracked count diagnostic baseline and identity-specific capture contract.

Separate from the operational journal: tracked events must never be
collapsed into the legacy item/location close plan. No writes or posting.
"""
from collections import defaultdict
from decimal import Decimal
from uuid import UUID
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest

def capture_baseline(item,warehouse,ownership,*,batch_required,serial_required,stock_uom):
    if not (batch_required or serial_required) or not ownership.get("location_identity_verified") or ownership.get("posting_authorized"):
        raise ValueError("Verified diagnostic tracked ownership required")
    if not isinstance(stock_uom,str) or not stock_uom.strip():
        raise ValueError("Stock UOM required")
    evidence=ownership.get("evidence_sha256")
    if not isinstance(evidence,str) or len(evidence)!=64 or any(c not in "0123456789abcdef" for c in evidence):
        raise ValueError("Tracked evidence checksum required")
    rows=[]
    keys=set();serials=set()
    for r in ownership["identity_balances"]:
        b,s,l=r["batch"],r["serial"],r["location"]
        q=quantity(r["quantity"])
        if not l or bool(b)!=batch_required or bool(s)!=serial_required or q<=0 or (serial_required and q!=1):
            raise ValueError("Invalid baseline identity")
        key=(b,s,l)
        if key in keys or s and s in serials:raise ValueError("Duplicate baseline identity")
        keys.add(key)
        if s:serials.add(s)
        rows.append({"batch":b,"serial":s,"location":l,"quantity":format(q.normalize(),"f")})
    if sum((quantity(r["quantity"]) for r in rows),Decimal(0))!=quantity(ownership["warehouse_qty"]):
        raise ValueError("Baseline tracked quantity mismatch")
    payload={"version":1,"item":item,"warehouse":warehouse,"stock_uom":stock_uom,
        "batch_required":bool(batch_required),"serial_required":bool(serial_required),"evidence_sha256":evidence,
        "rows":sorted(rows,key=lambda r:(r["batch"],r["serial"],r["location"])),"posting_authorized":False}
    return {"payload":payload,"sha256":_digest(_serialize(payload))}

def verify_baseline(baseline):
    p=baseline["payload"]
    if _digest(_serialize(p))!=baseline["sha256"] or p.get("version")!=1 or p.get("posting_authorized") is not False:
        raise ValueError("Tracked baseline checksum mismatch")
    return p

def replay(baseline,events,*,active_locations):
    p=verify_baseline(baseline)
    if not isinstance(events,(list,tuple)) or len(events)>10000:raise ValueError("Tracked capture event limit exceeded")
    if not (p["batch_required"] or p["serial_required"]):raise ValueError("Tracked baseline required")
    known={(r["batch"],r["serial"]) for r in p["rows"]}
    counts={};history={};outcomes=[]
    def fmt(n):return format(n.normalize(),"f")
    for raw in events:
        if not isinstance(raw,dict):raise ValueError("Invalid tracked capture")
        try:uid=str(UUID(str(raw["event_id"])))
        except (ValueError,TypeError,KeyError) as exc:raise ValueError("Valid event UUID required") from exc
        if raw.get("baseline_sha256")!=baseline["sha256"]:raise ValueError("Tracked baseline changed")
        if raw.get("item")!=p["item"] or raw.get("warehouse")!=p["warehouse"] or raw.get("uom")!=p["stock_uom"]:
            raise ValueError("Tracked capture item/warehouse/UOM mismatch")
        b,s,l=raw.get("batch",""),raw.get("serial",""),raw.get("location")
        if not isinstance(b,str) or not isinstance(s,str) or not isinstance(l,str) or l not in active_locations or (b,s) not in known:
            raise ValueError("Unknown tracked identity or location; investigate separately")
        q,prev=quantity(raw["quantity"]),quantity(raw["expected_previous"])
        action=raw.get("action");reason=raw.get("reason","")
        if not isinstance(reason,str) or len(reason)>2000 or action not in ("ADD","DEDUCT","RECOUNT") or q<0 or prev<0 or (action!="RECOUNT" and q==0) or (action=="RECOUNT" and not reason.strip()):
            raise ValueError("Invalid tracked quantity/action/reason")
        if p["serial_required"] and (q not in (0,1) or prev not in (0,1)):
            raise ValueError("Serial count must be zero or one in stock UOM")
        event={"event_id":uid,"baseline_sha256":baseline["sha256"],"item":p["item"],"warehouse":p["warehouse"],
            "location":l,"batch":b,"serial":s,"uom":p["stock_uom"],"action":action,
            "quantity":fmt(q),"expected_previous":fmt(prev),"reason":reason.strip()}
        digest=_digest(_serialize(event))
        if uid in history:
            if history[uid]["fingerprint"]!=digest:raise ValueError("Tracked event UUID reused with different content")
            outcomes.append({**history[uid],"replayed":True});continue
        key=(b,s,l);before=counts.get(key,Decimal(0))
        if before!=prev:raise ValueError("Tracked count changed; refresh")
        after=before+q if action=="ADD" else before-q if action=="DEDUCT" else q
        if after<0 or (p["serial_required"] and after not in (0,1)):
            raise ValueError("Invalid resulting tracked count")
        if s and after and any(k!=key and k[1]==s and n>0 for k,n in counts.items()):
            raise ValueError("Serial already counted at another location")
        counts[key]=after
        history[uid]={"event_id":uid,"fingerprint":digest,"current":fmt(after)}
        outcomes.append({**history[uid],"replayed":False})
    original={(r["batch"],r["serial"],r["location"]):quantity(r["quantity"]) for r in p["rows"]}
    details=[]
    for b,s,l in sorted(set(original)|set(counts)):
        k=(b,s,l);book=original.get(k,Decimal(0));actual=counts.get(k)
        details.append({"batch":b,"serial":s,"location":l,"baseline":fmt(book),"actual":None if actual is None else fmt(actual),
            "variance":None if actual is None else fmt(actual-book)})
    return {"details":details,"outcomes":outcomes,"missing_count":sum(r["actual"] is None for r in details),
        "diagnostic_only":True,"posting_authorized":False}

def inspect_baseline(item,warehouse):
    import frappe
    from qcmc_logic.physical_count_tracked_location_v2 import inspect
    if frappe.local.site!="erp.qcstyro.local":raise frappe.PermissionError("Local tracked capture only")
    meta=frappe.db.get_value("Item",item,["has_batch_no","has_serial_no","stock_uom"],as_dict=True)
    if not meta:raise ValueError("Unknown tracked item")
    return capture_baseline(item,warehouse,inspect(item,warehouse),batch_required=bool(meta.has_batch_no),
        serial_required=bool(meta.has_serial_no),stock_uom=meta.stock_uom)

def verify_current(baseline):
    p=verify_baseline(baseline)
    if inspect_baseline(p["item"],p["warehouse"])["sha256"]!=baseline["sha256"]:
        raise ValueError("Tracked baseline evidence changed; recapture required")
    return True
