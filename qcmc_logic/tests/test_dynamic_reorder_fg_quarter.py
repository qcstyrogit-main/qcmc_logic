import unittest
from datetime import date, datetime, time
from decimal import Decimal
from qcmc_logic.dynamic_reorder_fg_quarter import previous_quarter, latest_slot, next_slot, ZONE
from qcmc_logic.dynamic_reorder_calculation import demand_period, calculate
from qcmc_logic.dynamic_reorder_demand import aggregate_movements

class TestQuarter(unittest.TestCase):
    def test_boundaries(self):
        for year,month,first,last in [(2027,1,date(2026,10,1),date(2026,12,31)),
                (2027,4,date(2027,1,1),date(2027,3,31)),
                (2027,7,date(2027,4,1),date(2027,6,30)),
                (2027,10,date(2027,7,1),date(2027,9,30)),
                (2028,4,date(2028,1,1),date(2028,3,31))]:
            d=date(year,month,7)
            self.assertEqual(previous_quarter(d),(first,last))
            periods=demand_period(d,"Previous Quarter",12,90)
            self.assertEqual((periods[0][0],periods[-1][1]),(first,last))
            self.assertEqual(len(periods),3)
    def test_late_manual_period(self):
        self.assertEqual(demand_period(date(2027,6,15),"Previous Quarter")[0][0],date(2027,1,1))
    def test_cutoff(self):
        now=datetime(2027,1,7,1,59,tzinfo=ZONE)
        self.assertEqual(latest_slot(now,time(2)).date(),date(2026,10,7))
        self.assertEqual(next_slot(now,time(2)).date(),date(2027,1,7))
        now=datetime(2027,1,7,2,tzinfo=ZONE)
        self.assertEqual(latest_slot(now,time(2)).date(),date(2027,1,7))
        self.assertEqual(next_slot(now,time(2)).date(),date(2027,4,7))
    def test_existing_formula(self):
        d=date(2027,7,7)
        periods=demand_period(d,"Previous Quarter")
        history={start:Decimal((end-start).days+1)*100 for start,end in periods}
        result=calculate(d,history,lead=7,safety=5,coverage=15,periods=periods)
        self.assertEqual(result["average_daily"],100)
        self.assertEqual(result["average_daily"]*7,700)
        self.assertEqual(result["reorder_level"],1200)
        self.assertEqual(result["reorder_qty"],1500)
    def test_internal_and_duplicate_excluded(self):
        base=dict(item_code="FG",warehouse="MC1",posting_date="2026-10-01",docstatus=1,is_cancelled=0,is_return=0,source="MC1",source_type="Plant WTS Out")
        events=[dict(base,id="out",target="Branch",actual_qty=-100),dict(base,id="out",target="Branch",actual_qty=-100),
            dict(base,id="internal",target="MC2",actual_qty=-50),dict(base,id="cancel",target="Branch",actual_qty=-40,is_cancelled=1)]
        result=aggregate_movements(events,["MC1","MC2"],["Plant WTS Out"])
        self.assertEqual(result[("FG","MC1",date(2026,10,1))]["net"],100)
