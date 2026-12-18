from contextlib import contextmanager

import frappe
from erpnext.stock.utils import get_incoming_rate
from erpnext.accounts.general_ledger import make_reverse_gl_entries
from erpnext.stock.serial_batch_bundle import SerialBatchBundle
from qcmc_logic.utils import (
    get_user_allowed_warehouses,
    _get_material_request_warehouses,
    _get_warehouse_is_province,
    _is_same_location_provincial_transfer,
)
from frappe.utils import nowdate, nowtime, cint, flt, getdate
from erpnext.stock.stock_ledger import make_sl_entries
from qcmc_logic.overrides.putaway_rule_dimension import (
    get_dimension_putaway_for_item,
    get_dimension_values,
    get_rule_dimension_values,
)
from qcmc_logic.overrides.pick_list import (
    update_pick_list_progress,
    validate_pick_list_references,
)


@frappe.whitelist()
def validate(self):
    if frappe.session.user == "Administrator":
        return

    allowed = get_user_allowed_warehouses(frappe.session.user, require_transact=True)

    if self.source_warehouse not in allowed:
        frappe.throw("You are not allowed to transact from this source warehouse.")


def _skip_warehouse_access_checks():
    return frappe.session.user == "Administrator"


def _set_company_fields(doc):
    if doc.source_warehouse:
        doc.source_company = frappe.db.get_value("Warehouse", doc.source_warehouse, "company")
    if doc.target_warehouse:
        doc.target_company = frappe.db.get_value("Warehouse", doc.target_warehouse, "company")


def _get_warehouse_location(warehouse):
    if not warehouse:
        return None
    return frappe.db.get_value("Warehouse", warehouse, "custom_location")


def _get_location_for_dimension(warehouse, company):
    return _get_warehouse_location(warehouse)


def _require_location_for_dimension(warehouse, company):
    location = _get_location_for_dimension(warehouse, company)
    if not location:
        frappe.throw(
            "Location is required for Warehouse Transfer accounting. "
            "Set Custom Location on Warehouse {0} for company {1}.".format(
                warehouse,
                company,
            )
        )
    return location


def _stock_ledger_location_is_storage_location():
    field = frappe.db.get_value(
        "Custom Field",
        {"dt": "Stock Ledger Entry", "fieldname": "location"},
        ["options"],
        as_dict=True,
    )
    return bool(field and field.options == "Storage Location")


def _set_stock_ledger_accounting_location(sle, warehouse, company):
    if not _stock_ledger_location_is_storage_location():
        sle.location = _require_location_for_dimension(warehouse, company)


def _validate_source_warehouse_access(doc):
    if _skip_warehouse_access_checks() or not doc.source_warehouse:
        return

    allowed = set(get_user_allowed_warehouses(frappe.session.user, require_transact=True))
    if doc.source_warehouse not in allowed:
        frappe.throw("You are not allowed to create transfers from this source warehouse.")


def _validate_material_request_references(doc):
    reference_names = []
    reference_names.extend(
        _get_row_material_request(row) for row in (doc.get("transfer_items") or []) if _get_row_material_request(row)
    )

    for material_request in set(reference_names):
        mr = frappe.db.get_value(
            "Material Request",
            material_request,
            ["docstatus", "company", "material_request_type", "status", "custom_replenishment_history"],
            as_dict=True, for_update=True,
        )
        if not mr:
            frappe.throw(f"Material Request {material_request} does not exist.")
        if mr.docstatus != 1:
            frappe.throw(f"Material Request {material_request} must be submitted.")
        if mr.get("custom_replenishment_history") and mr.get("status")=="Stopped" and (doc.docstatus!=1 or not doc.get_doc_before_save() or doc.get_doc_before_save().docstatus==0):
            frappe.throw(f"Reorder Management Material Request {material_request} is closed.")
        if mr.material_request_type != "Material Transfer":
            frappe.throw(
                f"Material Request {material_request} must be a Material Transfer request."
            )
        if doc.source_company and doc.target_company and mr.company not in (doc.source_company, doc.target_company):
            frappe.throw(
                f"Material Request {material_request} belongs to {mr.company}, "
                "which is not part of this transfer."
            )

        mr_source, mr_target = _get_material_request_warehouses(material_request)
        if doc.source_warehouse and mr_source and mr_source != doc.source_warehouse:
            frappe.throw(
                f"Material Request {material_request} source warehouse does not match this transfer."
            )
        if doc.target_warehouse and mr_target and mr_target != doc.target_warehouse:
            frappe.throw(
                f"Material Request {material_request} target warehouse does not match this transfer."
            )

    _validate_material_request_quantities(doc)


