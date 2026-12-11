"""Conservative tracked location attribution from exact native evidence.

No inferred serial splits, no write authority, no integration into operational
balance readers. Complete receipt attribution and explicitly identified
location-only transfers are supported; ambiguous history fails closed.
"""
from collections import defaultdict
from decimal import Decimal
import json
import frappe
from frappe.utils import get_datetime
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON
from qcmc_logic.physical_count_tracked_identity_v2 import native_facts,aggregate
from qcmc_logic.physical_count_checkpoint_v2 import _read,_table,_hash

def replay(facts,book,allocations,transfers,*,batch_required,serial_required,stock_uom):
    aggregate(facts,book,batch_required=batch_required,serial_required=serial_required)
    from qcmc_logic.physical_count_tracked_native_movement_v2 import match
    transfers=[dict(t) for t in transfers]
    consumed=match(facts,transfers,batch_required=batch_required,serial_required=serial_required,stock_uom=stock_uom)
    linked=defaultdict(list)
    ids=set()
    for a in allocations:
        if (a["name"] in ids or a["docstatus"]!=1 or a["parent_status"]!="Completed"
            or a["status"]!="VERIFIED" or a["stock_uom"]!=stock_uom or not a["actual_location"]
            or not a["completed_at"] or not quantity(a["actual_qty"]) or (quantity(a["actual_qty"])<0 and not a.get("verified_return_source"))):
            raise ValueError("Invalid or changed tracked allocation")
        ids.add(a["name"])
        linked[(a["source_doctype"],a["source_document"],a["source_row"])].append(a)
    events=defaultdict(list)
    seen=set()
    def event(time,b,s,loc,q):
        if not time or not loc: raise ValueError("Missing tracked movement location/time")
        events[get_datetime(time)].append(((b,s,loc),quantity(q)))
    for r in facts:
        if r["ledger"] in consumed:continue
        k=(r["voucher_type"],r["voucher_no"],r["source_row"])
        if not k[2] or k in seen: raise ValueError("Ambiguous tracked ledger source")
        seen.add(k)
        q=quantity(r["actual_qty"])
        matches=linked.pop(k,[])
        entries=[(str(e.get("batch") or ""),str(e.get("serial") or ""),quantity(e["qty"])) for e in r["entries"]]
        if q<0 and r.get("verified_return_source"):
            if len(matches)!=1 or matches[0].get("verified_return_source")!=r["verified_return_source"] or quantity(matches[0]["actual_qty"])!=q or len(entries)!=1 or r["location"]:
                raise ValueError("Supplier return physical attribution mismatch")
            b,s,n=entries[0]
            if b!=r["verified_return_source"]["batch"] or s or matches[0]["actual_location"]!=r["verified_return_source"]["location"]:
                raise ValueError("Supplier return identity mismatch")
            event(r["posting_datetime"],b,s,matches[0]["actual_location"],n)
            continue
        if q<0 and r.get("verified_outbound_location"):
            if matches or (r["location"] and r["location"]!=r["verified_outbound_location"]):
                raise ValueError("Outbound native location evidence disagrees")
            for b,s,n in entries:event(r["posting_datetime"],b,s,r["verified_outbound_location"],n)
            continue
        if r["location"]:
            if matches: raise ValueError("Duplicate dimensional and allocation attribution")
            # Do not claim outbound picks or other custom movements are
            # accounted for; only directly attributed native receipts qualify.
            if q<=0: raise ValueError("Tracked outbound attribution requires explicit verified identity")
            for b,s,n in entries:event(r["posting_datetime"],b,s,r["location"],n)
            continue
        if q<=0: raise ValueError("Tracked outbound attribution requires explicit verified identity")
        if not matches or abs(sum((quantity(a["actual_qty"]) for a in matches),Decimal(0))-q)>EPSILON:
            raise ValueError("Tracked receipt requires complete exact-source allocation")
        if any(get_datetime(a["completed_at"])<get_datetime(r["posting_datetime"]) for a in matches):
            raise ValueError("Allocation predates tracked receipt")
        locations={a["actual_location"] for a in matches}
        if any(a.get("identity_json") for a in matches):
            from qcmc_logic.physical_count_tracked_allocation_v2 import distribute
            for when,b,s,loc,n in distribute(entries,matches,batch_required=batch_required,serial_required=serial_required):
                event(when,b,s,loc,n)
        elif len(locations)==1:
            # All identities in a fully allocated native receipt go to the
            # same location, with no guessing of individual identity splits.
            when=max(get_datetime(a["completed_at"]) for a in matches)
            for b,s,n in entries:event(when,b,s,next(iter(locations)),n)
        elif not serial_required and len({b for b,s,n in entries})==1:
            b=entries[0][0]
            for a in matches:event(a["completed_at"],b,"",a["actual_location"],a["actual_qty"])
        else:
            raise ValueError("Ambiguous split tracked receipt; explicit identity allocation required")
    if linked: raise ValueError("Orphan tracked allocation")
    for t in transfers:
        if (t["docstatus"]!=1 or not t["transferred_at"] or t["uom"]!=stock_uom
            or not t["source_location"] or not t["target_location"] or t["source_location"]==t["target_location"]):
            raise ValueError("Unsupported or changed tracked location transfer")
        q=quantity(t["quantity"])
        batch=str(t.get("batch_no") or "")
        if q<=0 or bool(batch)!=batch_required:raise ValueError("Invalid tracked transfer identity")
        raw=t.get("serial_nos") or ""
        try:
            serials=json.loads(raw) if isinstance(raw,str) and raw.startswith("[") else str(raw).replace(",","\n").splitlines()
        except ValueError as exc:raise ValueError("Invalid serial transfer list") from exc
        if not isinstance(serials,list) or any(not isinstance(s,str) or not s.strip() for s in serials):
            raise ValueError("Invalid serial transfer list")
        serials=[s.strip() for s in serials]
        if serial_required and (len(serials)!=q or len(set(serials))!=len(serials)) or not serial_required and serials:
            raise ValueError("Serial transfer quantity or duplicate identity mismatch")
        for s,n in [(s,Decimal(1)) for s in serials] if serial_required else [("",q)]:
            when=t.get("native_movement_time",t["transferred_at"])
            event(when,batch,s,t["source_location"],-n)
            event(when,batch,s,t["target_location"],n)
    balances=defaultdict(Decimal)
    for when,group in sorted(events.items()):
        debits=defaultdict(Decimal)
        for key,q in group:
            if q<0:debits[key]-=q
        if any(balances[key]<q for key,q in debits.items()):
            raise ValueError("Tracked source identity unavailable or ambiguous movement ordering")
        for key,q in group:balances[key]+=q
        totals=defaultdict(Decimal)
        for (b,s,l),q in balances.items():
            if q<0:raise ValueError("Negative tracked location ownership")
            if s:totals[s]+=q
        if any(q not in (0,1) for q in totals.values()):
            raise ValueError("Serial ownership duplicated")
    if abs(sum(balances.values(),Decimal(0))-quantity(book))>EPSILON:
        raise ValueError("Tracked location totals differ from warehouse ledger")
    return {"warehouse_qty":quantity(book),"identity_balances":[{"batch":b,"serial":s,"location":l,"quantity":q}
        for (b,s,l),q in sorted(balances.items()) if q],"location_identity_verified":True,
        "diagnostic_only":True,"posting_authorized":False}

