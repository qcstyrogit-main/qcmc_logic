from copy import deepcopy
from datetime import date, datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from frappe import PermissionError, ValidationError, _dict
from qcmc_logic.customs import maintenance_job_order as m


FIELDS = [
    ("section", "Select"), ("workflow_state", "Data"), ("work_instruction", "Text"),
    ("breakdown_code", "Link"), ("requested_by", "Data"), ("document_date", "Date"),
    ("failure_date", "Datetime"), ("job_report", "Table"),
    ("completed_by", "Link"), ("completed_on", "Datetime"),
]


class Doc(_dict):
    def get_doc_before_save(self):
        return self.get("old")

    def is_new(self):
        return self.get("old") is None


def document(section, state=None, old=None):
    initial = m.route_for(section)[1]
    doc = Doc(section=section, workflow_state=state or initial, docstatus=0,
              work_instruction="", breakdown_code="B1", requested_by="Operator",
              document_date="2026-12-21", failure_date="2026-12-21 08:00:00",
              job_report=[], completed_by=None, completed_on=None,
              meta=SimpleNamespace(fields=[SimpleNamespace(fieldname=n, fieldtype=t) for n, t in FIELDS]),
              old=old)
    if old:
        for key, value in old.items():
            if key not in {"old", "meta", "workflow_state"}:
                doc[key] = deepcopy(value)
    return doc


def report(**values):
    return _dict(date_started="2026-12-21 08:00:00", date_finished="2026-12-21 09:00:00",
                 attended_by="Maintenance technician", remarks="", **values)


