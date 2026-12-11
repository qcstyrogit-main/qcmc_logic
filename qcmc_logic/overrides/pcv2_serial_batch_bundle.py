"""Supply a sealed receipt's approved rate to native inward valuation.

Frappe v16 masks the child-table DB query used by ERPNext's inward
valuation. A masked currency value is coerced to zero. The normal native
algorithm already accepts a voucher row with valuation_rate; supply only
the rate of the exact server-authorized PCV2 receipt while it is posting.
For later native reposts, use checksum-bound persistent receipt evidence.
No user switch, global unmask, role change, ledger edit or public endpoint.
"""
import json
import frappe
from erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle import SerialandBatchBundle
from qcmc_logic.inventory_balance_v2 import quantity

def _published_rate(bundle):
    """Only native repost of an active, exact published inward receipt.

    Consistent read only: do not acquire a warehouse mutex after ERPNext
    has already acquired stock-ledger locks. Native posting and cancellation
    use their own transaction guards. Check the immutable release evidence.
    """
    from qcmc_logic import physical_count_tracked_publication_v2 as pub
    from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
    from qcmc_logic import physical_count_tracked_journal_v2 as journal
    from qcmc_logic.physical_count_baseline_v2 import _digest
    if not frappe.flags.through_repost_item_valuation or bundle.type_of_transaction!="Inward" or bundle.voucher_type!="Stock Entry" or not pub.schema_ready():
        return None
    from qcmc_logic.physical_count_session_v2 import _table
    rows=frappe.db.sql("select name,capture_session,item,warehouse,actor,payload_json,payload_sha256 from "+_table(pub.PUBLICATION)+" where item=%s and warehouse=%s limit 1001",(bundle.item_code,bundle.warehouse),as_dict=True)
    if len(rows)>1000:raise ValueError("Tracked repost evidence limit exceeded")
    matches=[]
    for r in rows:
        if _digest(r.payload_json)!=r.payload_sha256:raise ValueError("Tracked repost publication checksum mismatch")
        p=json.loads(r.payload_json)
        if (p["session_id"],p["item"],p["warehouse"],p["actor"])!=(r.capture_session,r.item,r.warehouse,r.actor) or r.name!=r.capture_session:
            raise ValueError("Tracked repost publication scope mismatch")
        legs=[p] if p.get("kind")=="receipt" else p.get("receipts",[]) if p.get("kind")=="mixed" else []
        for leg in legs:
            if leg["footprint"]["voucher"]==bundle.voucher_no:
                matches.append((r,p,leg,"receipt"))
        for leg in p.get("transfers",[]):
            if leg["footprint"]["stock_entry"]==bundle.voucher_no:
                matches.append((r,p,leg,"transfer"))
    if not matches:return None
    if len(matches)!=1:raise ValueError("Conflicting tracked repost receipt evidence")
    r,p,leg,kind=matches[0];f=leg["footprint"]
    if not p.get("persistent") or frappe.db.exists(pub.RESTORATION,r.name):
        raise ValueError("Tracked repost requires active persistent receipt")
    reservation=frappe.db.get_value(reserved.DOCTYPE,r.name,["capture_session","item","warehouse","reservation_state","released_by","released_at","release_reason"],as_dict=True)
    session=frappe.db.get_value(journal.SESSION,r.name,["item","warehouse","capture_state"],as_dict=True)
    if not reservation or (reservation.capture_session,reservation.item,reservation.warehouse,reservation.reservation_state,reservation.released_by,reservation.release_reason)!=(r.name,r.item,r.warehouse,"Released",r.actor,"Tracked close "+r.payload_sha256) or not reservation.released_at or not session or (session.item,session.warehouse,session.capture_state)!=(r.item,r.warehouse,"Finalized"):
        raise ValueError("Tracked repost reservation evidence mismatch")
    if kind=="transfer":
        return _published_transfer_rate(bundle,leg)
    if (bundle.name,bundle.voucher_detail_no,bundle.item_code,bundle.warehouse)!=(leg["bundle"],f["source_row"],f["item"],f["warehouse"]) or bundle.is_rejected or bundle.docstatus!=1 or bundle.is_cancelled:
        raise ValueError("Tracked repost bundle identity mismatch")
    if not bundle.entries or any((e.batch_no or "",e.serial_no or "")!=(f["batch"],f["serial"]) or e.is_cancelled or quantity(e.qty)<=0 for e in bundle.entries) or sum(quantity(e.qty) for e in bundle.entries)!=quantity(f["qty"]):
        raise ValueError("Tracked repost bundle quantity mismatch")
    rows=frappe.db.sql("select d.valuation_rate,d.basic_rate,d.transfer_qty,d.item_code,d.t_warehouse,d.expense_account,d.cost_center,d.s_warehouse,p.docstatus,p.purpose,p.company from "+_table("Stock Entry Detail")+" d join "+_table("Stock Entry")+" p on p.name=d.parent where d.name=%s and p.name=%s",(f["source_row"],f["voucher"]),as_dict=True)
    rate=quantity(f["rate"])
    if len(rows)!=1:raise ValueError("Tracked repost receipt row missing")
    d=rows[0]
    if rate<=0 or quantity(d.valuation_rate)!=rate or quantity(d.basic_rate)!=rate or quantity(d.transfer_qty)!=quantity(f["qty"]) or (d.item_code,d.t_warehouse,d.expense_account,d.cost_center,d.docstatus,d.purpose,d.company)!=(f["item"],f["warehouse"],f["expense_account"],f["cost_center"],1,"Material Receipt",bundle.company) or d.s_warehouse:
        raise ValueError("Tracked repost approved receipt rate mismatch")
    return rate

