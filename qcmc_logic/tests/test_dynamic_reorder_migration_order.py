"""Regression for first production migration with an SRF-aware Workspace JSON."""
import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, patch
import frappe
from qcmc_logic import dynamic_reorder_setup as base
from qcmc_logic import dynamic_reorder_srf_setup as srf

class TestMigrationOrder(unittest.TestCase):
    def test_fresh_srf_metadata_precedes_both_workspace_saves(self):
        # Existing base reorder schema, new SRF DocTypes absent, workspace imported
        # from JSON with both SRF links before after_migrate starts.
        existing = set(base.SCHEMAS)
        events = []
        db = MagicMock()
        db.exists.side_effect = lambda dt, name: name in existing
        def get_doc(dt, name=None):
            doc = MagicMock()
            if isinstance(dt, dict):
                def insert(*args, **kwargs):
                    existing.add(dt["name"])
                    events.append(dt["name"])
                doc.insert.side_effect = insert
            return doc
        def workspace_save():
            self.assertIn(srf.SETTINGS, existing)
            self.assertIn(srf.HISTORY, existing)
            events.append("workspace")
        with ExitStack() as stack:
            stack.enter_context(patch.object(frappe, "db", db))
            stack.enter_context(patch.object(frappe, "get_doc", side_effect=get_doc))
            stack.enter_context(patch.object(frappe, "get_meta", return_value=MagicMock()))
            stack.enter_context(patch.object(frappe, "clear_cache"))
            for target in (
                "qcmc_logic.dynamic_reorder_setup.rename_public_names",
                "qcmc_logic.dynamic_reorder_layout.rename_existing",
                "qcmc_logic.dynamic_reorder_layout.layout",
                "qcmc_logic.dynamic_reorder_v2_setup.install_child",
                "qcmc_logic.dynamic_reorder_v2_setup.install_fields",
                "qcmc_logic.dynamic_reorder_schedule.initialize",
                "qcmc_logic.dynamic_reorder_schedule.backfill_execution_keys",
                "qcmc_logic.dynamic_reorder_setup.configure_reference_titles",
                "qcmc_logic.dynamic_reorder_titles.install_titles",
                "qcmc_logic.dynamic_reorder_setup.install_search_navigation",
                "frappe.custom.doctype.custom_field.custom_field.create_custom_fields",
            ):
                stack.enter_context(patch(target))
            stack.enter_context(patch.object(base, "install_workspace", side_effect=workspace_save))
            stack.enter_context(patch.object(base, "organize_schedule_workspace", side_effect=workspace_save))
            base.install()
            # Subsequent separate after_migrate hook is still safe and idempotent.
            srf.install_metadata()
        self.assertEqual(events, [srf.SETTINGS, srf.HISTORY, "workspace", "workspace"])
        self.assertEqual(db.set_single_value.call_count, 8)
        db.set_single_value.assert_any_call(srf.SETTINGS, "enabled", 0)
        db.set_single_value.assert_any_call(srf.SETTINGS, "finalize_requests", 0)