def _validate_material_request_quantities(doc):
    """Validate exact MR item links and ensure submitted transfers cannot over-serve them."""
    transfer_rows = [
        row for row in (doc.get("transfer_items") or [])
        if _get_row_material_request(row) and flt(row.issued_qty) > 0
    ]
    if not transfer_rows:
        return

    grouped = {}
    for row in transfer_rows:
        mr_name = _get_row_material_request(row)
        mr_item_name = row.get("material_request_item")
        if mr_item_name:
            mr_item = frappe.db.get_value(
                "Material Request Item", mr_item_name,
                ["parent", "item_code", "stock_qty", "ordered_qty"], as_dict=True,
            )
            if not mr_item or mr_item.parent != mr_name:
                frappe.throw(
                    f"Material Request Item {mr_item_name} does not belong to Material Request {mr_name}."
                )
            if mr_item.item_code != row.item_code:
                frappe.throw(
                    f"Item {row.item_code} does not match Material Request Item {mr_item_name}."
                )
            item_warehouses = frappe.db.get_value(
                "Material Request Item", mr_item_name,
                ["from_warehouse", "warehouse"], as_dict=True,
            )
            if item_warehouses.from_warehouse and item_warehouses.from_warehouse != doc.source_warehouse:
                frappe.throw(f"Material Request Item {mr_item_name} source warehouse does not match this transfer.")
            if item_warehouses.warehouse and item_warehouses.warehouse != doc.target_warehouse:
                frappe.throw(f"Material Request Item {mr_item_name} target warehouse does not match this transfer.")
            key = (mr_name, mr_item_name)
            grouped.setdefault(key, {"row": mr_item, "qty": 0})["qty"] += flt(row.issued_qty)
            continue

        # Historical references may omit the child row. Resolve only a unique item match.
        matches = frappe.get_all(
            "Material Request Item",
            filters={"parent": mr_name, "item_code": row.item_code},
            fields=["name", "parent", "item_code", "stock_qty", "ordered_qty"],
            limit_page_length=2,
        )
        if len(matches) != 1:
            frappe.throw(
                f"Warehouse Transfer row {row.idx} must reference an exact Material Request Item; "
                "the historical reference is missing or ambiguous."
            )
        mr_item = matches[0]
        key = (mr_name, mr_item.name)
        grouped.setdefault(key, {"row": mr_item, "qty": 0})["qty"] += flt(row.issued_qty)

    for (mr_name, mr_item_name), entry in grouped.items():
        # Ordered Qty is recalculated on submission, so derive prior submitted
        # issuance directly and lock the parent Material Request against races.
        frappe.db.sql(
            "select name from `tabMaterial Request` where name=%s for update", mr_name
        )
        prior = frappe.db.sql(
            """
            select coalesce(sum(wtd.issued_qty), 0)
            from `tabWarehouse Transfer Details` wtd
            inner join `tabWarehouse Transfer` wt on wt.name = wtd.parent
            where wt.docstatus = 1
                and wt.name != %(current)s
                and ifnull(wt.transfer_status, '') in ('Transferred', 'Received')
                and wtd.material_request = %(mr)s
                and wtd.material_request_item = %(item)s
            """,
            {"current": doc.name or "", "mr": mr_name, "item": mr_item_name},
        )[0][0]
        limit = flt(entry["row"].stock_qty)
        requested = flt(entry["qty"])
        precision = frappe.get_meta("Material Request Item").get_field("ordered_qty").precision or 3
        if flt(flt(prior) + requested, precision) > flt(limit, precision):
            frappe.throw(
                f"Warehouse Transfer would exceed the remaining quantity for Material Request Item "
                f"{mr_item_name}. Remaining: {flt(max(0, limit - flt(prior)), precision)}."
            )


@frappe.whitelist()
def get_transfer_action_state(warehouse_transfer):
    """Read-only menu state: draft pick, ready to transfer, then receive."""
    doc = frappe.get_doc("Warehouse Transfer", warehouse_transfer)
    doc.check_permission("read")
    if doc.transfer_type not in ("Warehouse Transfer", "Intercompany Warehouse Transfer", "Provincial Warehouse Transfer"):
        return {"managed": False}
    if doc.docstatus == 1 and doc.transfer_status == "Transferred":
        return {"managed": True, "stage": "receive"}
    if doc.docstatus != 0 or doc.transfer_status != "Draft":
        return {"managed": True, "stage": "closed"}

    linked = {row.against_pick_list for row in (doc.get("transfer_items") or [])
              if row.get("against_pick_list")
              and frappe.db.exists("Pick List", {"name": row.against_pick_list, "docstatus": ["!=", 2]})}
    from qcmc_logic.warehouse_transfer_allocation import warehouse_has_storage_locations
    if not linked and not warehouse_has_storage_locations(doc.source_warehouse):
        return {"managed": True, "stage": "transfer"}
    if not linked:
        return {"managed": True, "stage": "pick"}

    # A draft Pick List is not sufficient to issue inventory.
    try:
        require_submitted_pick_list_before_transfer(doc)
    except (frappe.ValidationError, frappe.DoesNotExistError):
        return {"managed": True, "stage": "pending"}
    return {"managed": True, "stage": "transfer", "pick_list": sorted(linked)[0]}


@frappe.whitelist()
def can_transfer_with_pick_list(warehouse_transfer):
    """Read-only eligibility check for the Warehouse Transfer action menu."""
    doc = frappe.get_doc("Warehouse Transfer", warehouse_transfer)
    doc.check_permission("read")
    if doc.docstatus != 0 or doc.transfer_status != "Draft":
        return False
    if doc.transfer_type not in ("Warehouse Transfer", "Intercompany Warehouse Transfer", "Provincial Warehouse Transfer"):
        return True
    try:
        require_submitted_pick_list_before_transfer(doc)
    except (frappe.ValidationError, frappe.DoesNotExistError):
        return False
    return True


def require_submitted_pick_list_before_transfer(doc, method=None):
    """Do not issue warehouse stock until all positive issued quantities are picked.

    Drafts remain editable so a Pick List can be created and submitted first.
    Enforced server-side for workflow submission and API submission alike.
    """
    if doc.transfer_type not in ("Warehouse Transfer", "Intercompany Warehouse Transfer", "Provincial Warehouse Transfer"):
        return

    issued_rows = [row for row in (doc.get("transfer_items") or []) if flt(row.issued_qty) > 0]
    from qcmc_logic.warehouse_transfer_allocation import warehouse_has_storage_locations
    if not warehouse_has_storage_locations(doc.source_warehouse) and not any(
        row.get('against_pick_list') for row in issued_rows
    ):
        return
    missing = [str(row.idx) for row in issued_rows if not row.get("against_pick_list")]
    if not issued_rows or missing:
        detail = " (item rows: {0})".format(", ".join(missing)) if missing else ""
        frappe.throw(
            "Cannot Transfer: a submitted Pick List is required for every issued item{0}. "
            "Save this draft, use Actions > Create Pick List, complete picking and submit "
            "the Pick List before transferring.".format(detail)
        )

    # Existing reference validator checks submitted status, matching source
    # warehouse, quantities and that no quantities have already been issued.
    validate_pick_list_references(doc)


