from unittest import TestCase
import frappe
from qcmc_logic.physical_count_session_v2 import readiness,validate_transition,_manifest,_pending
from uuid import uuid4

class TestPhysicalCountSessionV2(TestCase):
    def test_manual_only_has_no_session_blocker(self):
        self.assertEqual(readiness([]),[])
    def test_open_session_even_zero_pending_blocks(self):
        self.assertEqual(readiness([{"name":"S","session_state":"Open","reported_pending":0}])[0]["code"],"SCANNER_NOT_FINALIZED")
    def test_finalized_zero_pending(self):
        self.assertEqual(readiness([{"name":"S","session_state":"Finalized","reported_pending":0}]),[])
    def test_exception_requires_verified_evidence(self):
        self.assertEqual(readiness([{"name":"S","session_state":"Exception"}])[0]["code"],"EXCEPTION_EVIDENCE_UNVERIFIED")
    def test_pending_validation(self):
        for value in (-1,True,"0",1.5,None):
            with self.assertRaises(ValueError):
                _pending(value)
        self.assertEqual(_pending(0),0)
    def test_manifest_duplicates(self):
        value=str(uuid4())
        self.assertEqual(_manifest([value]),{value})
        with self.assertRaises(ValueError):
            _manifest([value,value])
    def test_direct_close_denied(self):
        with self.assertRaisesRegex(ValueError,"Invalid"):
            validate_transition("Draft","Close Inventory",["Stock User","Stock Manager"],"U",set(),[])
    def test_forward_role_and_pending(self):
        with self.assertRaises(frappe.PermissionError):
            validate_transition("Draft","For Recon",["Stock Manager"],"U",set(),[])
        with self.assertRaisesRegex(ValueError,"incomplete"):
            validate_transition("Draft","For Recon",["Stock User"],"U",set(),[{}])
        validate_transition("Draft","For Recon",["Stock User"],"U",set(),[])
    def test_independent_manager(self):
        for roles,participants in ((["Stock User"],set()),(["Stock Manager"],{"U"})):
            with self.assertRaises(frappe.PermissionError):
                validate_transition("For Recon","Close Inventory",roles,"U",participants,[])
        validate_transition("For Recon","Close Inventory",["Stock Manager"],"U",{"V"},[])
