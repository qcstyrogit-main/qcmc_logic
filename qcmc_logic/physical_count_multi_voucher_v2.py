"""Internal multi-voucher close audit. No public posting endpoint.

A plan partitions changed items by valuation-aware native method. Each
submitted document is verified against its complete partition and linked
immutably to the close audit. The caller owns permissions and warehouse locks.
"""
import json
from decimal import Decimal
from uuid import uuid4
import frappe
from frappe.utils import now_datetime
from qcmc_logic.inventory_balance_v2 import quantity,EPSILON
from qcmc_logic.physical_count_baseline_v2 import _serialize,_digest
from qcmc_logic.physical_count_fifo_adjustment_v2 import adjustment,verify
from qcmc_logic.physical_count_fifo_v2 import inspect_fifo
from qcmc_logic.patches.add_physical_count_v2_native_voucher import DOCTYPE

METHODS={"Stock Reconciliation":"Stock Reconciliation","Material Issue":"Stock Entry","Material Receipt":"Stock Entry"}

def groups(plan):
    from qcmc_logic.physical_count_close_v2 import native_rows
    native_rows(plan)
    if plan.get("native_voucher_mode")!="multi":
        raise ValueError("Explicit multi-voucher plan required")
    result={}
    for row in plan["main_items"]:
        delta=quantity(row["warehouse_delta"])
        method=row.get("native_method")
        if abs(delta)<=EPSILON:
            if method is not None: raise ValueError("Zero-net row cannot post")
            continue
        if method not in METHODS:
            raise ValueError("Unsupported native adjustment method")
        if method=="Material Issue" and delta>=0 or method=="Material Receipt" and delta<=0:
            raise ValueError("Wrong native adjustment direction")
        if method!="Stock Reconciliation":
            contract=row.get("fifo_contract")
            if not contract: raise ValueError("FIFO layer contract required")
            expected=adjustment(contract["before"],delta,receipt_rate=contract.get("receipt_rate"),reason=contract.get("receipt_rate_reason"))
            if _serialize(expected)!=_serialize(contract):
                raise ValueError("Invalid FIFO layer contract")
            if quantity(contract["before"]["quantity"])!=quantity(row["current_qty"]):
                raise ValueError("FIFO contract quantity differs from plan")
            if quantity(contract["value_delta"])!=quantity(row["estimated_value_delta"]):
                raise ValueError("FIFO contract value differs from plan")
        result.setdefault(method,[]).append(row)
    return result

def verify_document(method,doc,rows):
    if doc.doctype!=METHODS[method] or doc.docstatus!=1:
        raise ValueError("Submitted native document required")
    if method!="Stock Reconciliation" and (doc.purpose!=method or doc.stock_entry_type!=method):
        raise ValueError("Native Stock Entry purpose mismatch")
    if method=="Stock Reconciliation" and doc.custom_physical_count:
        raise ValueError("Native adjustment cannot be a Physical Count")
    expected={r["item_code"]:r for r in rows}
    for item in expected:
        meta=frappe.db.get_value("Item",item,["valuation_method","has_batch_no","has_serial_no"],as_dict=True)
        if not meta or meta.has_batch_no or meta.has_serial_no or meta.valuation_method!=("Moving Average" if method=="Stock Reconciliation" else "FIFO"):
            raise ValueError("Native adjustment valuation method or identity mismatch")
    if len(expected)!=len(doc.items) or {r.item_code for r in doc.items}!=set(expected):
        raise ValueError("Native voucher item footprint mismatch")
    for r in doc.items:
        row=expected[r.item_code]
        wh=row["warehouse"]
        if method=="Stock Reconciliation":
            if r.warehouse!=wh or quantity(r.qty)!=quantity(row["target_qty"]):
                raise ValueError("Native absolute quantity differs from plan")
        else:
            if (r.s_warehouse if method=="Material Issue" else r.t_warehouse)!=wh or (r.t_warehouse if method=="Material Issue" else r.s_warehouse):
                raise ValueError("Native movement warehouse differs from plan")
            if abs(quantity(r.transfer_qty)-abs(quantity(row["warehouse_delta"])))>EPSILON:
                raise ValueError("Native movement quantity differs from plan")
    ledger=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":doc.doctype,"voucher_no":doc.name,"is_cancelled":0},
        fields=["item_code","warehouse","actual_qty","qty_after_transaction","stock_value_difference"])
    if len(ledger)!=len(expected) or {r.item_code for r in ledger}!=set(expected):
        raise ValueError("Native ledger footprint mismatch")
    for r in ledger:
        row=expected[r.item_code]
        if r.warehouse!=row["warehouse"] or abs(quantity(r.qty_after_transaction)-quantity(row["target_qty"]))>EPSILON:
            raise ValueError("Native ledger quantity differs from plan")
        if abs(quantity(r.stock_value_difference)-quantity(row["estimated_value_delta"]))>Decimal("0.01"):
            raise ValueError("Native ledger value differs from plan")
        if method!="Stock Reconciliation":
            if quantity(r.actual_qty)!=quantity(row["warehouse_delta"]):
                raise ValueError("Native ledger movement differs from plan")
            verify(row["fifo_contract"],inspect_fifo(r.item_code,r.warehouse),r.stock_value_difference)
    gl=frappe.get_all("GL Entry",filters={"voucher_type":doc.doctype,"voucher_no":doc.name,"is_cancelled":0},
        fields=["account","cost_center","debit","credit"])
    if abs(sum((quantity(r.debit)-quantity(r.credit) for r in gl),Decimal(0)))>Decimal("0.01"):
        raise ValueError("Native GL is unbalanced")
    if frappe.db.get_value("Company",doc.company,"enable_perpetual_inventory"):
        from collections import defaultdict
        def totals(entries):
            result=defaultdict(lambda:Decimal(0))
            for r in entries:
                result[(r.get("account"),r.get("cost_center") or "")]+=quantity(r.get("debit") or 0)-quantity(r.get("credit") or 0)
            return result
        expected_gl=totals(doc.get_gl_entries(doc.get_inventory_account_map()) if doc.doctype=="Stock Entry" else doc.get_gl_entries())
        actual_gl=totals(gl)
        if any(abs(expected_gl[k]-actual_gl[k])>Decimal("0.01") for k in set(expected_gl)|set(actual_gl)):
            raise ValueError("Native GL account totals differ from ERPNext calculation")
    return True