def validate_transfer_type_rules(doc, method=None):
    _set_company_fields(doc)

    if not doc.source_warehouse or not doc.target_warehouse or not doc.transfer_type:
        return

    if doc.source_warehouse == doc.target_warehouse:
        frappe.throw("Source Warehouse and Target Warehouse cannot be the same.")

    source_company = doc.source_company
    target_company = doc.target_company
    source_warehouse_type = frappe.db.get_value("Warehouse", doc.source_warehouse, "warehouse_type")
    target_warehouse_type = frappe.db.get_value("Warehouse", doc.target_warehouse, "warehouse_type")
    source_is_province = _get_warehouse_is_province(doc.source_warehouse)
    target_is_province = _get_warehouse_is_province(doc.target_warehouse)

    if doc.transfer_type == "Warehouse Transfer":
        if source_company != target_company:
            frappe.throw("Warehouse Transfer requires source and target warehouses from the same company.")
        if source_warehouse_type != target_warehouse_type:
            frappe.throw("Warehouse Transfer requires source and target warehouses with the same warehouse type.")
        if target_is_province:
            frappe.throw("Warehouse Transfer cannot use a provincial target warehouse.")

    elif doc.transfer_type == "Intercompany Warehouse Transfer":
        if source_company == target_company:
            frappe.throw("Intercompany Warehouse Transfer requires source and target warehouses from different companies.")
        if source_warehouse_type != target_warehouse_type:
            frappe.throw("Intercompany Warehouse Transfer requires source and target warehouses with the same warehouse type.")
        if source_is_province and target_is_province and not (
            _is_same_location_provincial_transfer(doc.source_warehouse, doc.target_warehouse)
        ):
            frappe.throw("Intercompany transfers between provincial warehouses require the same Location.")
        if target_is_province and not source_is_province and not any(
            _get_row_material_request(row) for row in (doc.get("transfer_items") or [])
        ):
            frappe.throw(
                "A plant-to-provincial intercompany transfer must serve a submitted Material Transfer request."
            )

    elif doc.transfer_type == "Provincial Warehouse Transfer":
        if not target_is_province:
            frappe.throw("Provincial Warehouse Transfer requires a provincial target warehouse.")

    # A scanner-confirmed receiving operation is an update of a submitted
    # WTS, not a new source issue. Its destination-warehouse transaction
    # permission is checked by the scanner endpoint and by
    # _validate_receiving_update; do not additionally require source
    # warehouse transaction permission from the Picker.
    scanner_receipt = (
        doc.docstatus == 1 and doc.transfer_status == "Received"
        and doc.flags.get("qcmc_wts_scanner_receipt")
    )
    # The WTS Checker records actual Received Qty while still Transferred.
    # Authorization is enforced by the scanner endpoint, independent of
    # stock-issue/receipt transaction permissions for this non-posting update.
    scanner_check = (
        doc.docstatus == 1 and doc.transfer_status == "Transferred"
        and doc.flags.get("qcmc_wts_checker_sync")
    )
    if not (scanner_receipt or scanner_check):
        _validate_source_warehouse_access(doc)
    _validate_material_request_references(doc)
    validate_pick_list_references(doc)
    if doc.docstatus == 0 and doc.transfer_status == "Transferred":
        require_submitted_pick_list_before_transfer(doc)


def validate_update_after_submit(doc, method):
    previous = doc.get_doc_before_save()

    if doc.transfer_status == "Received":
        if previous and previous.transfer_status == "Received":
            frappe.throw("Cannot update a Warehouse Transfer after it has been marked as 'Received'.")
        _validate_receiving_update(doc, previous)
    elif previous and previous.transfer_status == "Transferred" and doc.transfer_status == "Transferred":
        _validate_receiving_update(doc, previous)


def _validate_receiving_update(doc, previous):
    if _skip_warehouse_access_checks():
        return

    # Scanner Checker may save only the physical receipt quantities before
    # allocation/stock posting. The source warehouse access is checked by the
    # scanner endpoint and the protected-row validation below remains active.
    if not (doc.transfer_status == "Transferred" and doc.flags.get("qcmc_wts_checker_sync")):
        transact_whs = set(get_user_allowed_warehouses(frappe.session.user, require_transact=True))
        if doc.target_warehouse not in transact_whs:
            frappe.throw("You are not allowed to receive transfers for this target warehouse.")

    if not previous:
        return

    protected_fields = (
        "transfer_type",
        "source_warehouse",
        "source_company",
        "target_warehouse",
        "target_company",
        "date_transferred",
    )
    for field in protected_fields:
        if not _same_protected_value(doc.get(field), previous.get(field), field):
            frappe.throw(f"Receivers cannot modify {frappe.unscrub(field)}.")

    previous_items = {row.name: row for row in (previous.get("transfer_items") or [])}
    current_items = {row.name: row for row in (doc.get("transfer_items") or []) if row.name}

    deleted = [row.item_code for name, row in previous_items.items() if name not in current_items]
    if deleted:
        frappe.throw("Receivers cannot delete transferred item rows.")

    for row in doc.get("transfer_items") or []:
        if flt(row.received_qty) < 0:
            frappe.throw("Received Qty cannot be negative.")

        if row.name in previous_items:
            previous_row = previous_items[row.name]
            for field in (
                "item_code",
                "item_name",
                "uom",
                "issued_qty",
                "reference_doc",
                "material_request",
                "material_request_item",
                "against_pick_list",
                "pick_list_item",
            ):
                if row.get(field) != previous_row.get(field):
                    frappe.throw("Receivers can only modify Received Qty on existing item rows.")
        else:
            if not row.item_code:
                frappe.throw("Item is required for receiver-added rows.")
            if flt(row.issued_qty) != 0:
                frappe.throw("Receiver-added item rows must have Issued Qty set to 0.")


