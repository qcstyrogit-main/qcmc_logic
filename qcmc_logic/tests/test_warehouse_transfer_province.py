from inspect import unwrap
from unittest import TestCase
from unittest.mock import call, patch

import frappe

from qcmc_logic.customs.warehouse_transfer_events import validate_transfer_type_rules
from qcmc_logic.customs import warehouse_transfer_events as wt_events
from qcmc_logic.utils import (
    _get_transfer_type_for_warehouses,
    _is_same_location_provincial_transfer,
    _validate_transfer_picker_context,
    get_target_warehouse_query,
    is_same_location_provincial_transfer,
)


WAREHOUSES = {
    "FG - Laguna - QC": frappe._dict(
        company="QC", warehouse_type="Finished Goods",
        custom_is_province=1, custom_location="Laguna",
    ),
    "FG - Laguna - MC": frappe._dict(
        company="MC", warehouse_type="Finished Goods",
        custom_is_province=1, custom_location="Laguna",
    ),
    "FG - Cebu - MC": frappe._dict(
        company="MC", warehouse_type="Finished Goods",
        custom_is_province=1, custom_location="Cebu",
    ),
}


def warehouse_values(warehouse, fields):
    values = WAREHOUSES[warehouse]
    return frappe._dict({field: values.get(field) for field in fields})


