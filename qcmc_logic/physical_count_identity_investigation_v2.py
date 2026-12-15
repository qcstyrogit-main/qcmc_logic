"""Quarantine observations outside the native count journal.

No native inventory or master data writes. Cross-warehouse evidence is
diagnostic, not proof of global absence under concurrency.
"""
import json
from decimal import Decimal
from uuid import uuid4
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic import physical_count_tracked_review_v2 as review
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_tracked_identity_v2 import native_facts,aggregate
from qcmc_logic.physical_count_tracked_review_plan_v2 import fmt
from qcmc_logic.inventory_balance_v2 import quantity
from qcmc_logic.patches.add_physical_count_v2_identity_investigation import OBSERVATION,DECISION

def schema_ready():
    return frappe.local.site=="erp.qcstyro.local" and all(frappe.db.exists("DocType",dt) for dt in (OBSERVATION,DECISION))

def _records(s):
    if not schema_ready():return [],[]
    rows=frappe.db.sql("select name,record_id,sequence_no,payload_json,payload_sha256,counter from "+journal._table(OBSERVATION)+
        " where capture_session=%s order by sequence_no limit 1001 for update",(s.name,),as_dict=True)
    if len(rows)>1000:raise ValueError("Identity observation limit exceeded")
    observations=[]
    for i,r in enumerate(rows,1):
        if r.sequence_no!=i or r.name!=r.record_id or r.counter!=s.actor or _digest(r.payload_json)!=r.payload_sha256:
            raise ValueError("Identity observation history integrity mismatch")
        p=json.loads(r.payload_json)
        if (p["record_id"],p["session_id"],p["counter"],p["baseline_sha256"])!=(r.name,s.name,s.actor,s.baseline_sha256):raise ValueError("Identity observation scope mismatch")
        observations.append(p)
    decisions=review._records(DECISION,s)
    ids={r["record_id"] for r in observations}
    if any(r["observation_id"] not in ids for r in decisions):raise ValueError("Orphan identity investigation decision")
    return observations,decisions

def _identity(v):
    if not isinstance(v,str) or len(v)>140 or v!=v.strip() or any(ord(c)<32 or ord(c)==127 for c in v):raise ValueError("Exact single identity required")
    return v

def observe(session_id,warehouse,record_id,batch,serial,location,qty,reason):
    s=journal._own(session_id,warehouse)
    if not schema_ready():raise ValueError("Identity investigation schema required")
    from qcmc_logic.physical_count_tracked_recovery_v2 import fenced
    if fenced(record_id):raise ValueError("Unknown observation intent was withdrawn")
    if s.capture_state!="Open":raise ValueError("Only open counts may report unknown identities")
    base=journal._base(s)
    journal.verify_current(base)
    b,t=_identity(batch),_identity(serial);q=quantity(qty)
    p=base["payload"]
    if bool(b)!=p["batch_required"] or bool(t)!=p["serial_required"] or q<=0 or t and q!=1 or location not in journal._locations(warehouse):raise ValueError("Invalid observed identity, quantity or location")
    if any((r["batch"].casefold(),r["serial"].casefold())==(b.casefold(),t.casefold()) or t and r["serial"].casefold()==t.casefold() for r in p["rows"]):raise ValueError("Known identity belongs in the count journal")
    obs,dec=_records(s)
    row={"record_id":journal._uuid(record_id),"session_id":s.name,"counter":s.actor,"baseline_sha256":s.baseline_sha256,
        "item":s.item,"warehouse":warehouse,"batch":b,"serial":t,"location":location,"qty":fmt(q),"reason":review._reason(reason)}
    if review._retry(obs,row):return {"record_id":row["record_id"],"replayed":True,"posting_authorized":False}
    if len(obs)>=1000:raise ValueError("Identity observation limit exceeded")
    if any(t and r["serial"].casefold()==t.casefold() or not t and r["batch"].casefold()==b.casefold() and r["location"]==location for r in obs):raise ValueError("Duplicate observed identity; investigate existing record")
    body=_serialize(row)
    frappe.get_doc({"doctype":OBSERVATION,"record_id":row["record_id"],"capture_session":s.name,"sequence_no":len(obs)+1,
        "payload_json":body,"payload_sha256":_digest(body),"counter":s.actor,"recorded_at":now_datetime()}).insert(ignore_permissions=True)
    return {"record_id":row["record_id"],"replayed":False,"posting_authorized":False}