def _same_protected_value(current, previous, fieldname):
    if fieldname in {"date_transferred"}:
        if not current and not previous:
            return True
        return getdate(current) == getdate(previous)

    return current == previous


def on_submit(doc, method=None):
    """Post the source side when the transfer is submitted.

    Workflow can set transfer_status around the submit event, so source posting
    is intentionally based on docstatus and guarded by existing SLE checks.
    """
    if doc.docstatus == 1:
        require_submitted_pick_list_before_transfer(doc)
        create_source_stock_entry(doc.name)
        update_material_request_progress(doc.name)
        update_pick_list_progress(doc.name)
        if doc.source_company != doc.target_company:
            create_intercompany_gl(doc.name, source=True)


def on_update_after_submit(doc, method=None):
    """Handles workflow transitions after document is submitted (docstatus = 1)."""
    previous = doc.get_doc_before_save()
    validate_update_after_submit(doc, method)

    new_state = doc.transfer_status
    previous_state = previous.transfer_status if previous else None

    if new_state == "Received" and previous_state != "Received":
        ensure_date_received(doc)
        create_source_stock_entry(doc.name)
        create_target_stock_entry(doc.name)
        from qcmc_logic.warehouse_transfer_allocation import submit_allocations, refresh_allocation_table
        submit_allocations(doc)
        if doc.get("custom_storage_allocation_enabled"):
            refresh_allocation_table(doc, persist=True)
        update_material_request_progress(doc.name)
        update_pick_list_progress(doc.name)
        if doc.source_company != doc.target_company:
            create_intercompany_gl(doc.name, source=False)


def ensure_date_received(doc):
    if doc.get("transfer_status") != "Received" or doc.get("date_received"):
        return

    doc.date_received = nowdate()
    frappe.db.set_value(
        doc.doctype,
        doc.name,
        "date_received",
        doc.date_received,
        update_modified=False,
    )


def get_in_transit_wh(warehouse):
    return frappe.db.get_value("Warehouse", warehouse, "default_in_transit_warehouse")


def _get_row_material_request(row):
    material_request = row.get("material_request")
    if material_request:
        return material_request

    # Backward compatibility for rows created before Reference Doc became Remarks.
    reference_doc = row.get("reference_doc")
    if reference_doc and frappe.db.exists("Material Request", reference_doc):
        return reference_doc

    return None


def _has_stock_ledger_entries(doc, warehouse=None, positive=None):
    filters = {
        "voucher_type": "Warehouse Transfer",
        "voucher_no": doc.name,
        "is_cancelled": 0,
    }
    if warehouse:
        filters["warehouse"] = warehouse
    if positive is True:
        filters["actual_qty"] = [">", 0]
    elif positive is False:
        filters["actual_qty"] = ["<", 0]

    return frappe.db.exists("Stock Ledger Entry", filters)


def _has_posted_transfer_sles(doc, positive):
    detail_names = [row.name for row in (doc.get("transfer_items") or []) if row.name]
    if not detail_names:
        return _has_stock_ledger_entries(doc, positive=positive)

    filters = {
        "voucher_type": "Warehouse Transfer",
        "voucher_no": doc.name,
        "voucher_detail_no": ["in", detail_names],
        "is_cancelled": 0,
    }
    filters["actual_qty"] = [">", 0] if positive else ["<", 0]
    return frappe.db.exists("Stock Ledger Entry", filters)


def _has_gl_entries(doc, source=True):
    company = doc.source_company if source else doc.target_company
    side = "Source" if source else "Target"
    return frappe.db.exists(
        "GL Entry",
        {
            "voucher_type": "Warehouse Transfer",
            "voucher_no": doc.name,
            "company": company,
            "remarks": ["like", f"{side} side entry for WT {doc.name}%"],
            "is_cancelled": 0,
        },
    )


def _transfer_valuation_rate(item_code, warehouse, company, posting_date, posting_time):
    """Use the source stock rate, then the Item valuation when stock has no value."""
    rate = flt(get_incoming_rate({
        "item_code": item_code,
        "warehouse": warehouse,
        "posting_date": posting_date,
        "posting_time": posting_time,
        "company": company,
    }, raise_error_if_no_rate=False))
    if rate > 0:
        return rate
    return flt(frappe.db.get_value("Item", item_code, "valuation_rate"))

