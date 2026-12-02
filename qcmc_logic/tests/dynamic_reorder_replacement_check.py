"""Local-only native MR supersession rehearsal with transaction-rolled-back fixtures.

The partially fulfilled case simulates received stock and ordered quantity;
actual MR insertion, submission, native close, and savepoint rollback are real.
Never run against production.
"""
import frappe


def run():
    assert frappe.session.user == "Administrator"
    assert frappe.local.site == "erp.qcstyro.local"
    assert frappe.local.site=='erp.qcstyro.local'
    from qcmc_logic.dynamic_reorder_transfer import DEVELOPER_SOURCES,resolve_provincial_source
    from qcmc_logic.dynamic_reorder_replenishment import _create_draft
    from qcmc_logic.dynamic_reorder_audit import record
    from qcmc_logic import dynamic_reorder_replacement as replacement
    from frappe.utils import add_days
    from qcmc_logic.dynamic_reorder_clock import business_date
    from contextlib import ExitStack
    from unittest.mock import patch
    from frappe.utils import cint
    company='Multiplast Corporation'
    item_code='EIB1048'
    original_item=frappe.get_doc('Item',item_code).as_dict()
    sources=list(DEVELOPER_SOURCES.values())
    flags={w:frappe.db.get_value('Warehouse',w,'custom_can_serve_material_requests') for w in sources}
    counts={dt:frappe.db.count(dt) for dt in ('Material Request','Item Reorder','Reorder Calculation History','Warehouse','Bin','Reorder Policy','Reorder Policy Mapping')}
    original_settings=frappe.get_single('Reorder Settings').as_dict()
    real_get_single=frappe.get_single
    def test_settings(dt,*a,**k):
        if dt=='Reorder Settings':return frappe._dict(enabled=1,preview_only=0,automatic_update_enabled=0,replenishment_mode='Automatic Draft')
        return real_get_single(dt,*a,**k)
    def forbidden(*a,**k):raise AssertionError('Unexpected commit')
    for developer, source in DEVELOPER_SOURCES.items():
        try:
            with ExitStack() as stack:
                stack.enter_context(patch.object(frappe.db,'commit',side_effect=forbidden))
                for attr in ('enqueue','sendmail','publish_realtime'):
                    stack.enter_context(patch.object(frappe,attr,return_value=None))
                stack.enter_context(patch.object(frappe,'get_single',side_effect=test_settings))
                token=frappe.generate_hash(length=8)
                for w in sources:
                    frappe.db.set_value('Warehouse',w,'custom_can_serve_material_requests',1,update_modified=False)
                    frappe.clear_document_cache('Warehouse',w)
                wh=frappe.get_doc(dict(doctype='Warehouse',warehouse_name='FG SRF route test '+token,
                        company=company,parent_warehouse='Bacolod',warehouse_type='Finished Goods',is_group=0,disabled=0,
                        custom_is_province=1,custom_srf_region='Mindanao')).insert()
                policy=frappe.get_doc(dict(doctype='Reorder Policy',policy_name='SRF route test '+token,
                        enabled=1,inventory_category='FG',inventory_type='INDUSTRIAL',material_request_type='Preserve',
                        historical_months=3,lead_time=7,coverage_days=15,safety_days=5,maximum_stock=0)).insert()
                mapping=frappe.get_doc(dict(doctype='Reorder Policy Mapping',mapping_name='SRF route test '+token,
                        company=company,policy=policy.name,enabled=1,warehouses=[dict(warehouse=wh.name)],
                        replenishment_warehouse=wh.name,automatic_draft_replenishment=1)).insert()
                # Use real existing item, a temporary Developer and temporary source Bin quantities.
                item=frappe.get_doc('Item',item_code,for_update=True)
                item.custom_developer=developer
                row=item.append('reorder_levels',dict(warehouse=wh.name,warehouse_group=wh.name,
                        material_request_type='Transfer',warehouse_reorder_level=100,warehouse_reorder_qty=20,
                        custom_managed_reorder=1,custom_reorder_mapping=mapping.name))
                item.save()
                # Existing snapshot deliberately has a legacy MC source; live Developer wins.
                snapshot=dict(schema_version=2,production_mode='Make to Stock',warehouses=[wh.name],
                        transfer_source_warehouse='FG - MC1',policy_snapshot=policy.as_dict(),applied_request_type='Transfer',
                        company=company,mapping=mapping.name,warehouse=wh.name,item_code=item_code,policy=policy.name,
                        reorder_row=row.name,status='Approved',reorder_level=100,reorder_qty=20)
                history=record(snapshot,frappe.generate_hash(length=24),business_date())
                frappe.db.set_value('Item Reorder',row.name,'custom_reorder_history',history)
                assert resolve_provincial_source(company,item_code,wh.name,[wh.name])==source
                bin_name=frappe.db.get_value('Bin',{'item_code':item_code,'warehouse':source},'name')
                if not bin_name:
                    bin_doc=frappe.new_doc('Bin')
                    bin_doc.item_code=item_code
                    bin_doc.warehouse=source
                    bin_doc.db_insert()
                    bin_name=bin_doc.name
                values=dict(actual_qty=0,projected_qty=0,reserved_qty=0,reserved_qty_for_production=0,
                        reserved_qty_for_sub_contract=0,reserved_qty_for_production_plan=0)
                frappe.db.set_value('Bin',bin_name,values)
                blocked=_create_draft(history,automatic=True,expected_request_type='Transfer',expected_srf_region='Mindanao')
                assert blocked['status']=='Insufficient Source Stock',blocked
                print('PASS shortage blocked',developer,source)
                frappe.db.set_value('Bin',bin_name,dict(actual_qty=1000000,projected_qty=1000000))
                result=_create_draft(history,automatic=True,expected_request_type='Transfer',expected_srf_region='Mindanao')
                assert result['status']=='Open Created' and result['qty']==100,result
                mr=frappe.get_doc('Material Request',result['name'])
                assert mr.docstatus==1 and mr.status=='Pending' and mr.set_from_warehouse==source
                assert mr.company==company and mr.set_warehouse==wh.name
                print('PASS actual submitted open MR',developer,mr.name,mr.status)
                duplicate=_create_draft(history,automatic=True,expected_request_type='Transfer',expected_srf_region='Mindanao')
                assert duplicate['status']=='Open Material Request',duplicate
                print('PASS same-day duplicate blocked')
                # Simulate a prior regional cycle (temporary local fixture only).
                frappe.db.set_value('Material Request',mr.name,'transaction_date',add_days(business_date(),-7))
                mr.reload()
                partial=40 if developer=='Multiplast Corporation' else 0
                if partial:
                    # Simulated receipt state: quantities consistent with completed transfer;
                    # no actual WTS or physical stock posting in this rehearsal.
                    frappe.db.set_value('Material Request Item',mr.items[0].name,'ordered_qty',partial)
                    frappe.db.set_value('Material Request',mr.name,dict(per_ordered=40,status='Partially Received'))
                    target_bin=frappe.db.get_value('Bin',{'item_code':item_code,'warehouse':wh.name},'name')
                    assert target_bin
                    # Intentionally stale indented component as observed in custom WTS progress.
                    frappe.db.set_value('Bin',target_bin,dict(actual_qty=partial,projected_qty=100+partial,indented_qty=100))
                mr.reload()
                prior_status=mr.status
                old_count=frappe.db.count('Material Request')
                # Direct/manual request remains protected.
                frappe.db.set_value('Material Request',mr.name,'custom_replenishment_history',None)
                blocked=_create_draft(history,automatic=True,expected_request_type='Transfer',expected_srf_region='Mindanao')
                assert blocked['status']=='Open Material Request',blocked
                frappe.db.set_value('Material Request',mr.name,'custom_replenishment_history',history)
                print('PASS direct-entry request provenance protected')
                with patch.object(replacement,'downstream_active',return_value=True):
                    blocked=_create_draft(history,automatic=True,expected_request_type='Transfer',expected_srf_region='Mindanao')
                    assert blocked['status']=='Open Material Request',blocked
                print('PASS active downstream protection')
                frappe.db.set_value('Bin',bin_name,dict(actual_qty=0,projected_qty=0))
                blocked=_create_draft(history,automatic=True,expected_request_type='Transfer',expected_srf_region='Mindanao')
                assert blocked['status']=='Insufficient Source Stock',blocked
                assert frappe.db.get_value('Material Request',mr.name,'status')==prior_status
                print('PASS failed source readiness preserves old MR')
                need=100-partial
                frappe.db.set_value('Bin',bin_name,dict(actual_qty=need,projected_qty=need))
                # Fail after native close and new submission; savepoint must undo both.
                real_close=replacement.close_superseded
                def fail_after_close(old,new):
                    real_close(old,new)
                    raise RuntimeError('injected replacement failure')
                with patch.object(replacement,'close_superseded',side_effect=fail_after_close):
                    try:
                        _create_draft(history,automatic=True,expected_request_type='Transfer',expected_srf_region='Mindanao')
                    except RuntimeError as e:
                        assert str(e)=='injected replacement failure'
                    else:
                        raise AssertionError('Expected injected failure')
                assert frappe.db.count('Material Request')==old_count
                assert frappe.db.get_value('Material Request',mr.name,'status')==prior_status
                print('PASS atomic rollback after old MR native close')
                result=_create_draft(history,automatic=True,expected_request_type='Transfer',expected_srf_region='Mindanao')
                assert result['status']=='Open Created' and result['qty']==need and result['closed_requests']==[mr.name],result
                new=frappe.get_doc('Material Request',result['name'])
                mr.reload()
                assert new.docstatus==1 and new.status=='Pending' and new.set_from_warehouse==source
                assert mr.docstatus==1 and mr.status=='Stopped' and mr.items[0].ordered_qty==partial
                target_bin=frappe.db.get_value('Bin',{'item_code':item_code,'warehouse':wh.name},['actual_qty','indented_qty','projected_qty'],as_dict=True)
                assert target_bin.actual_qty==partial and target_bin.indented_qty==need and target_bin.projected_qty==100,target_bin
                print('PASS native replacement',developer,'old',mr.name,mr.status,'completed',partial,'new',new.name,new.status,'qty',need,'Bin',target_bin)
                from qcmc_logic.utils import get_material_request_transfer_items
                try:
                    get_material_request_transfer_items(mr.name)
                except frappe.ValidationError:
                    frappe.clear_messages()
                else:
                    raise AssertionError('Stopped generated MR still selectable')
                print('PASS stopped MR cannot be picked for new WTS')
                duplicate=_create_draft(history,automatic=True,expected_request_type='Transfer',expected_srf_region='Mindanao')
                assert duplicate['status']=='Open Material Request' and new.name in duplicate['requests'],duplicate
                print('PASS replacement not repeated in same cycle')
        finally:
            frappe.db.rollback()
            for w in sources:frappe.clear_document_cache('Warehouse',w)
            frappe.clear_document_cache('Item',item_code)
        assert frappe.get_doc('Item',item_code).as_dict()==original_item
        assert all(frappe.db.count(dt)==n for dt,n in counts.items())
        assert all(frappe.db.get_value('Warehouse',w,'custom_can_serve_material_requests')==v for w,v in flags.items())
        print('PASS complete rollback',developer)
    assert frappe.get_single('Reorder Settings').as_dict()==original_settings
    print('PASS all original settings and document counts preserved; no persistent requests')
