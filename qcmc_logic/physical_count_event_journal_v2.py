"""Internal V2 event journal. Not exposed to Scanner or ERP UI yet."""
from uuid import uuid4
import json

import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic.physical_count_baseline_v2 import _serialize, _digest
from qcmc_logic.physical_count_transactions_v2 import CountIdentity, normalize_event, apply_batch
from qcmc_logic.patches.add_physical_count_v2_event import DOCTYPE


def _normalize(identity, raw):
    item = frappe.get_doc("Item", identity.item)
    if item.disabled or not item.is_stock_item:
        raise ValueError("Active stock item required")
    if item.has_batch_no or item.has_serial_no or identity.batch:
        raise ValueError("Tracked item journal integration not implemented")
    if not frappe.db.exists("Storage Location", {"name":identity.location,
                    "custom_warehouse":identity.warehouse,"disabled":0,"is_group":0}):
        raise ValueError("Active leaf Storage Location required")
    factors = {item.stock_uom:1}
    for row in item.uoms:
        if row.uom != item.stock_uom:
            factors[row.uom] = row.conversion_factor
    def whole(uom):
        return bool(frappe.db.get_value("UOM",uom,"must_be_whole_number"))
    event=normalize_event(raw, stock_uom=item.stock_uom, factors=factors,
                           whole_stock=whole(item.stock_uom), whole_input=whole(raw.get("uom")))
    capture=event.get("package_capture")
    if capture and capture["raw_barcode"].split(";")[0].strip()!=identity.item:
        raise ValueError("Packing label item mismatch")
    return event


def record(reconciliation, warehouse, entries, *, preview=False, expected_preview=None):
    """Append normalized events with serialized replay and no internal commit.

    Only an empty legacy detail table is supported. Actor role separation and
    source authentication must be implemented before exposing this interface.
    """
    registry._require_enabled()
    if not isinstance(entries,(tuple,list)) or not 1 <= len(entries) <= 500:
        raise ValueError("Expected 1–500 events")
    savepoint="pcv2_event_"+uuid4().hex
    frappe.db.savepoint(savepoint)
    try:
        registry._lock_warehouse(warehouse)
        active=[r for r in registry._active_rows(warehouse) if r.reconciliation==reconciliation]
        if len(active)!=1:
            raise ValueError("Active reservation required")
        scope=registry._read_scope(active[0])
        table=lambda name:chr(96)+"tab"+name+chr(96)
        rows=frappe.db.sql("select docstatus, workflow_state, set_warehouse, custom_physical_count from "
            +table("Stock Reconciliation")+" where name=%s for update",(reconciliation,),as_dict=True)
        if not rows or rows[0].docstatus!=0 or rows[0].workflow_state!="Draft" or not rows[0].custom_physical_count or rows[0].set_warehouse!=warehouse:
            raise ValueError("Open Draft Physical Count required")
        doc=frappe.get_doc("Stock Reconciliation",reconciliation)
        doc.check_permission("write")
        if frappe.db.sql("select name from "+table("QCMC Physical Count Result")+" where parent=%s limit 1 for update",(reconciliation,)):
            raise ValueError("Legacy count rows cannot be mixed with V2 journal")
        previous=frappe.db.sql("select event_id,event_json,event_sha256,sequence_no from "
            +table(DOCTYPE)+" where reconciliation=%s order by sequence_no for update",
            (reconciliation,),as_dict=True)
        balances,history={},{}
        for seq,row in enumerate(previous,1):
            if row.sequence_no!=seq or _digest(row.event_json)!=row.event_sha256:
                raise ValueError("Journal sequence or checksum mismatch")
            payload=json.loads(row.event_json)
            identity=CountIdentity(**payload["identity"])
            event=payload["event"]
            if event["event_id"]!=row.event_id:
                raise ValueError("Journal identity mismatch")
            balances,history,_=apply_batch([(identity,event)],balances,history,scope)
        normalized, outcomes, errors, preview_rows = [], [], [], []
        for index, entry in enumerate(entries, 1):
            try:
                identity=CountIdentity(**entry["identity"])
                event=_normalize(identity,entry["event"])
                balances,history,result=apply_batch([(identity,event)],balances,history,scope)
                normalized.append((identity,event))
                outcomes.extend(result)
                preview_rows.append({**result[0],"row":index,"identity":identity.__dict__,
                                     "stock_uom":event["stock_uom"]})
            except (ValueError, TypeError, KeyError, frappe.DoesNotExistError) as exc:
                if not preview:
                    raise
                errors.append({"row":index,"message":str(exc)})
        sequence=len(previous)
        digest=_digest(_serialize({"reconciliation":reconciliation,"actor":frappe.session.user,
            "sequence":sequence,"events":[{"identity":i.__dict__,"event":e} for i,e in normalized],
            "errors":errors,"outcomes":outcomes}))
        if preview:
            return {"preview_digest":digest,"errors":errors,"outcomes":preview_rows,
                    "valid":not errors,"event_count":sequence}
        if expected_preview is not None and digest!=expected_preview:
            raise ValueError("Preview is stale or changed; preview again")

        for (identity,event),outcome in zip(normalized,outcomes):
            if outcome["replayed"]:
                continue
            sequence+=1
            encoded=_serialize({"identity":identity.__dict__,"event":event})
            frappe.get_doc({"doctype":DOCTYPE,"event_id":event["event_id"],
                "reconciliation":reconciliation,"event_json":encoded,
                "event_sha256":_digest(encoded),"recorded_by":frappe.session.user,
                "recorded_at":now_datetime(),"sequence_no":sequence}).insert(ignore_permissions=True)
        return {"outcomes":outcomes,"event_count":sequence,
                "balances":[{"identity":key.__dict__,"quantity":str(value)} for key,value in balances.items()]}
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
