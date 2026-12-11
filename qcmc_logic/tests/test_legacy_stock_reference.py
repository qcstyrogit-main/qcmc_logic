import unittest
from unittest.mock import patch
from qcmc_logic.integrations import legacy_stock_reference as ref

class TestLegacyStockReference(unittest.TestCase):
    def test_transfer_and_receipt_routes(self):
        for entry in ("Material Transfer for Manufacture", "Material Receipt"):
            self.assertEqual(ref.route(entry, ["FG"]), ("FG",))
            self.assertEqual(ref.route(entry, ["RMFS"]), ("FG", "ROLL"))
            self.assertEqual(ref.route(entry, ["OTHER"]), ("FG", "ROLL"))
            with self.assertRaises(ValueError):
                ref.route(entry, ["FG", "RMFS"])

    def test_manufacture_routes(self):
        self.assertEqual(ref.route("Manufacture", ["FG"]), ("FG",))
        self.assertEqual(ref.route("Manufacture", ["RMFS"]), ("ROLL",))
        for kinds in ([], ["OTHER"], ["FG", "RMFS"]):
            with self.assertRaises(ValueError):
                ref.route("Manufacture", kinds)

    def test_warehouse_classification(self):
        self.assertEqual(ref.classify("Finished Goods", "Warehouse"), "FG")
        self.assertEqual(ref.classify("RMFS", "Warehouse"), "RMFS")
        self.assertEqual(ref.classify(None, "FG - Bacolod"), "FG")
        self.assertEqual(ref.classify(None, "RMFS - J&T"), "RMFS")
        self.assertEqual(ref.classify("Work-In-Process", "WIP - Guyong"), "OTHER")

    def test_query_parameters_and_source(self):
        row = ("26FP001376", "PFTT510", "Item", "AVM2", 40000, "ACTIVE", "2026-12-07")
        with patch.object(ref, "fetch", return_value=[row]) as fetch:
            result = ref.jo_rows("QC", ("FG", "ROLL"), "26FP%")
        self.assertEqual([r["source"] for r in result], ["FG", "ROLL"])
        self.assertEqual(fetch.call_args_list[0].args, ("FG", ("QC", "26FP%")))
        self.assertEqual(fetch.call_args_list[1].args, ("ROLL", ("QC", "26FP%")))

    def test_exact_and_prefix_query_selection(self):
        from qcmc_logic.integrations.legacy_sql_provider import select_query
        for source in ('FG', 'ROLL'):
            self.assertIn('cJONO = ?', select_query(source, ['QC', 'BGX26-802']))
            self.assertIn('cJONO LIKE ?', select_query(source, ['QC', 'BGX26%']))
