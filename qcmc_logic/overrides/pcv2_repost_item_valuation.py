"""Check queued/legacy native replay before its first ledger mutation."""
from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import RepostItemValuation
from qcmc_logic.physical_count_repost_guard_v2 import guard_repost

class PCV2RepostItemValuation(RepostItemValuation):
    def set_status(self,status=None,write=True):
        if write and status=="In Progress":
            try:guard_repost(self)
            except Exception:
                self.flags.pcv2_repost_blocked=True
                raise
        return super().set_status(status=status,write=write)

    def deduplicate_similar_repost(self):
        # A blocked replay must never skip later legitimate queued work.
        if self.flags.pcv2_repost_blocked:return
        return super().deduplicate_similar_repost()