def _manifest_payload(reconciliation,plan_sha,sequence,method,name,pick):
    return {"reconciliation":reconciliation,"plan_sha256":plan_sha,"sequence_no":sequence,
        "method":method,"voucher_type":METHODS[method],"voucher_name":name,"pick_list":pick}

def save(reconciliation,warehouse,plan,documents):
    """Persist complete submitted voucher set and base close audit atomically."""
    from qcmc_logic.patches.add_physical_count_v2_close_audit import DOCTYPE as AUDIT
    expected=groups(plan)
    if set(documents)!=set(expected):
        raise ValueError("Incomplete native voucher set")
    if any(r["warehouse"]!=warehouse for r in plan["main_items"]):
        raise ValueError("Plan warehouse mismatch")
    if frappe.db.exists(AUDIT,reconciliation):
        raise ValueError("Close audit already exists")
    encoded=_serialize(plan);digest=_digest(encoded)
    # Caller supplies the order in which documents were actually submitted.
    for sequence,(method,doc) in enumerate(documents.items(),1):
        verify_document(method,doc,expected[method])
        pick=doc.get("pick_list") or None if method=="Material Issue" else None
        payload=_manifest_payload(reconciliation,digest,sequence,method,doc.name,pick)
        body=_serialize(payload)
        frappe.get_doc({"doctype":DOCTYPE,"voucher_key":_digest(_serialize([doc.doctype,doc.name])),
            "reconciliation":reconciliation,"sequence_no":sequence,"voucher_type":doc.doctype,"voucher_name":doc.name,
            "plan_sha256":digest,"payload_json":body,"payload_sha256":_digest(body)}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype":AUDIT,"reconciliation":reconciliation,"warehouse":warehouse,
        "closed_at":now_datetime(),"closed_by":frappe.session.user,"plan_json":encoded,
        "plan_sha256":digest,"close_state":"Closed"}).insert(ignore_permissions=True)
    return reconciliation

def references(audit,plan):
    expected=groups(plan)
    rows=frappe.get_all(DOCTYPE,filters={"reconciliation":audit.reconciliation},
        fields=["name","sequence_no","voucher_type","voucher_name","plan_sha256","payload_json","payload_sha256"],order_by="sequence_no asc",limit_page_length=4)
    if len(rows)!=len(expected):
        raise ValueError("Incomplete native voucher manifest")
    seen=set();result=[]
    for seq,r in enumerate(rows,1):
        if r.sequence_no!=seq or r.plan_sha256!=audit.plan_sha256 or _digest(r.payload_json)!=r.payload_sha256:
            raise ValueError("Native voucher manifest checksum or sequence mismatch")
        p=json.loads(r.payload_json);method=p["method"]
        if method not in expected or method in seen or p!=_manifest_payload(audit.reconciliation,audit.plan_sha256,seq,method,r.voucher_name,p["pick_list"]):
            raise ValueError("Native voucher manifest identity mismatch")
        if r.voucher_type!=METHODS[method] or r.name!=_digest(_serialize([r.voucher_type,r.voucher_name])):
            raise ValueError("Native voucher key mismatch")
        seen.add(method);result.append(p)
    return result

def execute(reconciliation,warehouse,plan,post,finalize):
    """Atomic internal primitive; no commit, no workflow bypass."""
    if frappe.local.site!="erp.qcstyro.local":
        raise frappe.PermissionError("Multi-voucher primitive is ERP-Local only")
    sp="pcv2_multi_"+uuid4().hex
    frappe.db.savepoint(sp)
    try:
        expected=groups(plan)
        # Capture zero-net FIFO queues as well as changed SKU contracts.
        unchanged={}
        for row in plan["main_items"]:
            sku,wh=row["item_code"],row["warehouse"]
            if row["native_method"] is None and frappe.db.get_value("Item",sku,"valuation_method")=="FIFO":
                unchanged[(sku,wh)]=inspect_fifo(sku,wh)
        docs={}
        for method in ("Stock Reconciliation","Material Issue","Material Receipt"):
            if method in expected:
                docs[method]=post(method,expected[method])
        save(reconciliation,warehouse,plan,docs)
        finalize(plan,docs)
        for (sku,wh),before in unchanged.items():
            if inspect_fifo(sku,wh)!=before:
                raise ValueError("Zero-net FIFO queue changed")
        return {m:d.name for m,d in docs.items()}
    except Exception:
        frappe.db.rollback(save_point=sp)
        raise