def _published_transfer_rate(bundle,leg):
    """Verify the exact audited native inward/outward transfer pair."""
    from qcmc_logic.physical_count_session_v2 import _table
    from qcmc_logic.physical_count_tracked_redistribution_publication_v2 import footprint
    f=leg["footprint"];q=quantity(f["qty"])
    ledger=leg["ledger"]
    if q<=0 or len(ledger)!=2:raise ValueError("Tracked transfer repost ledger evidence mismatch")
    outgoing,incoming=sorted(ledger,key=lambda x:quantity(x["actual_qty"]))
    value=quantity(incoming["stock_value_difference"])
    if quantity(outgoing["actual_qty"])!=-q or quantity(incoming["actual_qty"])!=q or value<0 or quantity(outgoing["stock_value_difference"])!=-value:
        raise ValueError("Tracked transfer repost quantity or value mismatch")
    if (bundle.name,bundle.voucher_detail_no,bundle.item_code,bundle.warehouse)!=(incoming["serial_and_batch_bundle"],f["row"],f["item"],f["warehouse"]) or bundle.is_rejected or bundle.docstatus!=1 or bundle.is_cancelled:
        raise ValueError("Tracked transfer repost bundle mismatch")
    d=frappe.get_doc("Stock Entry",f["stock_entry"]);t=frappe.get_doc("Location Transfer",f["location_transfer"])
    if d.docstatus!=1 or t.docstatus!=1 or d.company!=bundle.company or footprint(d,t)!=f:
        raise ValueError("Tracked transfer repost document mismatch")
    for ref in (outgoing,incoming):
        actual=frappe.db.sql("select name,actual_qty,stock_value_difference,serial_and_batch_bundle,voucher_detail_no,item_code,warehouse,location from "+_table("Stock Ledger Entry")+" where name=%s and voucher_type=%s and voucher_no=%s and is_cancelled=0",(ref["name"],"Stock Entry",f["stock_entry"]),as_dict=True)
        if len(actual)!=1 or any(actual[0][k]!=ref[k] for k in ("serial_and_batch_bundle","voucher_detail_no","item_code","warehouse","location")) or quantity(actual[0].actual_qty)!=quantity(ref["actual_qty"]) or quantity(actual[0].stock_value_difference)!=quantity(ref["stock_value_difference"]):
            raise ValueError("Tracked transfer repost ledger changed")
        b=bundle if ref is incoming else frappe.get_doc("Serial and Batch Bundle",ref["serial_and_batch_bundle"])
        if (b.item_code,b.warehouse,b.voucher_type,b.voucher_no,b.voucher_detail_no,b.docstatus)!=(f["item"],f["warehouse"],"Stock Entry",f["stock_entry"],f["row"],1) or b.is_cancelled or b.is_rejected:
            raise ValueError("Tracked transfer repost native bundle changed")
        if not b.entries or any((e.batch_no or "")!=f["batch"] or e.is_cancelled or quantity(e.qty)*quantity(ref["actual_qty"])<=0 for e in b.entries) or sorted(e.serial_no for e in b.entries if e.serial_no)!=sorted(f["serials"]) or sum(quantity(e.qty) for e in b.entries)!=quantity(ref["actual_qty"]):
            raise ValueError("Tracked transfer repost identity changed")
    rate=value/q
    persisted=frappe.db.sql("select valuation_rate from "+_table("Stock Entry Detail")+" where name=%s and parent=%s",(f["row"],f["stock_entry"]))
    if len(persisted)!=1 or quantity(persisted[0][0])!=rate:raise ValueError("Tracked transfer repost persisted rate mismatch")
    return rate

