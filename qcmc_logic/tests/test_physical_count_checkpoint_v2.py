from unittest import TestCase
from qcmc_logic.physical_count_checkpoint_v2 import replay,_hash

class TestCheckpointV2(TestCase):
    def setUp(self):
        self.before={"version":1,"item":"I","warehouse":"WH","ledger":"l","counts":"c",
            "allocations":"a","outbound":"o","transfers":{"old":"digest"}}
        self.row={"name":"new","docstatus":1,"source_location":"A","target_location":"B",
            "quantity":5,"uom":"PCS","transferred_at":"2026-12-01 10:00:01","creation":"2026-12-01 10:00:01"}
        self.locations={"A":40,"B":60}
        self.cutoff="2026-12-01 10:00:00"

    def current(self,row=None):
        row=row or self.row
        return {**self.before,"transfers":{**self.before["transfers"],row["name"]:_hash(row)},
            "transfer_rows":[row]}

    def test_replay_conserves_warehouse(self):
        result=replay(self.before,self.current(),self.locations,self.cutoff,"PCS")
        self.assertEqual(result["locations"],{"A":35,"B":65})
        self.assertFalse(result["posting_authorized"])

    def test_changed_other_evidence_fails_closed(self):
        for field in ("ledger","counts","allocations","outbound"):
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,"Changed"):
                replay(self.before,{**self.current(),field:"changed"},self.locations,self.cutoff,"PCS")

    def test_historical_transfer_cancellation_detected(self):
        current=self.current()
        current["transfers"]["old"]="cancelled"
        with self.assertRaisesRegex(ValueError,"Historical"):
            replay(self.before,current,self.locations,self.cutoff,"PCS")

    def test_new_cancelled_backdated_or_wrong_uom_rejected(self):
        for changes in ({"docstatus":2},{"transferred_at":self.cutoff},{"uom":"BOX"},
                        {"source_location":"B","target_location":"B"},{"quantity":0}):
            with self.subTest(changes=changes),self.assertRaisesRegex(ValueError,"Unsupported"):
                replay(self.before,self.current({**self.row,**changes}),self.locations,self.cutoff,"PCS")

    def test_transfer_cannot_overdraw_checkpoint(self):
        with self.assertRaisesRegex(ValueError,"exceeds"):
            replay(self.before,self.current({**self.row,"quantity":41}),self.locations,self.cutoff,"PCS")

    def test_new_empty_destination_preserved(self):
        result=replay(self.before,self.current({**self.row,"target_location":"C"}),self.locations,self.cutoff,"PCS")
        self.assertEqual(result["locations"],{"A":35,"B":60,"C":5})
