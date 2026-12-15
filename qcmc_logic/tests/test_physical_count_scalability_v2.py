from unittest import TestCase
from unittest.mock import patch
from qcmc_logic import inventory_balance_v2 as balance
from qcmc_logic import physical_count_full_scope_v2 as full

class TestScalabilityV2(TestCase):
    def test_projection_item_limit_fails_before_read(self):
        with patch.object(balance,"inspect_item") as read:
            with self.assertRaisesRegex(ValueError,"Maximum 250"):
                balance.inspect_items("WH",["I%03d"%i for i in range(251)])
            read.assert_not_called()
    def test_projection_does_not_truncate_or_skip(self):
        with patch.object(balance,"inspect_item",side_effect=lambda item,wh:{"locations":{"L":0},"item":item}) as read:
            codes=["I%03d"%i for i in range(250)]
            result=balance.inspect_items("WH",codes+codes[:1])
            self.assertEqual(list(result),codes)
            self.assertEqual(read.call_count,250)
    def test_location_pair_budget_fails_closed(self):
        with patch.object(balance,"MAX_SCOPE_PAIRS",3),patch.object(balance,"inspect_item",return_value={"locations":{"A":0,"B":0}}):
            with self.assertRaisesRegex(ValueError,"location-pair limit"):
                balance.inspect_items("WH",["I","J"])
    def test_discovery_overflow_no_silent_truncation(self):
        with patch.object(full,"frappe") as fake:
            fake.db.sql.return_value=[("I%03d"%i,) for i in range(251)]
            with self.assertRaisesRegex(ValueError,"250 historical"):
                full.discover("WH")