def _transfer_rate(bundle):
    from qcmc_logic.physical_count_tracked_redistribution_v2 import _ctx,authorization
    from qcmc_logic.physical_count_session_v2 import _table
    c=_ctx.get()
    if not c or c["method"]!="before_submit" or c["doc"].doctype!="Stock Entry" or bundle.voucher_type!="Stock Entry" or bundle.voucher_no!=c["doc"].name:return None
    d=c["doc"];m=c["move"];r=d.items[0];q=quantity(m["qty"])
    if (bundle.type_of_transaction,bundle.voucher_detail_no,bundle.item_code,bundle.warehouse,bundle.company)!=("Inward",r.name,c["item"],c["warehouse"],d.company) or bundle.is_rejected:
        raise ValueError("Reviewed transfer bundle footprint mismatch")
    if not authorization(d,"before_submit",{(c["warehouse"],c["item"],None)}):raise ValueError("Reviewed transfer authorization required")
    d.check_permission("submit")
    if not bundle.entries or any((e.batch_no or "",e.serial_no or "")!=(m["batch"],m["serial"]) or quantity(e.qty)<=0 for e in bundle.entries) or sum(quantity(e.qty) for e in bundle.entries)!=q:
        raise ValueError("Reviewed transfer bundle quantity mismatch")
    source=frappe.db.sql("select actual_qty,stock_value_difference,serial_and_batch_bundle from "+_table("Stock Ledger Entry")+" where voucher_type=%s and voucher_no=%s and voucher_detail_no=%s and item_code=%s and warehouse=%s and is_cancelled=0 and actual_qty<0",("Stock Entry",d.name,r.name,c["item"],c["warehouse"]),as_dict=True)
    rate=quantity(c["verified_rate"])
    if rate<0:raise ValueError("Reviewed transfer incoming valuation mismatch")
    # Native bundle construction occurs before the outgoing ledger exists.
    # During actual ledger posting verify the rate against the outgoing leg.
    if source:
        if len(source)!=1 or quantity(source[0].actual_qty)!=-q or not source[0].serial_and_batch_bundle or -quantity(source[0].stock_value_difference)!=q*rate:
            raise ValueError("Reviewed transfer outgoing ledger mismatch")
        persisted=frappe.db.sql("select valuation_rate from "+_table("Stock Entry Detail")+" where name=%s and parent=%s",(r.name,d.name))
        if len(persisted)!=1 or quantity(persisted[0][0])!=rate:raise ValueError("Reviewed transfer incoming valuation mismatch")
    return rate

class PCV2SerialandBatchBundle(SerialandBatchBundle):
    def set_incoming_rate_for_inward_transaction(self,row=None,save=False,prev_sle=None):
        from qcmc_logic.physical_count_tracked_receipt_rehearsal_v2 import _ctx,authorization
        ctx=_ctx.get()
        if ctx and ctx["method"]=="before_submit" and ctx["doc"].doctype=="Stock Entry":
            d=ctx["doc"];p=ctx["approval"]
            if self.voucher_type=="Stock Entry" and self.voucher_no==d.name:
                if len(d.items)!=1:raise ValueError("Exact reviewed receipt required")
                r=d.items[0]
                if (self.type_of_transaction,self.voucher_detail_no,self.item_code,self.warehouse,self.company)!=("Inward",r.name,p["item"],p["warehouse"],d.company) or self.is_rejected:
                    raise ValueError("Reviewed receipt bundle footprint mismatch")
                if not authorization(d,"before_submit",{(p["warehouse"],p["item"],None)}):
                    raise ValueError("Reviewed receipt authorization required")
                d.check_permission("submit")
                if len(self.entries)!=1 or (self.entries[0].batch_no or "",self.entries[0].serial_no or "",quantity(self.entries[0].qty))!=(p["batch"],p.get("serial",""),quantity(p["qty"])):
                    raise ValueError("Reviewed receipt bundle identity mismatch")
                # Exact row is freshly submitted in this same transaction.
                # Compare the real persisted value with the sealed approval,
                # not a masked display value. Never return the raw DB value.
                actual=frappe.db.sql("select valuation_rate from "+chr(96)+"tabStock Entry Detail"+chr(96)+" where name=%s and parent=%s and item_code=%s and t_warehouse=%s",(r.name,d.name,p["item"],p["warehouse"]))
                rate=quantity(p["rate"])
                if len(actual)!=1 or rate<=0 or quantity(actual[0][0])!=rate or quantity(r.valuation_rate)!=rate:
                    raise ValueError("Reviewed receipt persisted valuation mismatch")
                row=frappe._dict(valuation_rate=float(rate))
        elif not ctx:
            rate=_transfer_rate(self)
            if rate is None:rate=_published_rate(self)
            if rate is not None:
                if row and row.get("valuation_rate") and quantity(row.get("valuation_rate"))!=rate:
                    raise ValueError("Tracked repost supplied valuation mismatch")
                row=frappe._dict(valuation_rate=float(rate))
        return super().set_incoming_rate_for_inward_transaction(row=row,save=save,prev_sle=prev_sle)