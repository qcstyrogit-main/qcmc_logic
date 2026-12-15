"""Bulk signed legacy projection for one untracked item.

Preserves the legacy per-location cutoff and attribution rules. It is not
a new historical accounting policy. The original operational reader remains
unchanged and is the reference for parity tests. No persistent cache.
"""
from collections import defaultdict
import frappe

COUNTS="""
with ranked_groups as (
    select coalesce(nullif(pcr.location,''),pcr.inventory_location) as loc,
        pcr.cost_acct_cnt,pcr.physical_count,
        coalesce(pcr.submitted_at,sr.modified) as counted_at,
        row_number() over (
          partition by pcr.item_code,pcr.warehouse,
            coalesce(nullif(pcr.location,''),pcr.inventory_location),
            coalesce(pcr.batch_no,''),coalesce(pcr.serial_no,''),
            coalesce(pcr.uom,''),coalesce(pcr.inventory_tag,'')
          order by coalesce(pcr.submitted_at,sr.modified) desc,pcr.idx desc
        ) as row_rank
    from `tabQCMC Physical Count Result` pcr
    join `tabStock Reconciliation` sr on sr.name=pcr.parent
    where sr.docstatus=1 and sr.custom_physical_count=1
      and pcr.item_code=%(item)s and pcr.warehouse=%(wh)s
      and coalesce(pcr.batch_no,'')='' and coalesce(pcr.serial_no,'')=''
), counts as (
    select loc,sum(coalesce(cast(replace(nullif(nullif(trim(cost_acct_cnt),''),'0.000000000'),',','') as decimal(21,9)),physical_count)) as qty,
        max(counted_at) as cutoff
    from ranked_groups where row_rank=1 group by loc
)
"""

def outgoing(warehouse,item):
    from qcmc_logic.warehouse_transfer_out_balance import get_out_movements as wt
    from qcmc_logic.stock_entry_out_balance import get_out_movements as se
    from qcmc_logic.delivery_note_pick_list import get_delivery_note_out_movements as dn
    return [reader(warehouse,item_code=item) for reader in (wt,dn,se)]

def balances(item,warehouse,locations,outbound):
    from qcmc_logic.api.stock_reconciliation import _safe_float,get_dimension_stock_balance
    from qcmc_logic.inventory_balance_v2 import quantity
    p={"item":item,"wh":warehouse}
    counts={r.loc:r for r in frappe.db.sql(COUNTS+"select * from counts where cutoff is not null",p,as_dict=True)}
    allocations={r.loc:r for r in frappe.db.sql(COUNTS+"""
        select l.actual_location as loc,sum(l.actual_qty) as qty,count(*) as row_count
        from `tabWarehouse Allocation Location` l
        join `tabStorage Allocation` a on a.name=l.parent
        left join counts c on c.loc=l.actual_location
        where a.docstatus=1 and a.status='Completed' and a.warehouse=%(wh)s
          and l.item_code=%(item)s and l.status='VERIFIED'
          and (c.cutoff is null or coalesce(a.completed_at,a.modified)>c.cutoff)
        group by l.actual_location
        """,p,as_dict=True)}
    movement={r.loc:r.qty for r in frappe.db.sql(COUNTS+"""
        select m.loc,sum(m.in_qty)-sum(m.out_qty) as qty
        from (
            select target_location as loc,quantity as in_qty,0 as out_qty,transferred_at
            from `tabLocation Transfer` where docstatus=1 and warehouse=%(wh)s and item_code=%(item)s
            union all
            select source_location,0,quantity,transferred_at
            from `tabLocation Transfer` where docstatus=1 and warehouse=%(wh)s and item_code=%(item)s
        ) m left join counts c on c.loc=m.loc
        where c.cutoff is null or m.transferred_at>c.cutoff
        group by m.loc
        """,p,as_dict=True)}
    receipts={r.loc:r.qty for r in frappe.db.sql(COUNTS+"""
        select s.location as loc,sum(s.actual_qty) as qty
        from `tabStock Ledger Entry` s left join counts c on c.loc=s.location
        where s.voucher_type='Purchase Receipt' and s.is_cancelled=0
          and s.warehouse=%(wh)s and s.item_code=%(item)s
          and (c.cutoff is null or s.posting_datetime>c.cutoff)
        group by s.location
        """,p,as_dict=True)}
    indexed=[]
    for source in outbound:
        grouped=defaultdict(list)
        for r in source: grouped[r["location"]].append(r)
        indexed.append(grouped)
    result={}
    for loc in locations:
        count=counts.get(loc)
        alloc=allocations.get(loc)
        cutoff=count.cutoff if count else None
        used_baseline=bool(count or (alloc and alloc.row_count))
        out=[]
        for source in indexed:
            out.append(sum(_safe_float(r["quantity"]) for r in source[loc]
                if (cutoff is None or r["movement_time"]>cutoff)
                and (used_baseline or r.get("ledger_location")!=loc)))
        if used_baseline:
            value=sum(_safe_float(x) for x in (count.qty if count else 0,
                alloc.qty if alloc else 0,movement.get(loc),receipts.get(loc),*out))
        else:
            value=_safe_float(get_dimension_stock_balance(item,warehouse,{"location":loc},
                batch_no=None,serial_no=None))+_safe_float(movement.get(loc))+out[0]+out[1]+out[2]
        result[loc]=quantity(value)
    return result
