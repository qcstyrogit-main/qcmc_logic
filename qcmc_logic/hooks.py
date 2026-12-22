app_name = "qcmc_logic"
app_title = "QCMC Logics"
app_publisher = "QCMC MIS Section"
app_description = "Company Business Rules and Logics"
app_email = "eguilalas@qcstyro.com"
app_license = "mit"

# Apps
# ------------------
doc_events = {
    "Unreconcile Payment": {
        "before_submit": "qcmc_logic.qcmc_logics.doctype.collection_receipt.collection_receipt.validate_grouped_unreconciliation",
    },
    "System Settings": {"on_update": "qcmc_logic.customs.cancellation_workflow.ensure_active_workflows"},
    "Reorder Policy": {"validate": "qcmc_logic.dynamic_reorder_policy.validate_policy"},
    "Reorder Schedule Settings": {"validate": "qcmc_logic.dynamic_reorder_schedule.validate"},
    "SRF Schedule Settings": {"validate": "qcmc_logic.dynamic_reorder_srf.validate_settings"},
    "Reorder Execution History": {"before_validate": "qcmc_logic.dynamic_reorder_schedule.set_execution_key"},
    "Reorder Policy Mapping": {"before_validate": "qcmc_logic.dynamic_reorder_titles.set_title", "validate": "qcmc_logic.dynamic_reorder_policy.validate_mapping"},
    "Item Reorder Override": {"before_validate": "qcmc_logic.dynamic_reorder_titles.set_title", "validate": "qcmc_logic.dynamic_reorder_policy.validate_override"},
    "Reorder Calculation History": {"before_validate": "qcmc_logic.dynamic_reorder_titles.set_title"},
    "Comment": {
        "before_save": "qcmc_logic.api.announcement_comments.stamp_comment_mentions",
        "on_update": "qcmc_logic.api.announcement_comments.publish_comment_change",
        "after_delete": "qcmc_logic.api.announcement_comments.publish_comment_change",
    },
    "Notification Log": {
        "before_insert": "qcmc_logic.api.announcement_comments.link_mention_notification",
    },
    "*": {
        "before_discard": "qcmc_logic.customs.transaction_cancellation.before_discard",
        "validate": [
            "qcmc_logic.customs.warehouse_access_permissions.validate_warehouse_access",
            "qcmc_logic.customs.warehouse_access_permissions.validate_warehouse_type_restriction",
            "qcmc_logic.customs.inventory_group_access_permissions.validate_inventory_group_access",
            "qcmc_logic.customs.territory_access_permissions.validate_territory_access",
        ]
    },
    "Warehouse Transfer": {   # 👈 name of your GUI Doctype
        "onload": "qcmc_logic.warehouse_transfer_allocation.on_load",
        "before_validate": "qcmc_logic.warehouse_transfer_allocation.before_validate",
        "on_update": "qcmc_logic.warehouse_transfer_allocation.on_update",
        "before_submit": [
            "qcmc_logic.customs.warehouse_transfer_events.require_submitted_pick_list_before_transfer",
            "qcmc_logic.warehouse_transfer_allocation.before_submit",
        ],
        "before_update_after_submit": "qcmc_logic.warehouse_transfer_allocation.before_update_after_submit",
        "before_cancel": "qcmc_logic.warehouse_transfer_allocation.before_cancel",
        "validate": "qcmc_logic.customs.warehouse_transfer_events.validate_transfer_type_rules",
        "on_submit": "qcmc_logic.customs.warehouse_transfer_events.on_submit",
        "on_update_after_submit": "qcmc_logic.customs.warehouse_transfer_events.on_update_after_submit",
        "on_cancel": "qcmc_logic.customs.warehouse_transfer_events.on_cancel",
        "on_trash": "qcmc_logic.customs.warehouse_transfer_events.on_trash"
    },
    "Customer": {
        "validate": "qcmc_logic.customs.customer_warehouse_defaults.validate_customer_company_warehouse_defaults",
    },
    "Delivery Note": {
        "before_validate": [
            "qcmc_logic.customs.delivery_note_posting.apply_actual_posting",
            "qcmc_logic.customs.customer_warehouse_defaults.apply_customer_company_default_warehouse",
            "qcmc_logic.customs.sales_transaction_territory.populate_mapped_transaction_territory",
            "qcmc_logic.delivery_note_pick_list.repair_delivery_note_pick_references",
            "qcmc_logic.api.delivery_schedule_service.validate_delivery_note_item",
        ],
        "validate": "qcmc_logic.customs.delivery_dr_number.validate_dr_number",
        "before_update_after_submit": "qcmc_logic.customs.delivery_dr_number.validate_dr_number",
        "before_submit": "qcmc_logic.customs.delivery_note_posting.verify_actual_posting",
        "on_submit": [
            "qcmc_logic.delivery_note_pick_list.sync_delivery_pick_list_progress",
            "qcmc_logic.api.delivery_schedule_service.on_delivery_note_submit",
            "qcmc_logic.picking_status.sync_source",
        ],
        "on_cancel": [
            "qcmc_logic.delivery_note_pick_list.sync_delivery_pick_list_progress",
            "qcmc_logic.api.delivery_schedule_service.on_delivery_note_cancel",
            "qcmc_logic.picking_status.sync_source",
        ],
        "on_update": "qcmc_logic.picking_status.sync_source",
    },
    "POS Invoice": {
        "before_validate": "qcmc_logic.customs.customer_warehouse_defaults.apply_customer_company_default_warehouse",
    },
    "Warehouse Access": {
        "validate": "qcmc_logic.doctype.warehouse_access.warehouse_access.validate_default_warehouse",
    },
    "Role Profile Warehouse Access": {
        "validate": "qcmc_logic.doctype.warehouse_access.warehouse_access.validate_role_profile_default_warehouse",
    },
    "Inventory Group Access": {
        "validate": "qcmc_logic.doctype.inventory_group_access.inventory_group_access.validate_default_inventory_group",
    },
    "Role Profile Inventory Group Access": {
        "validate": "qcmc_logic.doctype.inventory_group_access.inventory_group_access.validate_role_profile_default_inventory_group",
    },
    "Purchase Invoice": {
        "validate": "qcmc_logic.customs.apv_vat_validation.update_vat_detail_amounts",
        "before_submit": "qcmc_logic.customs.apv_vat_validation.validate_purchase_invoice",
    },
    "Purchase Receipt": {
        "before_save": "qcmc_logic.overrides.wrr_override.validate"
    },
    "Sales Invoice": {
        "before_insert": "qcmc_logic.customs.delivery_dr_number.validate_new_invoice",
        "before_validate": [
            "qcmc_logic.customs.customer_warehouse_defaults.apply_customer_company_default_warehouse",
            "qcmc_logic.customs.sales_transaction_territory.populate_mapped_transaction_territory",
            "qcmc_logic.overrides.sales_invoice_override.warn_duplicate_invoice_references",
        ],
        "validate": "qcmc_logic.overrides.sales_invoice_override.validate",
    },
    "Sales Order": {
        "before_validate": [
            "qcmc_logic.customs.sales_order.set_customer_account_manager",
            "qcmc_logic.customs.customer_warehouse_defaults.apply_customer_company_default_warehouse",
        ],
        "validate": "qcmc_logic.api.delivery_schedule_service.validate_sales_order_plan",
        "before_submit": "qcmc_logic.api.delivery_schedule_service.validate_sales_order_plan",
        "on_submit": "qcmc_logic.customs.sales_order.update_customer_item_history_on_submit",
        "on_cancel": "qcmc_logic.customs.sales_order.update_customer_item_history_on_cancel",
    },
    "BOM": {
        "before_validate": [
            "qcmc_logic.customs.bom_numeric_fields.normalize_bom_numeric_fields",
            "qcmc_logic.customs.bom_soph.apply_bom_soph_and_operation_time",
            "qcmc_logic.customs.bom_roll_required_kg.apply_roll_required_kg",
            "qcmc_logic.customs.bom_rate.fetch_missing_component_rates",
            "qcmc_logic.customs.bom_formulation.apply_roll_formulation_rules",
        ]
    },
    "Work Order": {
        "validate": [
            "qcmc_logic.customs.manufacturing_warehouse_access.validate_work_order_bom_company",
            "qcmc_logic.customs.work_order_formulation.apply_roll_formulation_required_qty",
        ],
    },
    "File": {
        "after_insert": "qcmc_logic.customs.issue_kanban.sync_issue_kanban_image",
        "on_trash": "qcmc_logic.customs.issue_kanban.replace_deleted_issue_kanban_image",
    },
    "Pick List": {
        "before_submit": "qcmc_logic.physical_count_serial_pick_v2.lock_pick",
        "before_cancel": "qcmc_logic.physical_count_tracked_publication_v2.guard_native_cancel",
        "on_update": "qcmc_logic.picking_status.sync_pick_list",
        "on_submit": ["qcmc_logic.physical_count_serial_pick_v2.guard_pick","qcmc_logic.picking_status.sync_pick_list"],
        "on_cancel": "qcmc_logic.picking_status.sync_pick_list",
    },
    "Stock Entry": {
        "validate": "qcmc_logic.customs.stock_entry.allocate_confirmed_output",
        "on_update": "qcmc_logic.picking_status.sync_source",
        "before_validate": [
            "qcmc_logic.customs.stock_entry.set_manufacture_actual_weight_uom",
            "qcmc_logic.customs.stock_entry.set_stock_entry_warehouse_code",
            "qcmc_logic.customs.manufacturing_warehouse_access.validate_stock_entry_bom_company",
        ],
        "before_submit": [
            "qcmc_logic.stock_entry_material_issue_pick_list.validate_material_issue_picking",
            "qcmc_logic.stock_entry_manufacture_pick_list.validate_manufacturing_transfer_pick_list",
            "qcmc_logic.customs.stock_entry.validate_final_job_card_time_log",
        ],
        "on_submit": [
            "qcmc_logic.customs.stock_entry.update_final_job_card_time_log_on_submit",
            "qcmc_logic.picking_status.sync_source",
        ],
        "on_cancel": [
            "qcmc_logic.customs.stock_entry.update_final_job_card_time_log_on_cancel",
            "qcmc_logic.picking_status.sync_source",
        ],
    },
    "Job Card": {
        "validate": "qcmc_logic.customs.job_card.protect_process_card_output_source",
        "before_cancel": "qcmc_logic.customs.job_card.keep_confirmed_production_source",
        "before_discard": "qcmc_logic.customs.job_card.keep_confirmed_production_source",
        "on_trash": "qcmc_logic.customs.job_card.keep_confirmed_production_source",
        "before_validate": [
            "qcmc_logic.customs.job_card.prevent_untracked_output_checkpoint_changes",
            "qcmc_logic.customs.process_card_transactions.validate_job_card_participation",
        ],
        "on_update": "qcmc_logic.customs.job_card.sync_non_final_operation_progress",
        "on_submit": "qcmc_logic.customs.job_card.sync_non_final_operation_progress",
        "on_cancel": "qcmc_logic.customs.job_card.sync_non_final_operation_progress",
        "on_update_after_submit": "qcmc_logic.customs.job_card.sync_non_final_operation_progress",
        "after_delete": "qcmc_logic.customs.job_card.sync_non_final_operation_progress",
    },
    "Downtime Entry": {
        "validate": "qcmc_logic.customs.process_card_transactions.validate_downtime_entry",
    },
    "Asset Repair": {
        "validate": "qcmc_logic.customs.process_card_transactions.validate_asset_repair",
    },
    "Quality Inspection": {
        "validate": "qcmc_logic.customs.process_card_transactions.validate_quality_inspection",
    },
    "Salary Slip": {
        "validate": [
            "qcmc_logic.customs.salary_slip_attendance.apply_attendance_late",
            "qcmc_logic.customs.salary_slip_employer_contributions.apply_employer_contribution_rows",
            "qcmc_logic.customs.salary_slip_hmo.apply_hmo_deduction",
            "qcmc_logic.customs.salary_slip_income_tax.apply_declared_income_tax",
            "qcmc_logic.customs.salary_slip_loan_components.sync_loan_component_rows",
        ],
        "before_save": [
            "qcmc_logic.customs.salary_slip_hmo.apply_hmo_deduction",
            "qcmc_logic.customs.salary_slip_income_tax.apply_declared_income_tax",
        ],
        "before_submit": [
            "qcmc_logic.customs.salary_slip_hmo.apply_hmo_deduction",
            "qcmc_logic.customs.salary_slip_income_tax.apply_declared_income_tax",
        ],
    },
    "Overtime Slip": {
        "before_validate": "qcmc_logic.customs.overtime_slip.normalize_overtime_before_validate",
        "validate": "qcmc_logic.customs.overtime_slip.normalize_overtime_before_validate",
    },
    "Attendance": {
        "before_validate": "qcmc_logic.customs.attendance_overtime.apply_6_to_6_and_7_to_7_overtime",
    },
    "Batch Other Adjustment Entry": {
        "on_cancel": "qcmc_logic.api.batch_other_adjustment.cancel_batch_additional_salaries",
    },
    "Additional Salary": {
        "before_cancel": "qcmc_logic.api.batch_other_adjustment.allow_batch_additional_salary_cancel",
        "on_cancel": "qcmc_logic.api.batch_other_adjustment.update_batch_row_on_additional_salary_cancel",
    },
    "HMO Rate Plan": {
        "validate": "qcmc_logic.customs.hmo_rates.validate_rate_plan",
    },
    "Employee HMO Enrollment": {
        "validate": "qcmc_logic.customs.hmo_enrollment.validate_hmo_enrollment",
    },
    "Machine Shop Job Request": {
        "autoname": "qcmc_logic.customs.machine_shop_job_request.autoname",
        "validate": "qcmc_logic.customs.machine_shop_job_request.validate",
    },
    "Maintenance Job Activity": {
        "before_validate": "qcmc_logic.customs.maintenance_job_order.protect_job_report",
        "on_trash": "qcmc_logic.customs.maintenance_job_order.protect_job_report",
    },
    "Job Report": {
        "before_validate": "qcmc_logic.customs.maintenance_job_order.protect_job_report",
        "on_trash": "qcmc_logic.customs.maintenance_job_order.protect_job_report",
    },
    "Maintenance Job Order": {
        "autoname": "qcmc_logic.customs.maintenance_job_order.autoname",
        "before_validate": "qcmc_logic.customs.maintenance_job_order.before_validate",
        "on_update": "qcmc_logic.customs.maintenance_job_order.record_transition",
        "on_update_after_submit": "qcmc_logic.customs.maintenance_job_order.record_transition",
        "before_cancel": "qcmc_logic.customs.maintenance_job_order.block_cancel",
        "validate": "qcmc_logic.customs.maintenance_job_order.validate",
        "before_update_after_submit": "qcmc_logic.customs.maintenance_job_order.validate",
    },
    "Machine Shop Repairs and Project": {
        "validate": "qcmc_logic.customs.machine_shop_repairs_and_project.validate",
    },
    "Daily Job Schedule": {
        "validate": "qcmc_logic.customs.daily_job_schedule.validate_scheduled_processes",
    },
    "Daily Job Report": {
        "validate": "qcmc_logic.customs.daily_job_report.validate",
        "on_update": "qcmc_logic.customs.daily_job_report.sync_process_progress",
        "after_delete": "qcmc_logic.customs.daily_job_report.sync_process_progress",
    },
    "Job Card Downtime": {
        "validate": "qcmc_logic.customs.job_card_downtime.validate",
    },
    "Job Opening": {
        "before_validate": "qcmc_logic.customs.job_opening.set_unique_job_opening_route"
    }
}