def create_source_stock_entry(docname):
    doc = frappe.get_doc("Warehouse Transfer", docname)
    try:
        if _has_posted_transfer_sles(doc, positive=False):
            return

        sl_entries = []
        posting_date = doc.date_transferred or nowdate()
        posting_time = nowtime()

        for item in doc.transfer_items:
            qty = float(item.issued_qty or 0)
            if qty <= 0:
                continue

            from qcmc_logic.warehouse_transfer_allocation import uses_allocation, stock_quantity
            if uses_allocation(doc):
                qty, stock_item = stock_quantity(item, qty)
                if not stock_item.is_stock_item:
                    continue
            # Build the SLE as a frappe._dict so code that uses row.warehouse works
            sle = frappe._dict({
                "item_code": item.item_code,
                "warehouse": doc.source_warehouse,          # required by some code paths
                "posting_date": posting_date,
                "posting_time": posting_time,
                "voucher_type": "Warehouse Transfer",       # keep audit trail
                "voucher_no": doc.name,
                "voucher_detail_no": item.name,             # safe identifier
                "actual_qty": -1 * qty,                     # negative for source issue
                "company": doc.source_company,
                "stock_uom": frappe.get_cached_value("Item", item.item_code, "stock_uom") \
                             or frappe.db.get_value("Item", item.item_code, "stock_uom"),
                # ERPNext uses outgoing_rate when issuing stock whose ledger rate is zero.
                "incoming_rate": 0.0,
                "outgoing_rate": _transfer_valuation_rate(
                    item.item_code, doc.source_warehouse, doc.source_company,
                    posting_date, posting_time,
                ),
                "valuation_rate": 0.0,
                "stock_value_difference": 0.0,
                "is_cancelled": 0,
            })
            _set_stock_ledger_accounting_location(
                sle,
                doc.source_warehouse,
                doc.source_company,
            )

            sl_entries.append(sle)

        if not sl_entries:
            frappe.msgprint(f"No valid items to post for Warehouse Transfer {doc.name}")
            return

        # Debug: log first SLE structure to help trace problems in logs
        try:
            frappe.logger().info(f"[create_source_stock_entry] first_sle: {sl_entries[0]}")
        except Exception:
            pass

        # Check the header destination before the source issue, then check
        # the actual routed warehouse again at receiving.
        from qcmc_logic.physical_count_movement_guard_v2 import guard_ledger_rows,guard_warehouse_transfer_identity
        from qcmc_logic.physical_count_tracked_publication_v2 import schema_ready
        from qcmc_logic.physical_count_reservation_v2 import _lock_warehouse
        issued={(r.warehouse,r.item_code,None) for r in sl_entries}
        receiving={(doc.target_warehouse,r.item_code,None) for r in sl_entries if doc.target_warehouse}
        if schema_ready():
            for warehouse in sorted({w for w,_,_ in issued|receiving}):_lock_warehouse(warehouse)
        guard_ledger_rows(sl_entries)
        # Do not reserve a destination before it is physically received.
        # The target posting function independently checks the actual routed
        # warehouse if a putaway rule changes the final destination.
        guard_warehouse_transfer_identity(issued|receiving)
        make_sl_entries(sl_entries, allow_negative_stock=True)

        frappe.msgprint(f"✅ Source Stock Ledger Entries created for Warehouse Transfer {doc.name}")

    except Exception as e:
        # rethrow with simple message for UI
        frappe.throw(f"Error creating source Stock Ledger Entry: {e}")

def create_target_stock_entry(docname):

    doc = frappe.get_doc("Warehouse Transfer", docname)
    try:
        if _has_posted_transfer_sles(doc, positive=True):
            return

        sl_entries = []
        posting_date = doc.date_received or nowdate()
        posting_time = nowtime()

        for item in doc.transfer_items:
            qty = float(item.received_qty or 0)
            if qty <= 0:
                continue

            from qcmc_logic.warehouse_transfer_allocation import uses_allocation, stock_quantity
            if uses_allocation(doc):
                qty, stock_item = stock_quantity(item, qty)
                if not stock_item.is_stock_item:
                    continue
                putaway_rule = None
            else:
                putaway_rule = get_dimension_putaway_for_item(
                    item.item_code,
                    doc.target_company,
                    source_warehouse=doc.source_warehouse,
                    item_dimensions=get_dimension_values(item),
                )
            target_warehouse = putaway_rule.warehouse if putaway_rule else doc.target_warehouse
            # Build the SLE as a frappe._dict so code that uses row.warehouse works
            sle = frappe._dict({
                "item_code": item.item_code,
                "warehouse": target_warehouse,          # required by some code paths
                "posting_date": posting_date,
                "posting_time": posting_time,
                "voucher_type": "Warehouse Transfer",       # keep audit trail
                "voucher_no": doc.name,
                "voucher_detail_no": item.name,             # safe identifier
                "actual_qty": qty,                     # negative for source issue
                "company": doc.target_company,
                "stock_uom": frappe.get_cached_value("Item", item.item_code, "stock_uom") \
                             or frappe.db.get_value("Item", item.item_code, "stock_uom"),
                "incoming_rate": _transfer_valuation_rate(
                    item.item_code, doc.source_warehouse, doc.source_company,
                    doc.date_transferred or posting_date, posting_time,
                ),
                "valuation_rate": 0.0,
                "stock_value_difference": 0.0,
                "is_cancelled": 0,
            })
            _set_stock_ledger_accounting_location(
                sle,
                doc.target_warehouse,
                doc.target_company,
            )
            if putaway_rule:
                sle.update(get_rule_dimension_values(putaway_rule))

            sl_entries.append(sle)

        if not sl_entries:
            frappe.throw(
                f"No received quantities to post for Warehouse Transfer {doc.name}. "
                "Save Received Qty before marking the transfer as Received."
            )

        # Debug: log first SLE structure to help trace problems in logs
        try:
            frappe.logger().info(f"[create_target_stock_entry] first_sle: {sl_entries[0]}")
        except Exception:
            pass

        # Create SLEs (this updates Bin and inserts Stock Ledger Entries)
        from qcmc_logic.physical_count_movement_guard_v2 import guard_ledger_rows
        guard_ledger_rows(sl_entries)
        from qcmc_logic.physical_count_movement_guard_v2 import guard_warehouse_transfer_identity
        guard_warehouse_transfer_identity({(r.warehouse,r.item_code,None) for r in sl_entries})
        make_sl_entries(sl_entries, allow_negative_stock=True)

        frappe.msgprint(f"✅ Target Stock Ledger Entries created for Warehouse Transfer {doc.name}")

    except Exception as e:

        # rethrow with simple message for UI
        frappe.throw(f"Error creating target Stock Ledger Entry: {e}")

