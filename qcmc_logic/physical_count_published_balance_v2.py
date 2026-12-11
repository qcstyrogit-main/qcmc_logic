"""Local pilot publication and read adapters.

A published checkpoint contains the complete final item distribution and the
movement evidence AFTER the native adjustment. New movements are replayed
exactly once. Never silently fall back to a legacy quantity for a covered SKU.
The closing path is still rollback-only; this flag is off by default.
"""
import json
from decimal import Decimal
import frappe
from frappe.utils import now_datetime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_checkpoint_v2 as checkpoint
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_close_v2 import load_audit
from qcmc_logic.physical_count_final_distribution_v2 import final_distribution
from qcmc_logic.inventory_balance_v2 import quantity,integrity,EPSILON
from qcmc_logic.patches.add_physical_count_v2_published_balance import DOCTYPE

def enabled():
    return (getattr(frappe.local,"site",None)=="erp.qcstyro.local" and registry._enabled()
        and str(frappe.conf.get("qcmc_physical_count_v2_published_balances",0)).lower() in ("1","true"))

def _table(name):
    return chr(96)+"tab"+name+chr(96)

def _rows(warehouse,item=None):
    query="select name,reconciliation,warehouse,item,published_at,payload_json,payload_sha256 from "+_table(DOCTYPE)+" where warehouse=%s"
    args=[warehouse]
    if item is not None:
        query+=" and item=%s";args.append(item)
    # Consistent order, current read after common warehouse lock.
    return frappe.db.sql(query+" order by published_at desc,name desc limit 10001 for update",args,as_dict=True)

def _decode(row):
    if _digest(row.payload_json)!=row.payload_sha256:
        raise ValueError("Published balance checksum mismatch")
    p=json.loads(row.payload_json)
    if any(p.get(k)!=row[k] for k in ("reconciliation","warehouse","item")) or p.get("published_at")!=str(row.published_at):
        raise ValueError("Published balance identity mismatch")
    if p["publication_id"]!=row.name or p["version"]!=1:
        raise ValueError("Unsupported publication identity")
    return p

def _check_parent(p):
    audit,plan=load_audit(p["reconciliation"])
    parent=frappe.db.get_value("Stock Reconciliation",p["reconciliation"],["docstatus","workflow_state","set_warehouse"],as_dict=True)
    if (not parent or parent.docstatus!=1 or parent.workflow_state!="Close Inventory"
        or parent.set_warehouse!=p["warehouse"] or audit.close_state!="Closed"
        or audit.plan_sha256!=p["audit_sha256"] or audit.warehouse!=p["warehouse"] or audit.native_voucher!=p["native_voucher"]
        or frappe.db.get_value(registry.DOCTYPE,p["reconciliation"],"reservation_state")!="Released"):
        raise ValueError("Published balance parent, audit or reservation invalid")
    from qcmc_logic.physical_count_close_v2 import voucher_references
    for ref in voucher_references(audit,plan):
        if frappe.db.get_value(ref["voucher_type"],ref["voucher_name"],"docstatus")!=1:
            raise ValueError("Published balance native adjustment is not submitted")
    rows=[r for r in plan["main_items"] if r["item_code"]==p["item"] and r["warehouse"]==p["warehouse"]]
    if len(rows)!=1:
        raise ValueError("Published balance item absent from close audit")
    row=rows[0]
    if quantity(row["target_qty"])!=quantity(p["warehouse_qty"]) or {l:quantity(q) for l,q in row["location_quantities"].items()}!={l:quantity(q) for l,q in p["locations"].items()}:
        raise ValueError("Publication differs from final audit distribution")