class Controls(TestCase):
    def setUp(self):
        self.patcher = patch.object(m, "frappe")
        self.frappe = self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.frappe.PermissionError = PermissionError
        self.frappe.ValidationError = ValidationError
        self.frappe.throw.side_effect = lambda message, exc: self.fail_with(message, exc)
        self.frappe.session.user = "maintenance@example.com"
        self.frappe.utils.today.return_value = "2026-12-21"
        self.frappe.get_all.return_value = []
        self.frappe.db.get_value.return_value = "Guyong"
        self.clock = patch.object(m, "now_datetime", return_value=datetime(2026, 12, 21, 9))
        self.clock.start()
        self.addCleanup(self.clock.stop)

    @staticmethod
    def fail_with(message, exc):
        raise exc(message)

    def validate_as(self, doc, role):
        self.frappe.get_roles.return_value = [role]
        if role == "Motorpool_PR_QC_lv1" and doc.is_new():
            self.frappe.db.get_value.return_value = {
                "STA CLARA - MOTORPOOL": "Sta. Clara",
            }.get(doc.section, "Guyong")
        m.validate(doc)

    def active(self, section):
        doc = document(section, "Active", document(section, "Submitted"))
        self.validate_as(doc, m.state_roles(section)["Active"])
        return doc

    def test_all_routes_happy_path_and_both_completion_options(self):
        for section, route in m.SECTION_ROUTES.items():
            for terminal in m.TERMINAL_STATES:
                with self.subTest(section=section, terminal=terminal):
                    current = document(section)
                    self.validate_as(current, route[2])
                    if route[1] == "Draft":
                        next_doc = document(section, "Submitted", current)
                        self.validate_as(next_doc, route[3])
                        current = next_doc
                    active = document(section, "Active", current)
                    maintenance = m.state_roles(section)["Active"]
                    self.validate_as(active, maintenance)
                    logged = document(section, "Active", active)
                    logged.job_report.append(report(action_taken="Inspected and repaired"))
                    self.validate_as(logged, maintenance)
                    self.assertEqual(logged.job_report[0].attended_by, "Maintenance technician")
                    completed = document(section, terminal, logged)
                    self.validate_as(completed, maintenance)
                    self.assertEqual(completed.completed_by, "maintenance@example.com")
                    self.assertEqual(completed.completed_on, datetime(2026, 12, 21, 9))

    def test_wrong_roles_at_creation_and_each_transition_for_all_routes(self):
        for section, route in m.SECTION_ROUTES.items():
            with self.subTest(section=section, state="new"):
                with self.assertRaises(PermissionError):
                    self.validate_as(document(section), "System Manager")
            for action, (source, target) in m.ACTIONS.items():
                if source == "Draft" and route[1] != "Draft":
                    continue
                with self.subTest(section=section, action=action):
                    doc = document(section, target, document(section, source))
                    with self.assertRaises(PermissionError):
                        self.validate_as(doc, "Maintenance - OTHER")

    def test_no_skips_reverse_or_section_changes(self):
        for section, route in m.SECTION_ROUTES.items():
            old = document(section)
            doc = document(section, "Completed", old)
            with self.assertRaises(PermissionError):
                self.validate_as(doc, m.state_roles(section)["Completed"])
            if route[1] == "Draft":
                with self.assertRaises(PermissionError):
                    self.validate_as(document(section, "Active", old), m.state_roles(section)["Active"])
            doc = document(section, route[1], old)
            doc.section = next(name for name in m.SECTION_ROUTES if name != section)
            with self.assertRaises(PermissionError):
                self.validate_as(doc, route[2])
        old = document("MC - RM", "Active")
        with self.assertRaises(PermissionError):
            self.validate_as(document("MC - RM", "Submitted", old), "RM - MC")

    def test_rm_and_motorpool_start_submitted_not_draft(self):
        for section, route in m.SECTION_ROUTES.items():
            if route[1] == "Submitted":
                with self.subTest(section=section), self.assertRaises(PermissionError):
                    self.validate_as(document(section, "Draft"), route[2])

    def test_production_submit_requires_foreman_and_activate_requires_maintenance(self):
        section = "GUYONG - PRODUCTION"
        with self.assertRaises(PermissionError):
            self.validate_as(document(section, "Submitted", document(section)), "Production - SMB")
        with self.assertRaises(PermissionError):
            self.validate_as(document(section, "Active", document(section, "Submitted")), "Production Foreman - SMB")

    def test_activity_only_while_active_and_matching_location(self):
        for section in m.SECTION_ROUTES:
            for state in (m.route_for(section)[1], "Submitted"):
                doc = document(section, state, document(section, state))
                doc.job_report = [report(action_taken="Repair")]
                with self.subTest(section=section, state=state), self.assertRaises(PermissionError):
                    self.validate_as(doc, m.state_roles(section)[state])
            active = self.active(section)
            doc = document(section, "Active", active)
            doc.job_report = [report(action_taken="Repair")]
            with self.assertRaises(PermissionError):
                self.validate_as(doc, "Maintenance - OTHER")

    def test_job_report_can_be_completed_and_corrected_while_active(self):
        active = self.active("MC - RM")
        active.job_report = [_dict(date_started="2026-12-21 08:00:00", attended_by="Technician")]
        doc = document("MC - RM", "Active", active)
        doc.job_report[0].date_finished = "2026-12-21 09:00:00"
        doc.job_report[0].action_taken = "Replaced bearing"
        doc.job_report[0].remarks = "Test run passed"
        self.validate_as(doc, "Maintenance - MC")
        completed = document("MC - RM", "Completed", doc)
        self.validate_as(completed, "Maintenance - MC")

    def test_completion_requires_activity_and_terminal_jobs_cannot_change(self):
        for terminal in m.TERMINAL_STATES:
            with self.assertRaises(ValidationError):
                self.validate_as(document("MC - RM", terminal, self.active("MC - RM")), "Maintenance - MC")
            for target in m.STATES:
                with self.subTest(terminal=terminal, target=target), self.assertRaises(PermissionError):
                    self.validate_as(document("MC - RM", target, document("MC - RM", terminal)), "Maintenance - MC")

    def test_serialized_dates_are_not_false_changes_and_legacy_status_is_preserved(self):
        old = self.active("MC - RM")
        old.docstatus = 1
        old.document_date = date(2026, 12, 21)
        old.failure_date = datetime(2026, 12, 21, 8)
        old.creation = datetime(2026, 12, 21, 7)
        doc = document("MC - RM", "Active", old)
        doc.document_date = "2026-12-21"
        doc.failure_date = "2026-12-21 08:00:00"
        doc.creation = "2026-12-21 07:00:00"
        doc.job_report = [report(action_taken="Checked")]
        self.validate_as(doc, "Maintenance - MC")
        self.assertEqual(doc.docstatus, 1)
        doc.requested_by = "Changed"
        with self.assertRaises(PermissionError): self.validate_as(doc, "Maintenance - MC")

    def test_completion_fields_cannot_be_forged(self):
        doc = document("MC - RM")
        doc.completed_by = "forged"
        with self.assertRaises(PermissionError): self.validate_as(doc, "RM - MC")

    def test_section_specific_native_initial_state_exception_is_narrow(self):
        doc = document("MC - MOTORPOOL")
        self.frappe.get_roles.return_value = ["Motorpool_PR_MC_lv1"]
        m.before_validate(doc)
        with patch.object(m.Document, "validate_workflow") as native:
            doc.validate_workflow()
            native.assert_not_called()
            production = document("MC - PRODUCTION")
            m.before_validate(production)
            production.validate_workflow()
            native.assert_called_once_with(production)
        self.frappe.get_roles.return_value = ["Production - MC"]
        with self.assertRaises(PermissionError): doc.validate_workflow()

    def test_workflow_uses_target_roles_and_custom_permissions_match_routes(self):
        wf = MagicMock()
        wf.states = []
        self.frappe.db.exists.return_value = True
        self.frappe.get_doc.return_value = wf
        m._ensure_workflow()
        transitions = [call.args[1] for call in wf.append.call_args_list if call.args[0] == "transitions"]
        self.assertEqual(len(transitions), 30)
        for section, route in m.SECTION_ROUTES.items():
            matches = [row for row in transitions if row["condition"] == "doc.section.strip().upper() == " + repr(section)]
            self.assertEqual(len(matches), 4 if route[1] == "Draft" else 3)
            for row in matches:
                self.assertEqual(row["allowed"], m.state_roles(section)[row["next_state"]])

    def test_transition_audit_runs_for_api_saves_too(self):
        doc = MagicMock()
        doc.get_doc_before_save.return_value = _dict(workflow_state="Submitted")
        doc.workflow_state = "Active"
        m.record_transition(doc)
        doc.add_comment.assert_called_once_with("Workflow", "Submitted → Active")

    def test_cancel_is_blocked(self):
        with self.assertRaises(PermissionError): m.block_cancel(document("MC - RM"))

    def test_direct_child_api_cannot_bypass_parent_activity_rules(self):
        with self.assertRaises(PermissionError):
            m.protect_job_report(_dict(doctype=m.JOB_REPORT_DOCTYPE, parenttype=m.DOCTYPE, action_taken="Forged update"))

    def test_motorpool_qc_location_aliases(self):
        for label, expected in (("Guyong", "GUYONG - MOTORPOOL"), ("SMB", "GUYONG - MOTORPOOL"),
                                ("Sta. Clara", "STA CLARA - MOTORPOOL"), ("STCLA", "STA CLARA - MOTORPOOL")):
            self.frappe.db.get_value.return_value = label
            self.assertEqual(m.motorpool_qc_section(), expected)

    def test_employee_location_is_authoritative_over_user_location(self):
        self.frappe.get_all.return_value = ["Sta. Clara"]
        self.frappe.db.get_value.return_value = "Guyong"
        self.assertEqual(m.motorpool_qc_section(), "STA CLARA - MOTORPOOL")
        self.frappe.db.get_value.assert_not_called()

    def test_missing_ambiguous_and_unsupported_requestor_locations_fail_closed(self):
        for values in ([], ["Guyong", "Sta. Clara"], ["Cebu"]):
            self.frappe.get_all.return_value = values
            self.frappe.db.get_value.return_value = None
            self.assertIsNone(m.motorpool_qc_section(strict=False))
            with self.assertRaises(PermissionError): m.motorpool_qc_section()

    def test_motorpool_client_cannot_override_requestor_location(self):
        self.frappe.get_roles.return_value = ["Motorpool_PR_QC_lv1"]
        self.frappe.db.get_value.return_value = "Guyong"
        with self.assertRaises(PermissionError):
            m.validate(document("STA CLARA - MOTORPOOL"))

    def test_motorpool_api_without_section_uses_requestor_location(self):
        self.frappe.get_roles.return_value = ["Motorpool_PR_QC_lv1"]
        self.frappe.db.get_value.return_value = "Sta. Clara"
        doc = document("GUYONG - MOTORPOOL")
        doc.section = None
        m.before_validate(doc)
        m.validate(doc)
        self.assertEqual(doc.section, "STA CLARA - MOTORPOOL")
        self.assertEqual(doc.workflow_state, "Submitted")

    def test_motorpool_form_config_exposes_only_requestor_site(self):
        self.frappe.has_permission.return_value = True
        self.frappe.get_roles.return_value = ["Motorpool_PR_QC_lv1"]
        self.frappe.db.get_value.return_value = "Sta. Clara"
        config = m.get_form_config()
        self.assertEqual(config["sections"], ["STA CLARA - MOTORPOOL"])
        self.assertFalse(config["motorpool_location_required"])
        self.frappe.db.get_value.return_value = None
        config = m.get_form_config()
        self.assertEqual(config["sections"], [])
        self.assertTrue(config["motorpool_location_required"])

    def test_edsa_motorpool_uses_machine_shop_without_maintenance_edsa_role(self):
        self.frappe.has_permission.return_value = True
        self.frappe.get_roles.return_value = ["Motorpool_PR_QC_lv1"]
        self.frappe.db.get_value.return_value = "EDSA"
        self.assertNotIn("Maintenance - EDSA", m.MAINTENANCE_ROLES.values())
        self.assertNotIn("EDSA - MOTORPOOL", m.SECTION_ROUTES)
        config = m.get_form_config()
        self.assertEqual(config["sections"], [])
        self.assertTrue(config["motorpool_use_machine_shop"])
        self.assertFalse(config["motorpool_location_required"])
        with self.assertRaisesRegex(PermissionError, "Machine Shop Job Request"):
            m.validate(document("GUYONG - MOTORPOOL"))
        for alias in ("EDSA", "QC Edsa", "Motorpool Edsa"):
            self.frappe.db.get_value.return_value = alias
            self.assertIsNone(m.motorpool_qc_section(strict=False))
            with self.assertRaisesRegex(PermissionError, "Edsa - Motorpool"):
                m.motorpool_qc_section()

    def test_job_report_requires_four_completed_fields_before_each_terminal(self):
        active = self.active("MC - RM")
        for terminal in m.TERMINAL_STATES:
            for field in ("date_started", "date_finished", "attended_by", "action_taken"):
                doc = document("MC - RM", terminal, active)
                doc.job_report = [report(action_taken="Inspection")]
                doc.job_report[0][field] = "   " if field in ("attended_by", "action_taken") else None
                with self.subTest(terminal=terminal, field=field), self.assertRaises(ValidationError):
                    self.validate_as(doc, "Maintenance - MC")

    def test_job_report_rejects_reversed_dates_and_allows_same_time(self):
        active = self.active("MC - RM")
        doc = document("MC - RM", "Active", active)
        doc.job_report = [report(action_taken="Inspection")]
        doc.job_report[0].date_finished = "2026-12-21 07:00:00"
        with self.assertRaisesRegex(ValidationError, "cannot be before"):
            self.validate_as(doc, "Maintenance - MC")
        doc.job_report[0].date_finished = doc.job_report[0].date_started
        self.validate_as(doc, "Maintenance - MC")

    def test_shared_asset_repair_child_writes_are_not_blocked(self):
        m.protect_job_report(_dict(parenttype="Asset Repair", action_taken="Existing use"))
        self.frappe.db.get_value.return_value = m.DOCTYPE
        with self.assertRaises(PermissionError):
            m.protect_job_report(_dict(name="existing-report", parenttype="Asset Repair"))

    def test_item_inventory_classification_is_not_checked_on_save(self):
        doc = document("MC - PRODUCTION")
        doc.item = "EXISTING-ITEM"
        self.validate_as(doc, "Production - MC")
        self.frappe.db.get_value.assert_not_called()