class TestWarehouseTransferProvince(TestCase):
    @patch("qcmc_logic.utils.get_material_request_transfer_items")
    @patch("qcmc_logic.utils._validate_material_request_source_warehouse")
    @patch("qcmc_logic.utils._validate_source_warehouse_transact_access")
    @patch("qcmc_logic.utils._validate_transfer_picker_context")
    @patch("qcmc_logic.utils._get_material_request_warehouses", return_value=("SOURCE", "TARGET"))
    @patch("qcmc_logic.utils.frappe.get_meta")
    @patch("qcmc_logic.utils.frappe.db.get_value")
    def test_multiple_so_linked_mrs_keep_exact_rows_and_only_remaining_stock_qty(
        self, get_value, get_meta, _warehouses, _context, _access, _serve, get_items,
    ):
        from qcmc_logic.utils import get_material_transfer_requests_for_warehouse_transfer

        get_value.return_value = frappe._dict(
            docstatus=1, material_request_type="Material Transfer", company="MC",
        )
        get_meta.return_value.get_field.return_value.precision = 3
        get_items.side_effect = [
            [frappe._dict(name="MRI-A", item_code="ITEM-1", item_name="Item", stock_uom="PCS", stock_qty=600, ordered_qty=0, sales_order="SO-A", sales_order_item="SOI-A")],
            [frappe._dict(name="MRI-B", item_code="ITEM-1", item_name="Item", stock_uom="PCS", stock_qty=400, ordered_qty=100, sales_order="SO-B", sales_order_item="SOI-B")],
        ]

        result = get_material_transfer_requests_for_warehouse_transfer(
            ["MR-A", "MR-B"],
            transfer_type="Intercompany Warehouse Transfer",
            source_warehouse="SOURCE",
            target_warehouse="TARGET",
        )

        self.assertEqual(
            [(row["material_request"], row["material_request_item"], row["issued_qty"]) for row in result["items"]],
            [("MR-A", "MRI-A", 600), ("MR-B", "MRI-B", 300)],
        )
        self.assertEqual(
            [call.args[0] for call in get_items.call_args_list],
            ["MR-A", "MR-B"],
        )

    @patch("qcmc_logic.utils.get_provincial_sales_order_supply_items")
    @patch("qcmc_logic.utils._get_warehouse_values")
    @patch("qcmc_logic.utils._get_warehouse_company", side_effect=["QC", "MC"])
    @patch("qcmc_logic.utils._validate_material_request_source_warehouse")
    @patch("qcmc_logic.utils._validate_source_warehouse_transact_access")
    @patch("qcmc_logic.utils._get_warehouse_is_province", return_value=True)
    @patch("qcmc_logic.utils._get_sales_order_provincial_warehouse", return_value="TARGET")
    @patch("qcmc_logic.utils.frappe.new_doc")
    @patch("qcmc_logic.utils.frappe.get_doc")
    def test_sales_order_supply_quantity_converts_stock_uom_to_transaction_uom(
        self, get_doc, new_doc, _target, _is_province, _source_access,
        _serve, _companies, warehouse_values, eligible_items,
    ):
        from qcmc_logic.utils import make_provincial_material_request_from_sales_order

        class SalesOrder:
            name = "SO-1"
            customer = "CUSTOMER-1"
            company = "MC"
            docstatus = 1
            status = "To Deliver and Bill"
            items = [frappe._dict(
                name="SOI-1", item_code="ITEM-1", item_name="Item",
                qty=10, delivered_qty=0, stock_qty=120, conversion_factor=12,
                uom="BOX", stock_uom="PCS", delivery_date="2026-12-24",
            )]

            def get(self, fieldname, default=None):
                return getattr(self, fieldname, default)

            def check_permission(self, _ptype):
                return None

        class MaterialRequest:
            def __init__(self):
                self.items = []

            def append(self, _fieldname, row):
                self.items.append(frappe._dict(row))

            def insert(self):
                return self

        so = SalesOrder()
        mr = MaterialRequest()
        get_doc.return_value = so
        new_doc.return_value = mr
        warehouse_values.side_effect = [
            frappe._dict(company="QC", warehouse_type="Finished Goods", custom_is_province=0),
            frappe._dict(company="MC", warehouse_type="Finished Goods", custom_is_province=1),
        ]
        eligible_items.return_value = {
            "items": [frappe._dict(sales_order_item="SOI-1", stock_qty=120)]
        }

        result = make_provincial_material_request_from_sales_order(
            "SO-1", "SOURCE", [{"sales_order_item": "SOI-1", "qty": 24}],
        )

        self.assertIs(result, mr)
        self.assertEqual(len(mr.items), 1)
        self.assertEqual(mr.items[0].qty, 2)
        self.assertEqual(mr.items[0].uom, "BOX")
        self.assertEqual(mr.items[0].stock_uom, "PCS")
        self.assertEqual(mr.items[0].conversion_factor, 12)
        self.assertEqual(mr.items[0].sales_order, "SO-1")
        self.assertEqual(mr.items[0].sales_order_item, "SOI-1")

    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.log_error")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.db.set_value")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.get_meta")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.db.sql")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.get_doc")
    def test_progress_keeps_duplicate_item_mr_rows_exact_and_skips_ambiguous_legacy(
        self, get_doc, sql, get_meta, set_value, log_error,
    ):
        class MaterialRequest:
            doctype = "Material Request"
            name = "MR-1"
            items = [
                frappe._dict(name="MRI-A", item_code="ITEM-1"),
                frappe._dict(name="MRI-B", item_code="ITEM-1"),
            ]

            def get(self, fieldname, default=None):
                return getattr(self, fieldname, default)

            def reload(self):
                return None

            def _update_percent_field(self, *_args, **_kwargs):
                return None

            def set_status(self, **_kwargs):
                return None

        mr = MaterialRequest()
        warehouse_transfer = frappe._dict(
            transfer_items=[frappe._dict(material_request="MR-1")],
        )
        get_doc.side_effect = [warehouse_transfer, mr]
        sql.side_effect = [
            [
                frappe._dict(material_request_item="MRI-A", issued_qty=600, received_qty=250),
                frappe._dict(material_request_item="MRI-B", issued_qty=400, received_qty=0),
            ],
            [frappe._dict(item_code="ITEM-1", issued_qty=20, received_qty=20)],
        ]
        get_meta.return_value.has_field.return_value = True

        wt_events.update_material_request_progress("WT-1")

        self.assertEqual(
            set_value.call_args_list,
            [
                call("Material Request Item", "MRI-A", {"ordered_qty": 600, "received_qty": 250}),
                call("Material Request Item", "MRI-B", {"ordered_qty": 400, "received_qty": 0}),
            ],
        )
        log_error.assert_called_once()

    @patch("qcmc_logic.utils._is_same_location_provincial_transfer", return_value=False)
    @patch("qcmc_logic.utils._get_warehouse_is_province", side_effect=[False, True])
    @patch(
        "qcmc_logic.utils._get_warehouse_values",
        side_effect=[
            frappe._dict(company="QC", warehouse_type="Finished Goods"),
            frappe._dict(company="MC", warehouse_type="Finished Goods"),
        ],
    )
    def test_plant_to_provincial_picker_route_does_not_require_shared_location(
        self, _values, _province, same_location,
    ):
        _validate_transfer_picker_context(
            "Intercompany Warehouse Transfer",
            "FG - Sta Clara",
            "FG - Laguna - MC",
        )

        same_location.assert_not_called()

    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.db.sql")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.get_meta")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.get_all")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.db.get_value")
    def test_exact_mr_row_and_current_wt_aggregate_are_validated(
        self, get_value, get_all, get_meta, sql
    ):
        get_value.return_value = frappe._dict(
            parent="MR-1", item_code="ITEM-1", stock_qty=10,
            from_warehouse="SOURCE", warehouse="TARGET",
        )
        get_all.return_value = []
        get_meta.return_value.get_field.return_value.precision = 3
        sql.side_effect = lambda query, *args, **kwargs: [(2,)]
        doc = frappe._dict(
            name="WT-1", source_warehouse="SOURCE", target_warehouse="TARGET",
            transfer_items=[
                frappe._dict(material_request="MR-1", material_request_item="MRI-1", item_code="ITEM-1", issued_qty=3),
                frappe._dict(material_request="MR-1", material_request_item="MRI-1", item_code="ITEM-1", issued_qty=4),
            ],
        )

        wt_events._validate_material_request_quantities(doc)

        total_queries = [call for call in sql.call_args_list if "sum(wtd.issued_qty)" in call.args[0]]
        self.assertEqual(len(total_queries), 1)
        self.assertEqual(total_queries[0].args[1]["item"], "MRI-1")

    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.db.sql")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.get_meta")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.db.get_value")
    def test_over_service_is_rejected(self, get_value, get_meta, sql):
        get_value.return_value = frappe._dict(
            parent="MR-1", item_code="ITEM-1", stock_qty=10,
            from_warehouse="SOURCE", warehouse="TARGET",
        )
        get_meta.return_value.get_field.return_value.precision = 3
        sql.side_effect = lambda query, *args, **kwargs: [(7,)] if "sum(wtd.issued_qty)" in query else [("MR-1",)]
        doc = frappe._dict(
            name="WT-1", source_warehouse="SOURCE", target_warehouse="TARGET",
            transfer_items=[frappe._dict(
                material_request="MR-1", material_request_item="MRI-1",
                item_code="ITEM-1", issued_qty=4,
            )],
        )

        with self.assertRaises(frappe.ValidationError):
            wt_events._validate_material_request_quantities(doc)

    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.get_all")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.db.get_value")
    def test_legacy_item_only_reference_must_be_unambiguous(self, get_value, get_all):
        get_value.side_effect = [None, None]
        get_all.return_value = [
            frappe._dict(name="MRI-1"), frappe._dict(name="MRI-2")
        ]
        doc = frappe._dict(transfer_items=[frappe._dict(
            material_request="MR-1", item_code="ITEM-1", issued_qty=1, idx=1
        )])

        with self.assertRaises(frappe.ValidationError):
            wt_events._validate_material_request_quantities(doc)

    @patch("qcmc_logic.customs.warehouse_transfer_events._validate_material_request_references")
    @patch("qcmc_logic.customs.warehouse_transfer_events.validate_pick_list_references")
    @patch("qcmc_logic.customs.warehouse_transfer_events._validate_source_warehouse_access")
    @patch("qcmc_logic.customs.warehouse_transfer_events._set_company_fields")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.db.get_value")
    @patch("qcmc_logic.customs.warehouse_transfer_events._get_warehouse_is_province", side_effect=[0, 1])
    def test_intercompany_plant_to_province_requires_material_request_link(
        self, _province, get_value, _set_companies, _source_access,
        _pick_lists, _mr_refs,
    ):
        get_value.side_effect = ["Finished Goods", "Finished Goods"]
        doc = frappe._dict(
            transfer_type="Intercompany Warehouse Transfer",
            source_warehouse="FG - Sta Clara", target_warehouse="FG - Laguna - MC",
            source_company="QC", target_company="MC",
            transfer_items=[frappe._dict(material_request="MR-1", issued_qty=600)],
        )

        wt_events.validate_transfer_type_rules(doc)

    @patch("qcmc_logic.utils._get_warehouse_is_province", return_value=1)
    @patch("qcmc_logic.utils._get_customer_company_default_warehouse", return_value=None)
    def test_sales_order_explicit_branch_warehouse_is_used_without_customer_default(
        self, _default, _is_province,
    ):
        from qcmc_logic.utils import _get_sales_order_provincial_warehouse

        so = frappe._dict(
            customer="CUSTOMER-1", company="MC", set_warehouse="FG - Laguna - MC",
            items=[frappe._dict(warehouse="FG - Laguna - MC")],
        )
        self.assertEqual(_get_sales_order_provincial_warehouse(so), "FG - Laguna - MC")

    @patch("qcmc_logic.utils._get_warehouse_values", side_effect=warehouse_values)
    def test_provincial_warehouses_with_same_location_are_allowed(self, _values):
        self.assertTrue(
            _is_same_location_provincial_transfer(
                "FG - Laguna - QC", "FG - Laguna - MC"
            )
        )

    @patch("qcmc_logic.utils._get_warehouse_values", side_effect=warehouse_values)
    def test_public_same_location_helper_import_is_supported(self, _values):
        self.assertTrue(
            is_same_location_provincial_transfer(
                "FG - Laguna - QC", "FG - Laguna - MC"
            )
        )

    @patch("qcmc_logic.utils._get_warehouse_values", side_effect=warehouse_values)
    def test_provincial_warehouses_with_different_locations_are_rejected(self, _values):
        self.assertFalse(
            _is_same_location_provincial_transfer(
                "FG - Laguna - QC", "FG - Cebu - MC"
            )
        )

    @patch("qcmc_logic.utils._get_warehouse_values", side_effect=warehouse_values)
    def test_cross_company_provincial_pair_is_intercompany(self, _values):
        self.assertEqual(
            _get_transfer_type_for_warehouses(
                "FG - Laguna - QC", "FG - Laguna - MC"
            ),
            "Intercompany Warehouse Transfer",
        )

    @patch("qcmc_logic.utils.frappe.db.sql", return_value=[])
    @patch("qcmc_logic.utils._get_warehouse_values", side_effect=warehouse_values)
    def test_target_query_filters_province_by_source_location(self, _values, sql):
        unwrap(get_target_warehouse_query)(
            "Warehouse", "Laguna", "name", 0, 20,
            {
                "source_warehouse": "FG - Laguna - QC",
                "transfer_type": "Intercompany Warehouse Transfer",
            },
        )

        query, values = next(
            call.args for call in sql.call_args_list if "from `tabWarehouse` w" in call.args[0]
        )
        self.assertIn("ifnull(w.custom_is_province, 0) = 1", query)
        self.assertIn("w.custom_location = %(source_location)s", query)
        self.assertEqual(values["source_location"], "Laguna")

    @patch("qcmc_logic.customs.warehouse_transfer_events.validate_pick_list_references")
    @patch("qcmc_logic.customs.warehouse_transfer_events._validate_material_request_references")
    @patch("qcmc_logic.customs.warehouse_transfer_events._validate_source_warehouse_access")
    @patch("qcmc_logic.customs.warehouse_transfer_events._set_company_fields")
    @patch("qcmc_logic.customs.warehouse_transfer_events.frappe.db.get_value")
    @patch(
        "qcmc_logic.customs.warehouse_transfer_events._is_same_location_provincial_transfer",
        return_value=True,
    )
    @patch(
        "qcmc_logic.customs.warehouse_transfer_events._get_warehouse_is_province",
        return_value=1,
    )
    def test_server_validation_accepts_same_location_provincial_transfer(
        self, _province, _same_location, get_value, _set_companies,
        _source_access, _material_requests, _pick_lists,
    ):
        get_value.side_effect = ["Finished Goods", "Finished Goods"]
        doc = frappe._dict(
            transfer_type="Intercompany Warehouse Transfer",
            source_warehouse="FG - Laguna - QC",
            target_warehouse="FG - Laguna - MC",
            source_company="QC",
            target_company="MC",
        )

        validate_transfer_type_rules(doc)