def publish(parent):
    """Called only from the authorized rollback-only close rehearsal."""
    from qcmc_logic.physical_count_close_rehearsal_v2 import authorized
    if not enabled() or not authorized(parent,"before_submit"):
        raise frappe.PermissionError("Publication requires authorized local closing rehearsal")
    wh=parent.set_warehouse
    registry._lock_warehouse(wh)
    distribution=final_distribution(parent.name)
    recorded=now_datetime()
    ids=[]
    for item,data in sorted(distribution["items"].items()):
        pid=_digest(_serialize([parent.name,wh,item]))
        facts=checkpoint.freeze(item,wh)
        body={"version":1,"publication_id":pid,"reconciliation":parent.name,"warehouse":wh,"item":item,
              "published_at":str(recorded),"audit_sha256":distribution["audit_sha256"],
              "native_voucher":distribution["native_voucher"],"warehouse_qty":data["target_qty"],
              "locations":data["locations"],"movement_checkpoint":facts}
        _check_parent(body)
        if frappe.db.exists(DOCTYPE,pid):
            raise ValueError("Final balance already published")
        encoded=_serialize(body)
        frappe.get_doc({"doctype":DOCTYPE,"publication_id":pid,"reconciliation":parent.name,"warehouse":wh,
            "item":item,"published_at":recorded,"payload_json":encoded,"payload_sha256":_digest(encoded)}).insert(ignore_permissions=True)
        ids.append(pid)
    return ids

def read(item,warehouse):
    if not enabled():
        return None
    registry._lock_warehouse(warehouse)
    rows=_rows(warehouse,item)
    if not rows:
        return None
    if len(rows)>10000 or (len(rows)>1 and rows[0].published_at==rows[1].published_at):
        raise ValueError("Ambiguous publication history")
    p=_decode(rows[0])
    from qcmc_logic.physical_count_cancel_rehearsal_v2 import DOCTYPE as RESTORE,restored_checkpoint
    if frappe.db.exists(RESTORE,p["publication_id"]):
        p=restored_checkpoint(p)
    else:
        _check_parent(p)
    from qcmc_logic.api.stock_reconciliation import _warehouse_ledger_balance
    uom=frappe.db.get_value("Item",item,["stock_uom","has_batch_no","has_serial_no"],as_dict=True)
    if not uom or uom.has_batch_no or uom.has_serial_no:
        raise ValueError("Published balance requires an untracked item")
    replay=checkpoint.replay(p["movement_checkpoint"],checkpoint.evidence(item,warehouse),
                             p["locations"],p["published_at"],uom.stock_uom,allow_pending_receipts=True)
    ledger=_warehouse_ledger_balance(item,warehouse)
    book=quantity(ledger.qty_after_transaction)
    if abs(quantity(p["warehouse_qty"])+replay.get("warehouse_delta",Decimal(0))-book)>EPSILON:
        raise ValueError("Published balance disagrees with warehouse ledger")
    state=integrity(book,replay["locations"])
    pending=replay.get("pending_receipt_qty",Decimal(0))
    if (state["negative_locations"] or book<0 or state["overallocated_qty"]>EPSILON
        or abs(state["unallocated_qty"]-pending)>EPSILON):
        raise ValueError("Published location distribution is inconsistent")
    if any(not frappe.db.exists("Storage Location",{"name":loc,"custom_warehouse":warehouse,"disabled":0,"is_group":0}) for loc in replay["locations"]):
        raise ValueError("Published balance contains invalid storage location")
    return {**state,"locations":replay["locations"],"publication":p["publication_id"],
            "valuation_rate":quantity(ledger.valuation_rate),"stock_uom":uom.stock_uom,
            "pending_receipts":replay.get("pending_receipts",[]),"pending_receipt_qty":pending,
            "diagnostic_only":True,"posting_authorized":False}

def all_published(warehouse):
    if not enabled():
        return {}
    registry._lock_warehouse(warehouse)
    rows=_rows(warehouse)
    if len(rows)>10000:
        raise ValueError("Publication history limit exceeded")
    return {item:read(item,warehouse) for item in sorted({r.item for r in rows})}

def overlay_report(warehouse,legacy):
    published=all_published(warehouse)
    if not published:
        return legacy
    result=[r for r in legacy if r.item_code not in published]
    for item,state in published.items():
        name=frappe.db.get_value("Item",item,"item_name") or item
        result.extend(frappe._dict(item_code=item,item_name=name,stock_uom=state["stock_uom"],
            warehouse=warehouse,location=loc,quantity=float(q))
            for loc,q in state["locations"].items() if q>EPSILON)
    return sorted(result,key=lambda r:(r.item_name or r.item_code,r.item_code,r.location))

def overlay_capacity(warehouse,legacy):
    published=all_published(warehouse)
    if not published:
        return legacy
    result={key:q for key,q in legacy.items() if key[0] not in published}
    for item,state in published.items():
        result.update({(item,loc,state["stock_uom"]):float(q) for loc,q in state["locations"].items() if q>EPSILON})
    return result