# Scheduling and allocation writers share a parent SO mutex. Append to existing
# handlers so permission, warehouse and production hooks remain active.
for _schedule_doctype in (
    "Sales Order", "Sales Order Item", "Delivery Note", "Sales Invoice", "Work Order", "Purchase Order",
    "Material Request", "Production Plan", "Pick List", "Stock Reservation Entry",
    "Delivery Schedule Item",
):
    for _schedule_event in ("before_validate", "before_update_after_submit", "before_cancel"):
        _schedule_handlers = doc_events.setdefault(_schedule_doctype, {}).get(_schedule_event, [])
        if isinstance(_schedule_handlers, str):
            _schedule_handlers = [_schedule_handlers]
        doc_events[_schedule_doctype][_schedule_event] = [
            "qcmc_logic.api.sales_order_schedule_split.lock_order_references",
            *_schedule_handlers,
        ]

for _collaboration_doctype in ("Delivery Note", "Sales Order"):
    for _collaboration_event in ("on_update", "on_update_after_submit", "on_cancel", "after_delete"):
        _collaboration_handlers = doc_events.setdefault(_collaboration_doctype, {}).get(_collaboration_event, [])
        if isinstance(_collaboration_handlers, str):
            _collaboration_handlers = [_collaboration_handlers]
        doc_events[_collaboration_doctype][_collaboration_event] = [
            *_collaboration_handlers,
            "qcmc_logic.api.delivery_workbench_collaboration.notify_change",
        ]