def create_intercompany_gl(docname, source=True):

    doc = frappe.get_doc("Warehouse Transfer", docname)
    if _has_gl_entries(doc, source=source):
        return

    totals_by_mapping = {}
    missing_mappings = set()
    # Store cost_center and location per mapping key for later use
    mapping_meta = {}

    for row in doc.transfer_items:
        inventory_group = frappe.get_value("Item", row.item_code, "custom_inventory_group")
        # Get selling cost center from Item Default
        cost_center = frappe.db.get_value(
            "Item Default",
            {"parent": row.item_code, "company": doc.source_company if source else doc.target_company},
            "selling_cost_center"
        ) or frappe.get_value("Company", doc.source_company if source else doc.target_company, "cost_center")
        warehouse = doc.source_warehouse if source else doc.target_warehouse
        company = doc.source_company if source else doc.target_company
        location = _require_location_for_dimension(warehouse, company)
        mapping = frappe.get_value(
            "Intercompany Expense Mapping",
            {
                "source_company": doc.source_company,
                "target_company": doc.target_company,
                "inventory_group": inventory_group,
                "is_active": 1
            },
            [
                "source_inv_account",
                "source_cogs_account",
                "source_revenue_account",
                "source_expense_account",
                "target_revenue_account",
                "target_expense_account"
            ],
            as_dict=True
        )


        if mapping:
            frappe.log(f"✅ Mapping found for {inventory_group}:\n{frappe.as_json(mapping, indent=2)}")
        else:
            frappe.log(f"❌ No mapping found for {inventory_group} ({doc.source_company} → {doc.target_company})")
        if not mapping:
            missing_mappings.add(str(inventory_group))
            continue

        qty = (row.issued_qty or 0) if source else (row.received_qty or 0)
        rate = _transfer_valuation_rate(
            row.item_code, doc.source_warehouse, doc.source_company,
            (doc.date_transferred if source else doc.date_received) or nowdate(), nowtime(),
        )
        amount = qty * rate

        key = (
            mapping.source_inv_account,
            mapping.source_cogs_account,
            mapping.source_revenue_account,
            mapping.source_expense_account,
            mapping.target_revenue_account,
            mapping.target_expense_account
        )
        totals_by_mapping.setdefault(key, 0.0)
        totals_by_mapping[key] += amount
        # Store cost_center and location for this mapping key
        mapping_meta[key] = {"cost_center": cost_center, "location": location}

    if missing_mappings:
        frappe.throw(f"⚠️ No active Intercompany Expense Mapping found for Inventory Group(s): "
                     f"{', '.join(sorted(missing_mappings))}")

    posting_date = doc.date_transferred if source else doc.date_received
    company = doc.source_company if source else doc.target_company

    gl_entries = []

    for accounts, total_amount in totals_by_mapping.items():
        src_inv, src_cogs, src_rev, src_exp, tgt_rev, tgt_exp = accounts
        meta = mapping_meta.get(accounts, {})
        cost_center = meta.get("cost_center")
        location = meta.get("location")
        frappe.log(f"🔎 Debug row for {row.item_code}: qty={qty}, rate={rate}, amount={amount}, source={source}")
        if not total_amount:
            continue

        if source:
            # Credit Inventory
            gl_entries.append({
                "account": src_inv,
                "credit": total_amount,
                "debit": 0,
                "company": company,
                "voucher_type": "Warehouse Transfer",
                "voucher_no": doc.name,
                "posting_date": posting_date,
                "location": location,
                "remarks": f"Source side entry for WT {doc.name}"
            })
            # Debit COGS (use cost_center and location)
            gl_entries.append({
                "account": src_cogs,
                "debit": total_amount,
                "credit": 0,
                "company": company,
                "voucher_type": "Warehouse Transfer",
                "voucher_no": doc.name,
                "posting_date": posting_date,
                "remarks": f"Source side entry for WT {doc.name}",
                "cost_center": cost_center,
                "location": location
            })
            # Credit Sales Revenue (use cost_center and location)
            gl_entries.append({
                "account": src_exp,
                "credit": total_amount,
                "debit": 0,
                "company": company,
                "voucher_type": "Warehouse Transfer",
                "voucher_no": doc.name,
                "posting_date": posting_date,
                "remarks": f"Source side entry for WT {doc.name}",
                "cost_center": cost_center,
                "location": location
            })
            # Debit Accounts Receivable
            gl_entries.append(_with_required_party({
                "account": src_rev,
                "debit": total_amount,
                "credit": 0,
                "company": company,
                "voucher_type": "Warehouse Transfer",
                "voucher_no": doc.name,
                "posting_date": posting_date,
                "location": location,
                "remarks": f"Source side entry for WT {doc.name}"
            }, company=doc.target_company, party_type="Customer"))
        else:
            # target company entries
            # Debit Inventory
            gl_entries.append({
                "account": tgt_rev,
                "debit": total_amount,
                "credit": 0,
                "company": company,
                "voucher_type": "Warehouse Transfer",
                "voucher_no": doc.name,
                "posting_date": posting_date,
                "location": location,
                "remarks": f"Target side entry for WT {doc.name}"
            })
            # Credit Accounts Payable (use location)
            gl_entries.append(_with_required_party({
                "account": tgt_exp,
                "credit": total_amount,
                "debit": 0,
                "company": company,
                "voucher_type": "Warehouse Transfer",
                "voucher_no": doc.name,
                "posting_date": posting_date,
                "remarks": f"Target side entry for WT {doc.name}",
                "location": location
            }, company=doc.source_company, party_type="Supplier"))

    if not gl_entries:
        frappe.throw("⚠️ No valid Intercompany mappings found. GL Entries not created.")

    for gle in gl_entries:
        gle_doc = frappe.get_doc({
            "doctype": "GL Entry",
            **gle
        })
        gle_doc.insert(ignore_permissions=True)
        gle_doc.submit()

    frappe.msgprint(f"✅ Intercompany GL Entries created for {doc.name}")


