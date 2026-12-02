"""Local-only integration check of positive ROL membership, adoption and rollback."""
from contextlib import ExitStack
from unittest.mock import patch
import frappe


def run(item_code="EIB1048", warehouse="FG - MC1"):
    assert frappe.local.site=="erp.qcstyro.local"
    assert frappe.session.user=="Administrator"
    try:
        from qcmc_logic.dynamic_reorder_service import preview_rows, til_item_codes
        from qcmc_logic.dynamic_reorder_monitor import monitor_rows
        from qcmc_logic.dynamic_reorder_batch import classify
        from qcmc_logic.dynamic_reorder_fg_apply import candidate_reason
        from qcmc_logic.dynamic_reorder_audit import record, apply_one, rollback
        from qcmc_logic.dynamic_reorder_clock import business_date
        from frappe.model.document import Document
        name=frappe.db.get_value('Item Reorder',{'parent':item_code,'warehouse':warehouse,'custom_managed_reorder':1},'name')
        assert name, 'Existing managed positive local test fixture required'
        original=frappe.get_doc('Item Reorder',name).as_dict()
        mapping=frappe.get_doc('Reorder Policy Mapping',original.custom_reorder_mapping)
        assert original.warehouse_reorder_level>0
        def preview():
            return preview_rows(mapping.company,mapping=mapping.name,item_code=original.parent)
        def monitor():
            return monitor_rows(mapping.company,mapping.name,item_code=original.parent)
        def forbid(*a,**k): raise AssertionError('Commit, enqueue or submit prohibited during rollback rehearsal')
        initial_count=frappe.db.count('Item Reorder')
        history_count=frappe.db.count('Reorder Calculation History')
        mr_count=frappe.db.count('Material Request')
        with ExitStack() as stack:
            for obj,attr in ((frappe.db,'commit'),(Document,'submit')):
                stack.enter_context(patch.object(obj,attr,side_effect=forbid))
            for attr in ('enqueue','sendmail','publish_realtime'):
                stack.enter_context(patch.object(frappe,attr,return_value=None))
            rows=preview()
            assert len(rows)==1 and rows[0]['reorder_row']==name,rows
            print('PASS real managed positive ROL included',rows[0]['status'],rows[0].get('reason'))
            assert len(monitor())==1
            print('PASS real positive TIL monitor included')
            frappe.db.set_value('Item Reorder',name,'warehouse_reorder_level',0)
            assert preview()==[] and monitor()==[]
            from qcmc_logic.dynamic_reorder_replenishment import approved_state
            try:
                approved_state(original.custom_reorder_history,read_only=True)
            except frappe.ValidationError:
                frappe.clear_messages()
            else:
                raise AssertionError('Zero-level row must not be replenished')
            print('PASS zero ROL excluded despite existing positive ROQ and history')
            frappe.db.set_value('Item Reorder',name,'warehouse_reorder_level',original.warehouse_reorder_level)
            frappe.db.set_value('Item Reorder',name,dict(custom_managed_reorder=0,custom_reorder_mapping=None,custom_reorder_history=None))
            rows=preview()
            assert len(rows)==1 and rows[0]['adopt_existing_row'] and rows[0]['requires_initial_approval'] and not rows[0]['new_reorder_row'],rows
            print('PASS manually configured positive row discovered; manual first approval required',rows[0]['status'],rows[0].get('reason'))
            assert not monitor()[0]['can_create_request']
            print('PASS unmanaged positive TIL cannot generate request')
            row=rows[0]
            if classify(row)=='Pending Approval' and row.get('status') in ('Preview','Pending Approval') and row.get('reorder_level') is not None and row.get('net_demand') is not None:
                history=record(row,frappe.generate_hash(length=24),business_date())
                result=apply_one(history)
                changed=frappe.get_doc('Item Reorder',name)
                assert result['reorder_row']==name and changed.custom_managed_reorder and changed.custom_reorder_mapping==mapping.name and changed.custom_reorder_history==history
                assert frappe.db.count('Item Reorder')==initial_count
                print('PASS actual guarded manual approval adopts existing row in place')
                rollback(history)
                restored=frappe.get_doc('Item Reorder',name)
                assert not restored.custom_managed_reorder and not restored.custom_reorder_mapping and not restored.custom_reorder_history
                assert restored.warehouse_reorder_level==original.warehouse_reorder_level and restored.warehouse_reorder_qty==original.warehouse_reorder_qty
                print('PASS actual rollback restores prior ownership and quantities')
            else:
                raise AssertionError(('Local fixture must have calculable demand',row.get('status'),row.get('reason')))
            # Existing mapping for the other plant must not select this row.
            others=frappe.get_all('Reorder Policy Mapping',filters={'enabled':1,'inventory_type':frappe.get_value('Reorder Policy',mapping.policy,'inventory_type')},fields=['name','company','replenishment_warehouse'])
            for other in others:
                if original.parent not in til_item_codes(other.replenishment_warehouse):
                    assert preview_rows(other.company,mapping=other.name,item_code=original.parent)==[]
                    print('PASS other destination excluded',other.replenishment_warehouse)
            assert frappe.db.count('Material Request')==mr_count
    finally:
        frappe.db.rollback()
        if 'original' in locals():
            assert frappe.get_doc('Item Reorder',name).as_dict()==original
            assert frappe.db.count('Item Reorder')==initial_count
            assert frappe.db.count('Reorder Calculation History')==history_count
            assert frappe.db.count('Material Request')==mr_count
            print('PASS complete DB rollback; original row, counts, histories and requests unchanged')