for _collaboration_event in ("before_validate", "before_update_after_submit", "before_cancel", "on_trash"):
    _collaboration_handlers = doc_events["Delivery Note"].get(_collaboration_event, [])
    if isinstance(_collaboration_handlers, str):
        _collaboration_handlers = [_collaboration_handlers]
    doc_events["Delivery Note"][_collaboration_event] = [
        *_collaboration_handlers,
        "qcmc_logic.api.delivery_workbench_collaboration.guard_edit",
    ]

from qcmc_logic.physical_count_movement_guard_v2 import register_hooks as _register_pcount_v2_hooks
_register_pcount_v2_hooks(doc_events)
doc_events.setdefault("Repost Item Valuation", {}).setdefault("before_submit", []).append(
    "qcmc_logic.physical_count_repost_guard_v2.guard_repost"
)
for _pcv2_event in ("before_validate", "before_submit"):
    _pcv2_handlers = doc_events.setdefault("Stock Reconciliation", {}).get(_pcv2_event, [])
    if isinstance(_pcv2_handlers, str):
        _pcv2_handlers = [_pcv2_handlers]
    doc_events["Stock Reconciliation"][_pcv2_event] = [
        "qcmc_logic.physical_count_session_v2.guard_workflow", *_pcv2_handlers,
    ]

