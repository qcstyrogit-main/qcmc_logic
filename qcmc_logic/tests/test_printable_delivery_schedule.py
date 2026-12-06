from unittest import TestCase
from unittest.mock import Mock, patch
import frappe
from qcmc_logic.api import printable_delivery_schedule as report


class TestPrintableDeliverySchedule(TestCase):
    def test_planning_quantities_not_affected_by_fulfillment(self):
        row = frappe._dict(current_total=100, final_qty=60, logistics_committed_qty=80,
            confirmation_status="Finalized", sales_confirmed_by="sales", logistics_confirmed_by="logistics",
            actual_delivered_qty=20, draft_dn_qty=40)
        self.assertEqual(report.planning_quantities(row), (100, 60, 80))
        row.actual_delivered_qty = 60
        self.assertEqual(report.planning_quantities(row), (100, 60, 80))

    def test_pending_confirmation_is_blank_not_inferred(self):
        row = frappe._dict(current_total=100, final_qty=0, logistics_committed_qty=0,
            confirmation_status="Pending")
        self.assertEqual(report.planning_quantities(row), (100, None, None))

    def test_confirmed_zero_is_not_missing(self):
        row = frappe._dict(current_total=100, final_qty=0, logistics_committed_qty=0,
            confirmation_status="Finalized", sales_confirmed_by="sales", logistics_confirmed_by="logistics")
        self.assertEqual(report.planning_quantities(row), (100, 0, 0))

    def test_multiple_documents_deduplicated_by_schedule(self):
        links = [frappe._dict(schedule="S1", dn="DN1", dr_number="DR1", si="SI1", invoice_number="I1"),
                 frappe._dict(schedule="S1", dn="DN1", dr_number="DR1", si="SI2", invoice_number="I2"),
                 frappe._dict(schedule="S1", dn="DN2", dr_number="DR2", si=None, invoice_number=None),
                 frappe._dict(schedule="S2", dn="DN3", dr_number="DR3", si=None, invoice_number=None)]
        with patch.object(report, "_sql", return_value=links) as sql, patch.object(frappe, "get_doc", return_value=Mock()), patch.object(frappe, "has_permission", return_value=True):
            refs = report._references(["S1", "S2"], "QC")
        self.assertEqual(refs["S1"]["dr_numbers"], {"DR1", "DR2"})
        self.assertEqual(refs["S1"]["si_numbers"], {"I1", "I2"})
        self.assertEqual(refs["S2"]["dr_numbers"], {"DR3"})
        self.assertIn("dn.docstatus IN (0,1)", sql.call_args.args[0])
        self.assertIn("si.docstatus IN (0,1)", sql.call_args.args[0])
        self.assertEqual(sql.call_args.args[1]["company"], "QC")

    def test_references_do_not_disclose_unreadable_documents(self):
        links = [frappe._dict(schedule="S1", dn="DN1", dr_number="DR1", si="SI1", invoice_number="I1")]
        with patch.object(report, "_sql", return_value=links), patch.object(frappe, "get_doc", return_value=Mock()), patch.object(frappe, "has_permission", return_value=False):
            refs = report._references(["S1"], "MC")
        self.assertEqual(refs["S1"]["dr_numbers"], set())
        self.assertEqual(refs["S1"]["si_numbers"], set())
