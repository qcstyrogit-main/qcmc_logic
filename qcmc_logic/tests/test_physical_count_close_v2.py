from unittest import TestCase
from unittest.mock import Mock, patch
from qcmc_logic import physical_count_close_v2 as close


def plan(*rows):
    return {"main_items": list(rows)}


def row(item="I", before=100, target=95, rate=10):
    return {"item_code":item,"warehouse":"WH","current_qty":before,
            "target_qty":target,"warehouse_delta":target-before,
            "valuation_rate":rate,"location_quantities":{"A":target}}


class TestPhysicalCountCloseV2(TestCase):
    def test_zero_net_filtered_only_from_native_rows(self):
        p=plan(row(),row("J",100,100))
        self.assertEqual([r["item_code"] for r in close.native_rows(p)],["I"])
        self.assertEqual(len(p["main_items"]),2)

    def test_invalid_warehouse_consolidation(self):
        p=plan(row())
        p["main_items"][0]["location_quantities"]["A"]=94
        with self.assertRaisesRegex(ValueError,"reconcile"):
            close.native_rows(p)

    def test_duplicate_warehouse_rows(self):
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            close.native_rows(plan(row(),row()))

    def test_zero_value_adjustment_rejected(self):
        with self.assertRaisesRegex(ValueError,"valuation"):
            close.native_rows(plan(row(rate=0)))

    def test_noop_still_persists_locations(self):
        db=Mock()
        post, persist, verify, finalize=Mock(),Mock(),Mock(),Mock()
        p=plan(row(target=100))
        with patch.object(close.frappe,"db",db):
            self.assertIsNone(close.execute(p,post,persist,verify,finalize))
        post.assert_not_called()
        persist.assert_called_once_with(p,None)
        verify.assert_called_once_with(p,None)
        finalize.assert_called_once_with(p,None)
        db.commit.assert_not_called()

    def test_failure_rolls_back_every_stage(self):
        for idx in range(4):
            with self.subTest(stage=idx):
                db=Mock()
                callbacks=[Mock(return_value="V"),Mock(),Mock(),Mock()]
                callbacks[idx].side_effect=RuntimeError("failure")
                with patch.object(close.frappe,"db",db),self.assertRaises(RuntimeError):
                    close.execute(plan(row()),*callbacks)
                db.rollback.assert_called_once_with(save_point=db.savepoint.call_args.args[0])
                db.commit.assert_not_called()
                for callback in callbacks[idx+1:]:
                    callback.assert_not_called()

    def test_cancellation_requires_no_dependencies(self):
        close.assert_cancel_safe("2026-12-01",[],[])
        for movements,reservations in ((["SE-1"],[]),([],["RECO-1"])):
            with self.assertRaises(ValueError):
                close.assert_cancel_safe("2026-12-01",movements,reservations)
