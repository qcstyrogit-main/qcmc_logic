"""Cost Accounting review of sealed diagnostic tracked sessions."""
import json
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_tracked_journal_v2 as journal
from qcmc_logic.physical_count_tracked_capture_v2 import replay,verify_current
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_session_v2 import _table,_uuid
from qcmc_logic.physical_count_tracked_review_plan_v2 import project,plan,fmt
from qcmc_logic.patches.add_physical_count_v2_tracked_review import CORRECTION,DECISION

def _records(doctype,s):
    rows=frappe.db.sql("select name,record_id,sequence_no,payload_json,payload_sha256,reviewer from "+_table(doctype)+
        " where capture_session=%s order by sequence_no for update",(s.name,),as_dict=True)
    if len(rows)>1000:raise ValueError("Tracked review record limit exceeded")
    result=[]
    for i,r in enumerate(rows,1):
        if r.sequence_no!=i or r.name!=r.record_id or _digest(r.payload_json)!=r.payload_sha256 or r.reviewer==s.actor:
            raise ValueError("Tracked review history checksum or sequence mismatch")
        p=json.loads(r.payload_json)
        if p["record_id"]!=r.name or p["session_id"]!=s.name or p["reviewer"]!=r.reviewer:
            raise ValueError("Tracked review record identity mismatch")
        result.append(p)
    return result

def _context(session_id,warehouse):
    actor=journal._access(warehouse,"Stock Manager")
    s=journal._row(session_id,warehouse)
    if s.actor==actor:raise frappe.PermissionError("Independent tracked count reviewer required")
    events=journal._events(s);journal._sealed(s,events)
    base=journal._base(s)
    corrections=_records(CORRECTION,s)
    decisions=_records(DECISION,s)
    historical={r["location"] for r in base["payload"]["rows"]}|{e["location"] for e in events}
    historical.update(c["location"] for r in corrections for c in r["changes"])
    original=replay(base,events,active_locations=historical)["details"]
    rows=project(original,[c["changes"] for c in corrections],locations=historical,serial_required=base["payload"]["serial_required"])
    candidate=plan(rows)
    from qcmc_logic.physical_count_tracked_redistribution_plan_v2 import split
    candidate["identity_adjustments"]=split(candidate)
    current=True
    try:verify_current(base)
    except ValueError:current=False
    active=journal._locations(warehouse)
    if any(r["location"] not in active for r in rows):current=False
    if current:
        try:
            from qcmc_logic.physical_count_tracked_valuation_v2 import inspect,preview
            candidate["valuation_preview"]=preview(inspect(s.item,warehouse),candidate)
        except ValueError as exc:
            candidate["valuation_preview"]={"status":"Unverified","reason":str(exc),"posting_authorized":False}
    else:
        candidate["valuation_preview"]={"status":"Stale baseline","posting_authorized":False}
    basis={"session":s.name,"baseline":base["sha256"],"events":events,"corrections":corrections,"plan":candidate}
    manifest=json.loads(s.manifest_json)
    if isinstance(manifest,dict):basis["identity_investigation_sha256"]=manifest["identity_investigation_sha256"]
    digest=_digest(_serialize(basis))
    return actor,s,original,corrections,decisions,rows,candidate,current,digest

def review(session_id,warehouse):
    actor,s,original,corrections,decisions,rows,candidate,current,digest=_context(session_id,warehouse)
    latest=decisions[-1] if decisions else None
    return {"session_id":s.name,"item":s.item,"warehouse":warehouse,"counter":s.actor,"reviewer":actor,
        "baseline_current":current,"details":rows,"corrections":corrections,"decision_history":decisions,
        "plan":candidate,"plan_digest":digest,"review_status":("Stale" if not current or latest and latest["plan_digest"]!=digest else latest["decision"] if latest else "Pending"),
        "posting_authorized":False}

def _store(doctype,s,p,records):
    if len(records)>=1000:raise ValueError("Tracked review record limit exceeded")
    encoded=_serialize(p)
    if len(encoded.encode())>256*1024:raise ValueError("Review record too large")
    frappe.get_doc({"doctype":doctype,"record_id":p["record_id"],"capture_session":s.name,
        "sequence_no":len(records)+1,"payload_json":encoded,"payload_sha256":_digest(encoded),
        "reviewer":p["reviewer"],"recorded_at":now_datetime()}).insert(ignore_permissions=True)

def _reason(reason):
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:raise ValueError("Documented reason required")
    return reason.strip()

def _retry(records,p):
    for r in records:
        if r["record_id"]==p["record_id"]:
            if r!=p:raise ValueError("Review UUID reused with different content")
            return True
    return False

def correct(session_id,warehouse,record_id,expected_digest,changes,reason):
    actor,s,original,corrections,decisions,rows,candidate,current,digest=_context(session_id,warehouse)
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic import physical_count_tracked_zero_close_v2 as zero
    if zero.exists(s.name) or pub.schema_ready() and frappe.db.exists(pub.PUBLICATION,s.name):raise ValueError("Published tracked review is sealed")
    if not isinstance(changes,list) or not 1<=len(changes)<=100:raise ValueError("Expected 1–100 correction rows")
    normalized=[]
    for ch in changes:
        if not isinstance(ch,dict) or set(ch)!={"batch","serial","location","expected","corrected"} or any(not isinstance(ch[k],str) for k in ("batch","serial","location")):
            raise ValueError("Invalid correction fields")
        normalized.append({**ch,"expected":None if ch["expected"] is None else fmt(ch["expected"]),"corrected":fmt(ch["corrected"])})
    p={"record_id":_uuid(record_id),"session_id":s.name,"reviewer":actor,"expected_digest":expected_digest,
        "changes":normalized,"reason":_reason(reason)}
    if _retry(corrections,p):return {"record_id":p["record_id"],"replayed":True}
    if not current or expected_digest!=digest:raise ValueError("Tracked review preview stale")
    locations=journal._locations(warehouse)
    project(original,[r["changes"] for r in corrections]+[normalized],locations=locations,
        serial_required=journal._base(s)["payload"]["serial_required"])
    _store(CORRECTION,s,p,corrections)
    return {"record_id":p["record_id"],"replayed":False}

def decide(session_id,warehouse,record_id,expected_digest,decision,reason):
    actor,s,original,corrections,decisions,rows,candidate,current,digest=_context(session_id,warehouse)
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic import physical_count_tracked_zero_close_v2 as zero
    if zero.exists(s.name) or pub.schema_ready() and frappe.db.exists(pub.PUBLICATION,s.name):raise ValueError("Published tracked review is sealed")
    if decision not in ("Reviewed","Investigation Required"):raise ValueError("Invalid diagnostic review decision")
    p={"record_id":_uuid(record_id),"session_id":s.name,"reviewer":actor,"plan_digest":expected_digest,
        "decision":decision,"reason":_reason(reason)}
    if _retry(decisions,p):return {"record_id":p["record_id"],"replayed":True}
    if not current or expected_digest!=digest:raise ValueError("Tracked review preview stale")
    _store(DECISION,s,p,decisions)
    return {"record_id":p["record_id"],"replayed":False,"posting_authorized":False}
