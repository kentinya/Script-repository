import unittest
from signal_core import *

class CoreTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_cell('[ON,OFF,,ON]'),(['ON','OFF',None,'ON'],True))
        self.assertEqual(parse_cell('[1,1.5,null]'),([1.,1.5,None],True))
        self.assertEqual(parse_cell('["ON","OFF"]'),(['ON','OFF'],True))
        self.assertEqual(parse_cell(12),([12.],False))
        self.assertEqual(parse_cell('AUTO'),(['AUTO'],False))
    def test_time_anchor(self):
        t=to_ns('2026-12-01 10:00:00')
        for anchor, first in [(0,0),(1,-9),(2,-10)]:
            sig=expand_signal('test',[t],['[0,1,2,3,4,5,6,7,8,9]'],anchor)
            self.assertEqual(sig.t[0],t+first*NS)
            self.assertEqual(sig.t[-1],t+(first+9)*NS)
            self.assertEqual(sig.delta(sig.t[0],sig.t[-1]),'9')
    def test_user_timestamp(self):
        t=to_ns('2026-08-04 18:51:30')
        sig=expand_signal('state',[t],['[ON,ON,ON,ON,ON,OFF,OFF,OFF,OFF,OFF]'])
        self.assertEqual(fmt_time(sig.t[0]),'2026-08-04 18:51:30')
        self.assertEqual(fmt_time(sig.t[-1]),'2026-08-04 18:51:39')
        self.assertEqual(sig.value_at(t+5*NS),'OFF')
        self.assertEqual(sig.delta(t,t+5*NS),'ON → OFF')
    def test_scalar_gap(self):
        t=to_ns('2026-12-01 10:00:00')
        sig=expand_signal('scalar',[t,t+10*NS],[5,6],1,False)
        self.assertEqual(list(sig.t),[t,t+10*NS])
        self.assertIsNone(sig.value_at(t+NS))
        self.assertEqual(len(expand_signal('hold',[t],[5],1,True).t),10)
        gap=expand_signal('gap',[t,t+20*NS],['[1,2]','[3,4]'])
        self.assertTrue(np.isnan(plot_arrays(gap,t)[0]).any())
    def test_categories_duplicates(self):
        t=to_ns('2026-12-01 10:00:00')
        sig=expand_signal('state',[t,t],['[ON,OFF]','[OFF,ON]'])
        self.assertEqual(sig.duplicates,2)
        self.assertEqual(sig.delta(t,t+NS),'OFF → ON')
        self.assertEqual(sig.delta(t,t+2*NS),'—')
    def test_demo(self):
        df, cols, signals=identify_columns(pd.read_excel('demo.xlsx',dtype=object,keep_default_na=False))
        self.assertEqual(len(df),12); self.assertEqual(len(signals),6)
        rows=df[df[cols['vin']]=='DEMO-VIN-00000001']; t=[to_ns(x) for x in rows[cols['collect']]]
        sig=expand_signal('鼓风机PWM',t,rows['鼓风机PWM']); self.assertEqual(len(sig.t),60)
        self.assertEqual(sig.value_at(t[0]+5*NS),35)

if __name__=='__main__': unittest.main()