def evidence(p):
    """Report only verified positive native balances, never infer acquisition."""
    b,t=p["batch"],p["serial"]
    batch=frappe.db.get_value("Batch",b,["name","item"],as_dict=True) if b else None
    serial=frappe.db.get_value("Serial No",t,["name","item_code","batch_no","warehouse"],as_dict=True) if t else None
    result={"batch_master":dict(batch) if batch else None,"serial_master":dict(serial) if serial else None,"positive_warehouses":0,
        "local_qty":"0","total_qty":"0","native_history_sha256":None,"posting_authorized":False}
    if (batch and (batch.name!=b or batch.item!=p["item"])) or (serial and (serial.name!=t or serial.item_code!=p["item"] or (b and serial.batch_no!=b))):
        result["status"]="Identity conflict"
    elif b and not batch or t and not serial:
        result["status"]="Unregistered identity"
    else:
        warehouses=frappe.db.sql("select distinct warehouse from "+journal._table("Stock Ledger Entry")+" where item_code=%s and is_cancelled=0 order by warehouse limit 101",(p["item"],),pluck=True)
        if len(warehouses)>100:raise ValueError("Cross-warehouse evidence limit exceeded")
        history=[];total=Decimal(0);local=Decimal(0);positive=0
        try:
            for wh in warehouses:
                facts,book,flags=native_facts(p["item"],wh)
                aggregate(facts,book,**flags)
                q=sum((quantity(e["qty"]) for f in facts for e in f["entries"] if (e.get("batch") or "",e.get("serial") or "")==(b,t)),Decimal(0))
                if q<0 or t and q not in (0,1):raise ValueError("Inconsistent native identity quantity")
                history.append({"warehouse":wh,"evidence_sha256":_digest(_serialize(facts)),"qty":fmt(q)})
                total+=q;positive+=int(q>0)
                if wh==p["warehouse"]:local=q
            result.update(positive_warehouses=positive,local_qty=fmt(local),total_qty=fmt(total),native_history_sha256=_digest(_serialize(history)))
            if t and total>1:result["status"]="Duplicate native serial ownership"
            elif total>0:result["status"]="Existing native stock"
            elif serial and serial.warehouse:result["status"]="Serial master ownership conflict"
            else:result["status"]="Registered without positive native balance"
        except ValueError as exc:
            result["status"]="Unverified native history";result["history_error"]=str(exc)
    # Master details and warehouse names are not exposed through the API.
    return result

def _manager(session_id,warehouse):
    actor=journal._access(warehouse,"Stock Manager");s=journal._row(session_id,warehouse)
    if s.actor==actor:raise frappe.PermissionError("Independent identity investigator required")
    if not schema_ready():raise ValueError("Identity investigation schema required")
    return actor,s

def _status(s):
    obs,dec=_records(s)
    latest={r["observation_id"]:r for r in dec}
    return obs,dec,latest

def investigate(session_id,warehouse):
    actor,s=_manager(session_id,warehouse)
    obs,dec,latest=_status(s)
    return {"session_id":s.name,"state":s.capture_state,"observations":[{"observation":p,"decision":{k:v for k,v in latest[p["record_id"]].items() if k!="evidence"} if p["record_id"] in latest else None,"evidence":_public_evidence(evidence(p))} for p in obs],
        "posting_authorized":False}

def _public_evidence(e):
    return {"status":e["status"],"positive_warehouses":e["positive_warehouses"],"local_qty":e["local_qty"],"total_qty":e["total_qty"],
        "evidence_sha256":_digest(_serialize(e)),"posting_authorized":False}

def decide(session_id,warehouse,record_id,observation_id,expected_evidence_sha256,decision,reason,*,proposed_rate=None,source_reference=None):
    actor,s=_manager(session_id,warehouse)
    if s.capture_state!="Open":raise ValueError("Identity investigation is sealed")
    journal.verify_current(journal._base(s))
    obs,dec,latest=_status(s)
    p=next((r for r in obs if r["record_id"]==journal._uuid(observation_id)),None)
    if not p:raise ValueError("Unknown observation")
    if decision not in ("Erroneous observation","Potential excess","Investigation required"):raise ValueError("Invalid investigation decision")
    rate=None;reference=None
    if decision=="Potential excess":
        rate=quantity(proposed_rate)
        if rate<=0:raise ValueError("Positive proposed rate required")
        rate=fmt(rate);reference=review._reason(source_reference)
    elif proposed_rate is not None or source_reference is not None:raise ValueError("Valuation evidence only for potential excess")
    record={"record_id":journal._uuid(record_id),"session_id":s.name,"reviewer":actor,"observation_id":p["record_id"],
        "evidence_sha256":expected_evidence_sha256,"decision":decision,"reason":review._reason(reason),"proposed_rate":rate,"source_reference":reference}
    # Exact retries acknowledge the original recorded decision even if evidence
    # subsequently changed. Finalization still revalidates the latest evidence.
    existing=next((r for r in dec if r["record_id"]==record["record_id"]),None)
    if existing:
        if {k:v for k,v in existing.items() if k!="evidence"}!=record:raise ValueError("Review UUID reused with different content")
        return {"record_id":record["record_id"],"replayed":True,"posting_authorized":False}
    e=evidence(p)
    if _digest(_serialize(e))!=expected_evidence_sha256:raise ValueError("Identity investigation evidence changed")
    if decision=="Potential excess" and e["status"] not in ("Unregistered identity","Registered without positive native balance"):
        raise ValueError("Existing or unverified identity ownership prevents excess proposal")
    record["evidence"]=e
    review._store(DECISION,s,record,dec)
    return {"record_id":record["record_id"],"replayed":False,"posting_authorized":False}

def seal_manifest(s,ids,*,validate_current=False):
    obs,dec,latest=_status(s)
    if not obs:return sorted(ids)
    for p in obs:
        r=latest.get(p["record_id"])
        if not r or r["decision"]!="Erroneous observation":raise ValueError("Unresolved unknown identity quarantine prevents finalization")
        if validate_current and _digest(_serialize(evidence(p)))!=r["evidence_sha256"]:
            raise ValueError("Identity investigation evidence changed; independent review required")
    return {"event_ids":sorted(ids),"identity_investigation_sha256":_digest(_serialize({"observations":obs,"decisions":dec}))}