def inspect(item,warehouse,*,include_evidence=False):
    if frappe.local.site!="erp.qcstyro.local":raise frappe.PermissionError("Local tracked location audit only")
    from qcmc_logic import physical_count_reservation_v2 as registry
    registry._lock_warehouse(warehouse)
    facts,book,flags=native_facts(item,warehouse)
    p=(item,warehouse)
    # Legacy physical counts cannot be treated as identity movements.
    if frappe.db.sql("select c.name from "+_table("QCMC Physical Count Result")+" c join "+_table("Stock Reconciliation")
        +" s on s.name=c.parent where c.item_code=%s and c.warehouse=%s and s.docstatus in (1,2) limit 1",p):
        raise ValueError("Legacy tracked physical count history requires review")
    allocations=_read("select l.name,l.actual_location,l.actual_qty,l.status,a.docstatus,a.status as parent_status,"
        "a.completed_at,l.source_doctype,l.source_document,l.source_row,l.stock_uom,"
        +("l.custom_pcv2_identity_json" if frappe.get_meta("Warehouse Allocation Location").has_field("custom_pcv2_identity_json") else "null")
        +" as identity_json from "+_table("Warehouse Allocation Location")
        +" l join "+_table("Storage Allocation")+" a on a.name=l.parent where l.item_code=%s and a.warehouse=%s and a.docstatus in (1,2) order by l.name",p)
    from qcmc_logic.physical_count_tracked_publication_v2 import excluded_allocations
    from qcmc_logic.physical_count_commercial_reversal_v2 import excluded as commercial_excluded
    excluded=excluded_allocations(item,warehouse)|commercial_excluded(item,warehouse)
    if not excluded.issubset({a["name"] for a in allocations if a["docstatus"]==2}):
        raise ValueError("Tracked cancellation allocation evidence missing")
    allocations=[a for a in allocations if a["name"] not in excluded]
    # Only negative allocations gain new provenance keys; old positive
    # frozen history checksums remain identical.
    from qcmc_logic.physical_count_commercial_return_v2 import verify_return_fact
    for a in allocations:
        if quantity(a["actual_qty"])>=0:continue
        a["return_against_allocation"]=frappe.db.get_value("Warehouse Allocation Location",a["name"],"return_against_allocation")
        matches=[f for f in facts if (f["voucher_type"],f["voucher_no"],f["source_row"])==(a["source_doctype"],a["source_document"],a["source_row"])]
        if len(matches)!=1 or matches[0]["voucher_type"]!="Purchase Receipt" or matches[0].get("verified_return_source"):raise ValueError("Unverified negative tracked allocation")
        proof=verify_return_fact(matches[0],a,item,warehouse)
        a["verified_return_source"]=proof
        matches[0]["verified_return_source"]=proof
    transfers=_read("select name,docstatus,stock_entry,source_location,target_location,quantity,uom,batch_no,serial_nos,transferred_at from "
        +_table("Location Transfer")+" where item_code=%s and warehouse=%s and docstatus in (1,2) order by name",p)
    excluded_transfers=excluded_allocations(item,warehouse,transfers=True)
    if not excluded_transfers.issubset({t["name"] for t in transfers if t["docstatus"]==2}):
        raise ValueError("Tracked cancellation transfer evidence missing")
    transfers=[t for t in transfers if t["name"] not in excluded_transfers]
    # The linked document must be a submitted native Material Transfer,
    # not an arbitrary Stock Entry with an accidentally matching ledger.
    for t in transfers:
        if not t["stock_entry"]:continue
        d=frappe.get_doc("Stock Entry",t["stock_entry"])
        if d.docstatus!=1 or d.purpose!="Material Transfer" or d.stock_entry_type!="Material Transfer" or len(d.items)!=1:
            raise ValueError("Invalid linked native Material Transfer")
        row=d.items[0]
        native=[r for r in facts if r["voucher_type"]=="Stock Entry" and r["voucher_no"]==d.name]
        if row.item_code!=item or row.s_warehouse!=warehouse or row.t_warehouse!=warehouse or row.location!=t["source_location"] or row.to_location!=t["target_location"] or quantity(row.transfer_qty)!=quantity(t["quantity"]) or row.stock_uom!=t["uom"] or len(native)!=2 or any(r["source_row"]!=row.name for r in native):
            raise ValueError("Linked native transfer detail mismatch")
    from qcmc_logic.physical_count_tracked_native_movement_v2 import verify_material_issue
    linked_entries={t["stock_entry"] for t in transfers if t["stock_entry"]}
    for r in facts:
        if quantity(r["actual_qty"])<0 and r["voucher_type"]=="Stock Entry" and r["voucher_no"] not in linked_entries:
            loc=verify_material_issue(r,item,warehouse)
            if loc:r["verified_outbound_location"]=loc
    from qcmc_logic.physical_count_delivery_v2 import verify_fact as verify_delivery
    for r in facts:
        if quantity(r["actual_qty"])<0 and r["voucher_type"]=="Delivery Note":
            proof=verify_delivery(r,item,warehouse)
            r["verified_outbound_location"]=proof["location"]
            r["verified_delivery_pick"]=proof
    locations={r["location"] for r in facts if r["location"]}|{r["verified_outbound_location"] for r in facts if r.get("verified_outbound_location")}|{a["actual_location"] for a in allocations}|{t[k] for t in transfers for k in ("source_location","target_location")}
    for loc in locations:
        if not loc or not frappe.db.exists("Storage Location",{"name":loc,"custom_warehouse":warehouse,"disabled":0,"is_group":0}):
            raise ValueError("Invalid tracked Storage Location")
    uom=frappe.db.get_value("Item",item,"stock_uom")
    result=replay(facts,book,allocations,transfers,stock_uom=uom,**flags)
    evidence={"facts":facts,"allocations":allocations,"transfers":transfers,"book":book,"uom":uom,"flags":flags}
    # Preserve the existing baseline checksum for unaffected inventories.
    if excluded:evidence["audited_cancelled_allocations"]=sorted(excluded)
    if excluded_transfers:evidence["audited_cancelled_transfers"]=sorted(excluded_transfers)
    result["evidence_sha256"]=_hash(evidence)
    if include_evidence:result["movement_evidence"]=evidence
    return result