def _with_required_party(gl_entry, company, party_type):
    account_type = frappe.db.get_value("Account", gl_entry.get("account"), "account_type")
    required_party_type = None
    if account_type == "Receivable":
        required_party_type = "Customer"
    elif account_type == "Payable":
        required_party_type = "Supplier"

    if not required_party_type:
        return gl_entry

    if required_party_type != party_type:
        frappe.throw(
            "{0} is a {1} account, but Warehouse Transfer is trying to use {2} as party type.".format(
                frappe.bold(gl_entry.get("account")),
                account_type,
                party_type,
            )
        )

    party = _get_intercompany_party(company, party_type)
    if not party:
        frappe.throw(
            "Set up a {0} master for company {1} before posting intercompany Warehouse Transfer GL. "
            "The {2} account requires a valid {0} party.".format(
                party_type,
                frappe.bold(company),
                frappe.bold(gl_entry.get("account")),
            )
        )

    gl_entry["party_type"] = party_type
    gl_entry["party"] = party
    return gl_entry


def _get_intercompany_party(company, party_type):
    party_name_field = "customer_name" if party_type == "Customer" else "supplier_name"
    company_abbr = frappe.db.get_value("Company", company, "abbr")

    for value in (company, company_abbr):
        if not value:
            continue

        party = frappe.db.get_value(party_type, value, "name")
        if party:
            return party

        party = frappe.db.get_value(party_type, {party_name_field: value}, "name")
        if party:
            return party

    return None


def update_material_request_progress(docname):
    doc = frappe.get_doc("Warehouse Transfer", docname)
    material_requests = {
        _get_row_material_request(row)
        for row in (doc.get("transfer_items") or [])
        if _get_row_material_request(row)
    }

    for material_request in material_requests:
        mr = frappe.get_doc("Material Request", material_request)
        mr_item_names = [row.name for row in mr.get("items") or []]
        if not mr_item_names:
            continue

        transferred_by_item = frappe._dict()
        received_by_item = frappe._dict()
        # Aggregate exact links first. Legacy rows without child references are
        # allocated only when the MR contains one row for that item code.
        exact_rows = frappe.db.sql(
            """
            select wtd.material_request_item, sum(wtd.issued_qty) as issued_qty,
                sum(case when wt.transfer_status = 'Received' then wtd.received_qty else 0 end) as received_qty
            from `tabWarehouse Transfer Details` wtd
            inner join `tabWarehouse Transfer` wt on wt.name = wtd.parent
            where wt.docstatus = 1
                and ifnull(wt.transfer_status, '') in ('Transferred', 'Received')
                and (wtd.material_request = %(mr)s or wtd.reference_doc = %(mr)s)
                and ifnull(wtd.material_request_item, '') != ''
            group by wtd.material_request_item
            """,
            {"mr": material_request}, as_dict=True,
        )
        valid_item_names = set(mr_item_names)
        for row in exact_rows:
            if row.material_request_item in valid_item_names:
                transferred_by_item[row.material_request_item] = flt(row.issued_qty)
                received_by_item[row.material_request_item] = flt(row.received_qty)

        legacy_rows = frappe.db.sql(
            """
            select wtd.item_code, sum(wtd.issued_qty) as issued_qty,
                sum(case when wt.transfer_status = 'Received' then wtd.received_qty else 0 end) as received_qty
            from `tabWarehouse Transfer Details` wtd
            inner join `tabWarehouse Transfer` wt on wt.name = wtd.parent
            where wt.docstatus = 1
                and ifnull(wt.transfer_status, '') in ('Transferred', 'Received')
                and (wtd.material_request = %(mr)s or wtd.reference_doc = %(mr)s)
                and ifnull(wtd.material_request_item, '') = ''
            group by wtd.item_code
            """,
            {"mr": material_request}, as_dict=True,
        )
        for row in legacy_rows:
            matches = [item for item in mr.items if item.item_code == row.item_code]
            if len(matches) == 1:
                transferred_by_item[matches[0].name] = flt(transferred_by_item.get(matches[0].name)) + flt(row.issued_qty)
                received_by_item[matches[0].name] = flt(received_by_item.get(matches[0].name)) + flt(row.received_qty)
            elif row.issued_qty or row.received_qty:
                frappe.log_error(
                    f"Ambiguous legacy Warehouse Transfer reference for {material_request}, item {row.item_code}; "
                    "quantities were not assigned to Material Request rows.",
                    "Ambiguous Material Request Transfer Reference",
                )

        for item in mr.get("items") or []:
            qty = flt(transferred_by_item.get(item.name))
            received_qty = flt(received_by_item.get(item.name))
            values = {"ordered_qty": qty}
            if frappe.get_meta("Material Request Item").has_field("received_qty"):
                values["received_qty"] = received_qty
            frappe.db.set_value("Material Request Item", item.name, values)

        mr.reload()
        mr._update_percent_field(
            {
                "target_dt": "Material Request Item",
                "target_parent_dt": mr.doctype,
                "target_parent_field": "per_ordered",
                "target_ref_field": "stock_qty",
                "target_field": "ordered_qty",
                "name": mr.name,
            },
            update_modified=True,
        )
        mr.reload()
        mr.set_status(update=True)

def on_cancel(doc, method):
    savepoint = "warehouse_transfer_cancel"
    doc.ignore_linked_doctypes = _get_cancel_ignore_linked_doctypes()

    try:
        frappe.db.savepoint(savepoint)
        from qcmc_logic.warehouse_transfer_allocation import cancel_allocations, refresh_allocation_table
        cancel_allocations(doc)
        if doc.get("custom_storage_allocation_enabled"):
            refresh_allocation_table(doc, persist=True)
        _reverse_warehouse_transfer_gl(doc)
        _reverse_warehouse_transfer_stock(doc)
        _set_cancelled_transfer_status(doc)
        update_material_request_progress(doc.name)
        update_pick_list_progress(doc.name)
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        frappe.log_error(
            frappe.get_traceback(),
            f"Warehouse Transfer Cancel Failed: {doc.name}",
        )
        raise