before_request = [
    "qcmc_logic.patches.oauth_patch.ensure_fac_oauth_alias",
    "qcmc_logic.overrides.lms_inject.redirect_login_to_lms_login",
]

after_request = [
    "qcmc_logic.overrides.lms_inject.inject_lms_login_redirect",
    "qcmc_logic.overrides.oauth_override.normalize_fac_oauth_challenge",
    "qcmc_logic.overrides.smart_login.inject_smart_login",
]

override_doctype_dashboards = {
    "Collection Receipt": "qcmc_logic.collection_receipt_dashboard.get_data",
    "Sales Invoice": "qcmc_logic.sales_invoice_dashboard.get_data",
    "Material Request": "qcmc_logic.material_request_dashboard.get_data",
    "Pick List": "qcmc_logic.pick_list_dashboard.get_data",
    "Delivery Note": "qcmc_logic.delivery_note_dashboard.get_data",
    "Warehouse Transfer": "qcmc_logic.warehouse_transfer_connections.get_data",
    "Stock Entry": "qcmc_logic.stock_entry_dashboard.get_data",
}

doctype_js = {
    "Quality Inspection": "public/js/quality_inspection.js",
    "Purchase Receipt": "public/js/purchase_receipt.js",
    "Purchase Invoice": "public/js/purchase_invoice_vat_details.js",
    "BOM": "public/js/bom.js",
    "Delivery Note": "public/js/delivery_note.js",
    "Item": "public/js/item.js",
    "Job Card": "public/js/job_card.js",
    "Process Card": "public/js/process_card.js",
    "Sales Order": "public/js/sales_order.js",
    "Stock Entry": "public/js/stock_entry.js",
    "Stock Reconciliation": "public/js/stock_reconciliation.js",
    "Storage Location": "public/js/storage_location.js",
    "Putaway Rule": "public/js/putaway_rule.js",
    "Work Order": "public/js/work_order.js",
    "Material Request": "public/js/material_request.js",
    "Pick List": "public/js/pick_list.js",
    "Machine Shop Job Request": "public/js/machine_shop_job_request.js",
    "Maintenance Job Order": "public/js/maintenance_job_order.js",
    "Payment Entry": "public/js/payment_entry.js",
    "Warehouse Transfer": "public/js/warehouse_transfer.js",
    "Storage Allocation": "qcmc_logics/doctype/storage_allocation/storage_allocation.js",
    "Overtime Slip": "public/js/overtime_slip.js",
    "Batch Other Adjustment Entry": "public/js/batch_other_adjustment_entry.js",
    "Payroll Entry": "public/js/payroll_entry.js",
    "Salary Structure": "public/js/salary_structure.js",
    "Employee HMO Enrollment": "public/js/employee_hmo_enrollment.js",
    "HMO Rate Plan": "public/js/hmo_rate_plan.js",
    "HMO External Member": "public/js/hmo_external_member.js",
    "Bulk HMO Enrollment Creation": "public/js/bulk_hmo_enrollment_creation.js",
    "Bulk HMO Enrollment Renewal": "public/js/bulk_hmo_enrollment_renewal.js",
    "Mode of Payment": "public/js/mode_of_payment.js",
	"Delivery Trip": "public/js/delivery_trip_gps.js",
}

doctype_list_js = {
    "Delivery Note": "public/js/picking_status_list.js",
    "Stock Entry": "public/js/picking_status_list.js",
    "Material Request": "public/js/material_request_list.js",
    "Item": "public/js/item_list.js",
    "Issue": "public/js/issue_list.js",
    "Storage Allocation": "qcmc_logics/doctype/storage_allocation/storage_allocation_list.js",
    "Weekly Manpower Schedule": "qcmc_logics/doctype/weekly_manpower_schedule/weekly_manpower_schedule_list.js",
}

