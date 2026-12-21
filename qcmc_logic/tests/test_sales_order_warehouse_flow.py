from unittest import TestCase
from unittest.mock import patch

import frappe

from qcmc_logic.utils import get_provincial_sales_order_supply_items


class _SalesOrder:
    doctype = "Sales Order"
    name = "SO-TEST-1"
    customer = "CUSTOMER-1"
    company = "MC"
    docstatus = 1
    status = "To Deliver and Bill"

    def __init__(self, items):
        self.items = items

    def check_permission(self, _ptype):
        return None


class TestSalesOrderWarehouseFlow(TestCase):
    @patch("qcmc_logic.utils.get_user_allowed_warehouses", return_value=["FG - Laguna - MC"])
    @patch("qcmc_logic.utils._get_warehouse_is_province", return_value=True)
    @patch("qcmc_logic.utils._get_sales_order_provincial_warehouse", return_value="FG - Laguna - MC")
    @patch("qcmc_logic.utils.frappe.db.sql", return_value=[(30,)])
    @patch("qcmc_logic.utils.frappe.get_doc")
    def test_supply_selector_uses_outstanding_stock_qty_and_excludes_fully_delivered_items(
        self, get_doc, sql, _branch, _is_province, _allowed,
    ):
        so = _SalesOrder([
            frappe._dict(
                name="SOI-1", item_code="ITEM-1", item_name="Item 1",
                qty=10, delivered_qty=2, stock_qty=120,
                conversion_factor=12, stock_uom="PCS",
            ),
            frappe._dict(
                name="SOI-2", item_code="ITEM-2", item_name="Item 2",
                qty=5, delivered_qty=5, stock_qty=5,
                conversion_factor=1, stock_uom="PCS",
            ),
        ])
        get_doc.return_value = so

        result = get_provincial_sales_order_supply_items(so.name)

        self.assertEqual(result["target_warehouse"], "FG - Laguna - MC")
        self.assertEqual(result["items"], [{
            "sales_order_item": "SOI-1",
            "item_code": "ITEM-1",
            "item_name": "Item 1",
            "uom": "PCS",
            "stock_qty": 66,
            "warehouse": "FG - Laguna - MC",
        }])
        sql.assert_called_once()
        self.assertEqual(sql.call_args.args[1], (so.name, "SOI-1"))

    @patch("qcmc_logic.utils.get_user_allowed_warehouses", return_value=[])
    @patch("qcmc_logic.utils._get_warehouse_is_province", return_value=True)
    @patch("qcmc_logic.utils._get_sales_order_provincial_warehouse", return_value="FG - Laguna - MC")
    @patch("qcmc_logic.utils.frappe.get_doc")
    def test_supply_selector_requires_branch_transaction_warehouse_access(
        self, get_doc, _branch, _is_province, _allowed,
    ):
        so = _SalesOrder([
            frappe._dict(
                name="SOI-1", item_code="ITEM-1", item_name="Item 1",
                qty=1, delivered_qty=0, stock_qty=1,
                conversion_factor=1, stock_uom="PCS",
            ),
        ])
        get_doc.return_value = so

        original_user = frappe.session.user
        frappe.session.user = "branch@example.com"
        try:
            with self.assertRaises(frappe.ValidationError):
                get_provincial_sales_order_supply_items(so.name)
        finally:
            frappe.session.user = original_user