def _get_cancel_ignore_linked_doctypes():
    ignored = ["GL Entry", "Stock Ledger Entry"]
    if frappe.db.exists("DocType", "Serial and Batch Bundle"):
        ignored.append("Serial and Batch Bundle")
    return ignored


def _reverse_warehouse_transfer_gl(doc):
    if frappe.db.exists(
        "GL Entry",
        {
            "voucher_type": "Warehouse Transfer",
            "voucher_no": doc.name,
            "is_cancelled": 0,
        },
    ):
        make_reverse_gl_entries(
            voucher_type="Warehouse Transfer",
            voucher_no=doc.name,
            update_outstanding="No",
        )


def _reverse_warehouse_transfer_stock(doc):
    original_sles = frappe.get_all(
        "Stock Ledger Entry",
        filters={
            "voucher_type": "Warehouse Transfer",
            "voucher_no": doc.name,
            "is_cancelled": 0,
        },
        fields=["name"],
        order_by="posting_date, posting_time, creation, name",
    )
    if not original_sles:
        return

    transfer_rows = _get_transfer_rows_by_name(doc)
    sl_entries = []

    for row in original_sles:
        linked_sle = frappe.get_doc("Stock Ledger Entry", row.get("name"))
        reverse_sle = frappe._dict({
            "item_code": linked_sle.item_code,
            "warehouse": linked_sle.warehouse,
            "posting_date": nowdate(),
            "posting_time": nowtime(),
            "voucher_type": "Warehouse Transfer",
            "voucher_no": doc.name,
            "voucher_detail_no": _get_cancel_voucher_detail_no(linked_sle, transfer_rows),
            "actual_qty": linked_sle.actual_qty,
            "company": linked_sle.company,
            "stock_uom": linked_sle.stock_uom,
            "incoming_rate": linked_sle.incoming_rate,
            "outgoing_rate": linked_sle.get("outgoing_rate"),
            "valuation_rate": linked_sle.valuation_rate,
            "stock_value_difference": linked_sle.stock_value_difference,
            "is_cancelled": 1,
        })

        _copy_optional_sle_fields(linked_sle, reverse_sle)
        sl_entries.append(reverse_sle)

    with _warehouse_transfer_serial_batch_child_doctype():
        make_sl_entries(sl_entries, allow_negative_stock=True)


@contextmanager
def _warehouse_transfer_serial_batch_child_doctype():
    original_child_doctype = SerialBatchBundle.child_doctype

    def child_doctype(self):
        if self.sle.voucher_type == "Warehouse Transfer":
            return "Warehouse Transfer Details"
        return original_child_doctype.fget(self)

    SerialBatchBundle.child_doctype = property(child_doctype)
    try:
        yield
    finally:
        SerialBatchBundle.child_doctype = original_child_doctype


def _get_transfer_rows_by_name(doc):
    return {
        row.name: row for row in (doc.get("transfer_items") or [])
        if row.name
    }


def _get_cancel_voucher_detail_no(sle, transfer_rows):
    if sle.get("voucher_detail_no") in transfer_rows:
        return sle.voucher_detail_no

    qty_field = "issued_qty" if flt(sle.actual_qty) < 0 else "received_qty"
    for row in transfer_rows.values():
        if row.get("item_code") == sle.item_code and flt(row.get(qty_field)) > 0:
            return row.name

    return sle.get("voucher_detail_no")


def _copy_optional_sle_fields(source, target):
    for fieldname in (
        "batch_no",
        "serial_no",
        "serial_and_batch_bundle",
        "project",
        "cost_center",
        "location",
    ):
        if source.meta.has_field(fieldname) and source.get(fieldname):
            target[fieldname] = source.get(fieldname)

    if (
        not _stock_ledger_location_is_storage_location()
        and not target.get("location")
    ):
        target.location = _require_location_for_dimension(
            source.warehouse,
            source.company,
        )


def _set_cancelled_transfer_status(doc):
    if doc.get("transfer_status") != "Cancelled":
        doc.transfer_status = "Cancelled"
        frappe.db.set_value(
            doc.doctype,
            doc.name,
            "transfer_status",
            "Cancelled",
            update_modified=False,
        )


def on_trash(doc, method):
    from qcmc_logic.warehouse_transfer_allocation import delete_draft_allocations
    delete_draft_allocations(doc)
    try:
        # Delete all GL Entries linked to this Warehouse Transfer
        gl_entries = frappe.get_all(
            "GL Entry",
            filters={"voucher_type": "Warehouse Transfer", "voucher_no": doc.name},
            pluck="name"
        )
        for gle in gl_entries:
            linked_doc = frappe.get_doc("GL Entry", gle)
            if linked_doc.docstatus in (0, 2):
                frappe.delete_doc("GL Entry", gle, force=1)
        # Delete all Stock Ledger Entries linked to this Warehouse Transfer
        sle_entries = frappe.get_all(
            "Stock Ledger Entry",
            filters={"voucher_type": "Warehouse Transfer", "voucher_no": doc.name},
            pluck="name"
        )
        for sle in sle_entries:
            linked_sle = frappe.get_doc("Stock Ledger Entry", sle)
            if linked_sle.docstatus in (0, 2):
                frappe.delete_doc("Stock Ledger Entry", sle, force=1)
        update_pick_list_progress(doc.name)
    except Exception as e:
        frappe.log_error(
            f"Failed to delete GL Entries for Warehouse Transfer {doc.name}: {str(e)}",
            "Warehouse Transfer Delete Cascade"
        )