# override_doctype_class = {

#    # ,"Stock Entry": "qcmc_logic.overrides.stock_entry_override.CustomStockEntry"
# }


# override_whitelisted_methods = {
#     "hrms.hr.doctype.staffing_plan.staffing_plan.get_designations": "qcmc_logic.overrides.staffing_plan.get_designations"
# }


override_whitelisted_methods = {
    "frappe.desk.doctype.notification_log.notification_log.get_notification_logs": "qcmc_logic.api.desk_notifications.get_notification_logs",
    "frappe.desk.doctype.notification_log.notification_log.mark_as_read": "qcmc_logic.api.desk_notifications.mark_as_read",
    "frappe.desk.doctype.notification_log.notification_log.mark_all_as_read": "qcmc_logic.api.desk_notifications.mark_all_as_read",
    "frappe.model.workflow.apply_workflow": "qcmc_logic.customs.transaction_cancellation.apply_workflow",
    "frappe.model.workflow.get_transitions": "qcmc_logic.customs.transaction_cancellation.get_transitions",
    "frappe.desk.form.save.discard": "qcmc_logic.customs.transaction_cancellation.discard",
	"erpnext.stock.doctype.pick_list.pick_list.create_stock_entry": "qcmc_logic.overrides.pick_list.create_stock_entry",
    "frappe_assistant_core.api.fac_endpoint.handle_mcp": "qcmc_logic.overrides.oauth_override.handle_mcp",
    "frappe.desk.printing.get_print_format": "qcmc_logic.overrides.POPrint_Override.get_po_print_format",
    "frappe.desk.query_report.run": "qcmc_logic.overrides.query_report_override.run",
    "lms.lms.utils.get_courses": "qcmc_logic.overrides.lms_overrides.get_courses",
    "frappe_assistant_core.api.oauth_discovery.protected_resource_metadata":"qcmc_logic.overrides.oauth_override.protected_resource_metadata",
    "frappe_assistant_core.api.oauth_registration.register_client":"qcmc_logic.overrides.oauth_override.register_client",
    "frappe_assistant_core.api.oauth_discovery.oauth_authorization_server":"qcmc_logic.overrides.oauth_override.oauth_authorization_server",
    "erpnext.stock.doctype.delivery_note.delivery_note.make_delivery_trip":"qcmc_logic.overrides.delivery_note_override.make_delivery_trip",
    "erpnext.stock.doctype.delivery_note.delivery_note.make_sales_invoice":"qcmc_logic.overrides.delivery_note_override.make_sales_invoice",
    "erpnext.stock.doctype.material_request.material_request.make_stock_entry": "qcmc_logic.utils.make_stock_entry_from_material_request",
    "erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_purchase_invoice": "qcmc_logic.overrides.purchase_receipt.make_purchase_invoice",
    "erpnext.manufacturing.doctype.work_order.work_order.get_default_warehouse": "qcmc_logic.overrides.work_order.get_default_warehouse",
    "erpnext.manufacturing.doctype.work_order.work_order.get_item_details": "qcmc_logic.customs.manufacturing_warehouse_access.get_work_order_item_details",
    "erpnext.stock.doctype.putaway_rule.putaway_rule.apply_putaway_rule": "qcmc_logic.overrides.putaway_rule_dimension.apply_dimension_putaway_rule",
    "erpnext.stock.doctype.putaway_rule.putaway_rule.get_available_putaway_capacity": "qcmc_logic.overrides.putaway_rule_dimension.get_available_dimension_putaway_capacity",
    "erpnext.stock.dashboard.warehouse_capacity_dashboard.get_data": "qcmc_logic.overrides.warehouse_capacity_dashboard.get_data",
    "erpnext.stock.doctype.inventory_dimension.inventory_dimension.get_inventory_documents": "qcmc_logic.overrides.inventory_dimension.get_inventory_documents",
    "route_optimizer.api.delivery_trip.optimize_route_osrm": "qcmc_logic.api.delivery_trip_route.optimize_route_osrm",
    "route_optimizer.api.delivery_trip.calculate_etas_osrm": "qcmc_logic.api.delivery_trip_route.calculate_etas_osrm",
}


