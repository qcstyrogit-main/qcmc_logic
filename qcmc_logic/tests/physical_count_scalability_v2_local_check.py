"""Read-only local warehouse size and projection benchmark."""
from time import perf_counter
from unittest.mock import patch
import frappe
from qcmc_logic.inventory_balance_v2 import inspect_item,_candidate_locations
from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity

def run():
    if frappe.local.site!="erp.qcstyro.local":
        raise RuntimeError("Local only")
    wh=frappe.db.get_value("Stock Reconciliation","MAT-RECO-2026-00044","set_warehouse")
    rows=frappe.db.sql("select warehouse,count(distinct item_code) as items,count(*) as ledger_rows from "+chr(96)+"tabStock Ledger Entry"+chr(96)+" where is_cancelled=0 group by warehouse order by items desc limit 10",as_dict=True)
    item="EIEHB1BL50"
    original=frappe.db.sql
    def measure(fn):
        n=[0]
        def counted(*a,**k):
            n[0]+=1
            return original(*a,**k)
        t=perf_counter()
        with patch.object(frappe.db,"sql",side_effect=counted):
            v=fn()
        return v,{"seconds":round(perf_counter()-t,3),"sql_calls":n[0]}
    from qcmc_logic.inventory_balance_v2 import quantity,inspect_items
    from qcmc_logic.physical_count_full_scope_v2 import discover,MAX_ITEMS
    def legacy(item):
        return {loc:quantity(_current_inventory_quantity(item,wh,loc)) for loc in _candidate_locations(item,wh)}
    old,old_time=measure(lambda:legacy(item))
    v,timing=measure(lambda:inspect_item(item,wh))
    assert old==v["locations"],[(k,old.get(k),v["locations"].get(k)) for k in set(old)|set(v["locations"]) if old.get(k)!=v["locations"].get(k)]
    assert v["overallocated_qty"]==234000 and len(v["locations"])==120
    assert timing["sql_calls"]<old_time["sql_calls"]
    parity=[]
    ledger_items=frappe.db.sql("select distinct item_code from "+chr(96)+"tabStock Ledger Entry"+chr(96)+" where warehouse=%s and is_cancelled=0 order by item_code",(wh,))
    for (sku,) in ledger_items:
        meta=frappe.db.get_value("Item",sku,["has_batch_no","has_serial_no"],as_dict=True)
        if not meta or meta.has_batch_no or meta.has_serial_no: continue
        current=inspect_item(sku,wh)
        assert legacy(sku)==current["locations"],sku
        parity.append(sku)
    # Real Item records, read-only diagnostic projections. Most have no
    # stock history in this warehouse; this is not a populated load fixture.
    catalog=frappe.get_all("Item",filters={"is_stock_item":1,"disabled":0,"has_batch_no":0,"has_serial_no":0},
        pluck="name",order_by="name",limit_page_length=MAX_ITEMS)
    sizes=[50,100,MAX_ITEMS]
    scaling=[]
    for n in sorted(set(sizes)):
        codes=sorted(set([item]+catalog[:n-1]))
        if len(codes)!=n: continue
        values,stat=measure(lambda:inspect_items(wh,codes))
        assert set(values)==set(codes) and values[item]["locations"]==old
        scaling.append({"items":n,"location_pairs":sum(len(v["locations"]) for v in values.values()),**stat})
    try:
        discovered=discover(wh)
        scope={"candidates":len(discovered)}
    except ValueError as exc:
        scope={"blocked":str(exc)}
    return {"warehouse":wh,"largest_ledger_scopes":rows,"reference_item":item,
            "reference_locations":len(v["locations"]),"original_projection":old_time,
            "optimized_projection":timing,"parity_ledger_items":len(parity),"full_discovery":scope,"catalog_projection":scaling}