override_doctype_class = {
    "Workflow": "qcmc_logic.customs.cancellation_workflow.CancellationWorkflow",
    # (Optional, only if overriding full controller)
    "Appraisal": "qcmc_logic.overrides.appraisal_override.CustomAppraisal",
    "Appraisal Cycle": "qcmc_logic.overrides.appraisalcycle_override.CustomAppraisalCycle",
    "Asset": "qcmc_logic.overrides.asset_override.CustomAsset",
    "Job Requisition": "qcmc_logic.overrides.MRFApprovers.MRFApproverSetCustomFields",
    "Staffing Plan": "qcmc_logic.overrides.StaffingPlanOverrides.CustomStaffingPlan",
    "Payment Entry": "qcmc_logic.overrides.payment_entry.CustomPaymentEntry",
    "Payroll Entry": "qcmc_logic.overrides.payroll_entry.CustomPayrollEntry",
    "Job Opening": "qcmc_logic.overrides.jobopening_overrides.CustomJobOpening",
    "Material Request":"qcmc_logic.overrides.material_request_override.CustomMaterialRequest",
    "Stock Reconciliation": "qcmc_logic.overrides.stock_reconciliation.CustomStockReconciliation",
    "Putaway Rule": "qcmc_logic.overrides.putaway_rule.CustomPutawayRule",
    "Delivery Note": "qcmc_logic.overrides.delivery_note_override.CustomDeliveryNote",
    "Purchase Receipt": "qcmc_logic.overrides.purchase_receipt.CustomPurchaseReceipt",
    "Stock Entry": "qcmc_logic.overrides.stock_entry.CustomStockEntry",
    "Serial and Batch Bundle": "qcmc_logic.overrides.pcv2_serial_batch_bundle.PCV2SerialandBatchBundle",
    "Repost Item Valuation": "qcmc_logic.overrides.pcv2_repost_item_valuation.PCV2RepostItemValuation",
    "Job Card": "qcmc_logic.overrides.job_card.CustomJobCard",
    "Inventory Dimension": "qcmc_logic.overrides.inventory_dimension.CustomInventoryDimension",
    "Pick List": "qcmc_logic.overrides.pick_list.CustomPickList",
    "Bulk Salary Structure Assignment": "qcmc_logic.overrides.bulk_salary_structure_assignment.CustomBulkSalaryStructureAssignment",
    "Salary Structure Assignment": "qcmc_logic.overrides.salary_structure_assignment.CustomSalaryStructureAssignment",
}
permission_query_conditions = {
     "Appraisal": "qcmc_logic.customs.permissions.appraisal_permission_query",
     "BOM": "qcmc_logic.customs.manufacturing_warehouse_access.bom_permission_query",
     "Job Requisition": "qcmc_logic.customs.staffingplan_permission.mrf_permission_query_condition",
     "Delivery Note": "qcmc_logic.customs.permissions.delivery_note_permission_query",
     "Customer": "qcmc_logic.customs.permissions.customer_permission_query",
     "Machine Shop Job Request": "qcmc_logic.customs.machine_shop_job_request.msjr_permission_query",
     "Machine Shop Repairs and Project": "qcmc_logic.customs.machine_shop_repairs_and_project.msrp_permission_query",
     "Material Request": "qcmc_logic.customs.permissions.material_request_permission_query",
     "Payment Entry": "qcmc_logic.customs.permissions.payment_entry_permission_query",
     "Pick List": "qcmc_logic.customs.permissions.pick_list_permission_query",
     "POS Invoice": "qcmc_logic.customs.permissions.pos_invoice_permission_query",
     "Purchase Invoice": "qcmc_logic.customs.permissions.purchase_invoice_permission_query",
     "Purchase Order": "qcmc_logic.customs.permissions.purchase_order_permission_query",
     "Purchase Receipt": "qcmc_logic.customs.permissions.purchase_receipt_permission_query",
    "Sales Invoice": "qcmc_logic.customs.permissions.sales_invoice_permission_query",
    "Sales Order": "qcmc_logic.customs.permissions.sales_order_permission_query",
    "Salary Structure Assignment": "qcmc_logic.customs.permissions.salary_structure_assignment_permission_query",
    "Salary Structure": "qcmc_logic.customs.permissions.salary_structure_permission_query",
     "Stock Entry": "qcmc_logic.customs.permissions.stock_entry_permission_query",
     "Stock Reconciliation": "qcmc_logic.customs.permissions.stock_reconciliation_permission_query",
     "Subcontracting Order": "qcmc_logic.customs.permissions.subcontracting_order_permission_query",
     "Subcontracting Receipt": "qcmc_logic.customs.permissions.subcontracting_receipt_permission_query",
     "Warehouse Transfer": "qcmc_logic.customs.permissions.warehouse_transfer_permission_query",
     "Work Order": "qcmc_logic.customs.manufacturing_warehouse_access.work_order_permission_query",
     "Job Card": "qcmc_logic.customs.manufacturing_warehouse_access.job_card_permission_query",
}

has_permission = {
    "Customer": "qcmc_logic.customs.permissions.territory_document_has_permission",
    "Delivery Note": "qcmc_logic.customs.permissions.sales_transaction_has_permission",
    "Machine Shop Job Request": "qcmc_logic.customs.machine_shop_job_request.msjr_has_permission",
    "Machine Shop Repairs and Project": "qcmc_logic.customs.machine_shop_repairs_and_project.msrp_has_permission",
    "Material Request": "qcmc_logic.customs.permissions.material_request_has_permission",
    "Payment Entry": "qcmc_logic.customs.permissions.payment_entry_has_permission",
    "Pick List": "qcmc_logic.customs.permissions.warehouse_transaction_has_permission",
    "POS Invoice": "qcmc_logic.customs.permissions.warehouse_transaction_has_permission",
    "Purchase Invoice": "qcmc_logic.customs.permissions.warehouse_transaction_has_permission",
    "Purchase Order": "qcmc_logic.customs.permissions.warehouse_transaction_has_permission",
    "Purchase Receipt": "qcmc_logic.customs.permissions.warehouse_transaction_has_permission",
    "Sales Invoice": "qcmc_logic.customs.permissions.sales_transaction_has_permission",
    "Sales Order": "qcmc_logic.customs.permissions.sales_transaction_has_permission",
    "Salary Structure Assignment": "qcmc_logic.customs.permissions.salary_structure_assignment_has_permission",
    "Salary Structure": "qcmc_logic.customs.permissions.salary_structure_has_permission",
    "Stock Entry": "qcmc_logic.customs.permissions.warehouse_transaction_has_permission",
    "Stock Reconciliation": "qcmc_logic.customs.permissions.warehouse_transaction_has_permission",
    "Subcontracting Order": "qcmc_logic.customs.permissions.warehouse_transaction_has_permission",
    "Subcontracting Receipt": "qcmc_logic.customs.permissions.warehouse_transaction_has_permission",
    "Warehouse Transfer": "qcmc_logic.customs.permissions.warehouse_transfer_has_permission",
    "Work Order": "qcmc_logic.customs.manufacturing_warehouse_access.work_order_has_permission",
    "Job Card": "qcmc_logic.customs.manufacturing_warehouse_access.job_card_has_permission",
}
override_print_format = {
    "Purchase Order": "qcmc_logic.overrides.POPrint_Override.get_po_print_format"
}

fixtures = [
    {
        "doctype": "Custom Field",
        "filters": [
            ["fieldname", "not in", ["workflow_state"]],
            [
                "name",
                "not in",
                [
                    "Stock Entry-custom_inventory_dimension",
                    "User-hide_private",
                    "Contact-social_contact",
                    "User-hide_my_private_information_from_others",
                    "Purchase Invoice Item-to_room",
                    "Employee-from_bin",
                    "Employee-from_room",
                    "Delivery Note Item-to_room",
                    "Purchase Receipt Item-from_bin",
                    "Purchase Receipt Item-from_room",
                    "Company-collection_offset_sequence_for_standard_asset",
                    "Company-collection_offset_sequence_for_sub_standard_asset",
                    "Company-collection_offset_sequence_for_written_off_asset",
                    "Company-collection_offset_sequence_for_settlement_collection",
                ],
            ],
        ],
    },
    {"doctype": "Client Script"},
    {"doctype": "Server Script"},
    {"doctype": "List View Settings"},
    {"doctype": "Workflow"},
    {"doctype": "Workflow State"},
    {"doctype": "Report"},
    {"doctype": "Workflow Action Master"},
    {"doctype": "Email Template"},
    {"doctype": "Letter Head"},
    # {"doctype": "User Permission"},
    # {"doctype": "Account"},
    {"doctype": "Module Def"},
    #{"doctype": "Module Profile"},
    {"doctype": "Translation"},  # Added for translations

    {
        "doctype": "Property Setter",
        "filters": [["name", "!=", "BOM-main-search_fields"]],
    },
    {
        "doctype": "DocType",
        "filters": [
            ["custom", "=", 1],
            [
                "module",
                "in",
                [
                    "Accounts",
                    "Assets",
                    "Buying",
                    "Custom",
                    "HR",
                    "Payroll",
                    "QCMC Logics",
                    "Stock",
                ],
            ],
        ],
    },
    {
        "doctype": "Print Format",
        # Warehouse Transfer Slip is deployed from source, never from fixtures.
        "filters": [["name", "!=", "Warehouse Transfer Slip"]],
    },
    "Letter Head",
    {
        "doctype": "Role",
        "filters": [["is_custom", "=", 1]]
    },
    {"doctype": "Downtime Reason"},
    {"doctype": "Job Card Downtime"},
]
before_migrate = [
    "qcmc_logic.dynamic_reorder_setup.rename_before_migrate",
    "qcmc_logic.patches.repair_social_contact_dependency.execute",
    # This custom DocType must exist before fixtures such as Workflows are synced.
    "qcmc_logic.customs.maintenance_job_order.ensure_maintenance_job_order",
    "qcmc_logic.patches.setup_invoicing_clerk_role.execute",
]

after_migrate = [
    "qcmc_logic.patches.reorder_stock_entry_legacy_references.execute",
    "qcmc_logic.patches.retire_delivery_note_scheduling_fields.execute",
    "qcmc_logic.dynamic_reorder_setup.install",
    "qcmc_logic.dynamic_reorder_srf_setup.install",
    "qcmc_logic.dynamic_reorder_fg_setup.install",
    "qcmc_logic.picking_status.ensure_fields",
    "qcmc_logic.warehouse_transfer_connections.ensure_connections_fields",
    "qcmc_logic.patches.update_purchase_request_attention.execute",
    "qcmc_logic.patches.ensure_daily_job_schedule_permissions.execute",
    "qcmc_logic.patches.restore_daily_job_schedule_navigation.execute",
    "qcmc_logic.customs.maintenance_job_order.ensure_maintenance_job_order",
    "qcmc_logic.customs.stock_entry.remove_msjr_stock_entry_integration",
    "qcmc_logic.customs.machine_shop_job_request.ensure_msjr_permissions",
    "qcmc_logic.customs.machine_shop_repairs_and_project.ensure_msrp_permissions",
    "qcmc_logic.customs.daily_job_report.remove_obsolete_schedule_fields",
    "qcmc_logic.customs.issue_kanban.ensure_company_ticket_kanban",
    "qcmc_logic.customs.work_order_print_format.ensure_job_order_print_formats_use_a5",
    "qcmc_logic.patches.add_manufacturing_details_to_delivery_receipt_pr.execute",
    "qcmc_logic.patches.format_gaisano_customer_on_charge_invoices.execute",
    "qcmc_logic.patches.remove_retired_location_inventory_dimensions.execute",
    "qcmc_logic.patches.hide_purchase_invoice_item_location.execute",
    "qcmc_logic.customs.cancellation_workflow.ensure_active_workflows",
    # Apply last: any legacy Print Format fixture must not undo our QR template.
    "qcmc_logic.warehouse_transfer_print_format.ensure_warehouse_transfer_slip",
]

# # Or ensure it loads at boot
# app_include = [
#     "qcmc_logic.patches.monkey_patches"
# ]
# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "qcmc_logic",
# 		"logo": "/assets/qcmc_logic/logo.png",
# 		"title": "QCMC Logics",
# 		"route": "/qcmc_logic",
# 		"has_permission": "qcmc_logic.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/qcmc_logic/css/qcmc_logic.css"
app_include_js = [
    "/assets/qcmc_logic/js/smart_login.js?v=12",
    "/assets/qcmc_logic/js/desk_presence.js",
    "/assets/qcmc_logic/js/transaction_cancellation.js?v=3",
    "/assets/qcmc_logic/js/process_card_workbench_cache.js?v=20261110-2",
    "/assets/qcmc_logic/js/dynamic_reorder.js?v=20261126-v11",
    "/assets/qcmc_logic/js/reorder_calculation_batch.js?v=20261126-v2",
    "/assets/qcmc_logic/js/purchase_request_status.js",
    "/assets/qcmc_logic/js/hide_print_selection.js",
    "/assets/qcmc_logic/js/warehouse_access.js",
    "/assets/qcmc_logic/js/inventory_group_access.js",
    "/assets/qcmc_logic/js/warehouse_transfer.js",
    "/assets/qcmc_logic/js/customer_warehouse_defaults.js",
    "/assets/qcmc_logic/js/realtime_same_origin.js?v=20261015-2",
    "/assets/qcmc_logic/js/announcement_comments.js?v=20261015-10",
    "/assets/qcmc_logic/js/login_notices.js?v=20261015-celebration-launcher-16",
    "/assets/qcmc_logic/js/desk_notifications.js?v=20261016-6",
    "/assets/qcmc_logic/js/visible_horizontal_scroll.js?v=20261123-2",
    "/assets/qcmc_logic/js/link_dropdown_scroll.js?v=20261123-3",
    "/assets/qcmc_logic/js/purchase_invoice_hide_location.js?v=20261124-2",
    "/assets/qcmc_logic/js/list_column_resize.js?v=20261015-7",
    "/assets/qcmc_logic/js/grid_column_resize.js?v=20261109-1",
    "/assets/qcmc_logic/js/document_sidebar_toggle.js?v=20261015-22"
]


# include js, css files in header of web template
# web_include_css = "/assets/qcmc_logic/css/qcmc_logic.css"
web_include_js = ["/assets/qcmc_logic/js/smart_login.js?v=12"]
web_include_css = ["/assets/qcmc_logic/js/smart_login.css?v=12"]

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "qcmc_logic/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
page_js = {
    "warehouse-capacity-summary": "public/js/warehouse_capacity_summary.js",
}

# Dynamic Reorder custom DocType form scripts are included via app_include_js.
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "qcmc_logic/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
jinja = {
    "methods": [
        "qcmc_logic.api.hmo_print.get_hmo_plan_year_history",
        "qcmc_logic.customs.sales_order_print.get_sales_order_slip_items",
        "qcmc_logic.customs.weekly_production_plan_print.get_weekly_production_plan_print_rows",
        "qcmc_logic.wts_barcode.get_wts_code128_svg",
        "qcmc_logic.wts_qr.get_wts_qr_svg",
    ],
}

# Installation
# ------------

# before_install = "qcmc_logic.install.before_install"
# after_install = "qcmc_logic.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "qcmc_logic.uninstall.before_uninstall"
# after_uninstall = "qcmc_logic.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "qcmc_logic.utils.before_app_install"
# after_app_install = "qcmc_logic.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "qcmc_logic.utils.before_app_uninstall"
# after_app_uninstall = "qcmc_logic.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "qcmc_logic.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

scheduler_events = {
    "cron": {
		"*/5 * * * *": [
			"qcmc_logic.integrations.aika_gps.enqueue_enabled_trackers"
		],
        "*/30 * * * *": [
            "qcmc_logic.api.zkteco.fetch_and_insert_attendance_logs"
        ],
        "*/15 * * * *": ["qcmc_logic.dynamic_reorder_scheduler.monthly",
            "qcmc_logic.dynamic_reorder_replenishment.scheduled_drafts",
            "qcmc_logic.dynamic_reorder_srf.scheduled_srf"]
    }
}

# Testing
# -------

# before_tests = "qcmc_logic.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "qcmc_logic.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "qcmc_logic.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["qcmc_logic.utils.before_request"]
# after_request = ["qcmc_logic.utils.after_request"]

# Job Events
# ----------
# before_job = ["qcmc_logic.utils.before_job"]
# after_job = ["qcmc_logic.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"qcmc_logic.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Apply navigation and login details after cached boot data is loaded.
extend_bootinfo = [
    "qcmc_logic.customs.transaction_cancellation.extend_bootinfo",
    "qcmc_logic.api.login_notices.extend_bootinfo",
    "qcmc_logic.api.delivery_sidebar.hide_retired_reports",
]
# Dynamic Reorder starts Administrator-only until scoped permission tests pass.
for _reorder_doctype in (
    "SRF Schedule Settings", "SRF Execution History",
    "Replenishment Execution History", "Reorder Execution History", "Reorder Settings", "Reorder Schedule Settings", "Reorder Policy",
    "Reorder Policy Mapping", "Seasonal Demand Profile",
    "Item Reorder Override", "Reorder Calculation History","Reorder Calculation Batch","Reorder Calculation Item",
):
    permission_query_conditions[_reorder_doctype] = "qcmc_logic.dynamic_reorder_permissions.query"
    has_permission[_reorder_doctype] = "qcmc_logic.dynamic_reorder_permissions.has_permission"
