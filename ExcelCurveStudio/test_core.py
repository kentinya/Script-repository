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

    def test_numeric_axis(self):
        for values in ([32,32,32],[32.01,32.02],[1000000.1,1000000.3],[-30,-20],[-1.2,0.3]):
            limits,ticks,labels=numeric_axis(values)
            self.assertLessEqual(limits[0],min(values)); self.assertGreaterEqual(limits[1],max(values))
            self.assertGreaterEqual(len(ticks),2)
            self.assertEqual(len(set(labels)),len(labels))
            self.assertTrue(all('e' not in x.lower() for x in labels))
            self.assertTrue(all(limits[0]-1e-8<=x<=limits[1]+1e-8 for x in ticks))
        self.assertEqual(numeric_axis([0,1,0])[2],['0','1'])
        self.assertEqual(numeric_axis([1,1])[2],['0','1'])
    def test_progress_and_state_order(self):
        t=to_ns('2026-08-04 18:51:30'); events=[]
        sig=expand_signal('state',[t,t+10*NS],['[ON,OFF]','[OFF,ON]'],progress=lambda done,total:events.append((done,total)))
        self.assertEqual(events[0],(0,2)); self.assertEqual(events[-1],(2,2))
        self.assertEqual(sig.categories,['OFF','ON'])
        self.assertEqual(list(sig.y),[1,0,0,1])

    def test_expanded_seconds_timeline(self):
        t=to_ns('2026-08-04 18:51:30')
        numbers=expand_signal('numeric',[t,t+10*NS],['[1,2,3,4,5,6,7,8,9,10]','[11,12,13,14,15,16,17,18,19,20]'])
        states=expand_signal('state',[t,t+10*NS],['[ON,ON,ON,ON,ON,OFF,OFF,OFF,OFF,OFF]','[OFF,OFF,OFF,OFF,OFF,ON,ON,ON,ON,ON]'])
        timeline=sample_timeline([numbers,states])
        self.assertEqual(len(timeline),20)
        self.assertEqual(list(np.diff(timeline)),[NS]*19)
        self.assertEqual(fmt_time(timeline[19]),'2026-08-04 18:51:49')
        self.assertEqual(numbers.value_at(timeline[5]),6)
        self.assertEqual(states.value_at(timeline[5]),'OFF')
        self.assertEqual(nearest_sample(timeline,t+5*NS+200_000_000),t+5*NS)
        self.assertEqual(list(packet_timeline([numbers,states])),[t,t+10*NS])
        self.assertEqual(time_tick_step(9),2)
        self.assertEqual(time_tick_step(60),10)
    def test_missing_slots_and_gap(self):
        t=to_ns('2026-08-04 18:51:30')
        sig=expand_signal('numeric',[t,t+20*NS],['[1,2,null,4,5,6,7,8,9,10]','[11,12,13,14,15,16,17,18,19,20]'])
        timeline=sample_timeline([sig])
        self.assertEqual(len(timeline),20)
        self.assertEqual(nearest_sample(timeline,t+2*NS),t+2*NS)
        self.assertIsNone(sig.value_at(t+2*NS))
        self.assertNotIn(t+10*NS,timeline)
        short=expand_signal('short',[t],['[1,2]'])
        self.assertEqual(len(sample_timeline([short])),10)
        self.assertEqual(short.odd,1)
        self.assertIsNone(short.value_at(t+9*NS))

    def test_quoted_and_multiline_packets(self):
        for cell in ('"[1,2,3,4,5,6,7,8,9,10]"','［1，2，3，4，5，6，7，8，9，10］'):
            values,arr=parse_cell(cell)
            self.assertTrue(arr); self.assertEqual(values,list(range(1,11)))
        states,arr=parse_cell('[ON,ON,ON,ON,ON,\nOFF,OFF,OFF,OFF,OFF]')
        self.assertTrue(arr); self.assertEqual(states,['ON']*5+['OFF']*5)
        t=to_ns('2026-08-04 18:51:30')
        a=expand_signal('numeric',[t],['"[1,2,3,4,5,6,7,8,9,10]"'])
        b=expand_signal('state',[t],['[ON,ON,ON,ON,ON,\nOFF,OFF,OFF,OFF,OFF]'])
        for i,stamp in enumerate(sample_timeline([a,b])):
            self.assertEqual(sample_row([a,b],int(stamp)),[f'2026-08-04 18:51:{30+i:02d}',str(i+1),'ON' if i<5 else 'OFF'])
            self.assertEqual(a.y[i],i+1)
            self.assertEqual(a.value_at(stamp),a.y[i])
            self.assertEqual(b.categories[int(b.y[i])],b.value_at(stamp))
        self.assertEqual(a.delta(t,t+5*NS),'5')
        self.assertEqual(b.delta(t,t+5*NS),'ON → OFF')
        self.assertEqual(b.categories,['OFF','ON'])

    def test_equal_y_axis_intervals(self):
        for values in ([3,37],[17,89],[32,32,32],[32.01,32.02],[1000000.1,1000000.3],[-30,-20],[-1.2,0.3]):
            limits,ticks,labels=numeric_axis(values)
            self.assertTrue(np.allclose(np.diff(ticks),np.diff(ticks)[0]))
            self.assertEqual(limits,(ticks[0],ticks[-1]))
            self.assertLessEqual(limits[0],min(values)); self.assertGreaterEqual(limits[1],max(values))
        self.assertEqual(numeric_axis([0,1])[0],(-.5,1.5))
        limits,ticks,labels=manual_axis(3,37)
        self.assertEqual(limits,(3,37))
        self.assertTrue(np.allclose(np.diff(ticks),8.5))

    def test_numeric_with_text_never_becomes_category(self):
        t=to_ns('2026-08-04 18:51:30')
        sig=expand_signal('temp',[t],['[10,40,20,INVALID,60,30,50,25,15,0]'])
        self.assertIsNone(sig.categories)
        np.testing.assert_allclose(sig.y,[10,40,20,np.nan,60,30,50,25,15,0],equal_nan=True)
        self.assertEqual(sig.value_at(t+3*NS),'INVALID')
        self.assertEqual(sig.text_count,1)
        self.assertEqual(sig.delta(t,t+2*NS),'10')
        self.assertEqual(sig.delta(t+2*NS,t+3*NS),'20 → INVALID')
        self.assertEqual(sample_row([sig],t+3*NS)[1],'INVALID')
        limits,ticks,labels=numeric_axis(sig.y)
        self.assertTrue(all(b>a for a,b in zip(ticks,ticks[1:])))
        self.assertTrue(all(float(b)>float(a) for a,b in zip(labels,labels[1:])))
        self.assertEqual(atom('１２．５'),12.5)
        self.assertEqual(atom('−3.5'),-3.5)
        self.assertEqual(atom('1,234.5'),1234.5)
    def test_state_only_uses_discrete_axis(self):
        t=to_ns('2026-08-04 18:51:30')
        sig=expand_signal('state',[t],['[ON,OFF,ON,OFF,ON,OFF,ON,OFF,ON,OFF]'])
        self.assertEqual(sig.categories,['OFF','ON'])
        self.assertEqual(sig.y.tolist(),[1,0]*5)

    def test_screenshot_bare_packets(self):
        raw='38.0,39.0,39.0,39.0,39.0,39.0,38.0,39.0,38.0,39.0'
        expected=[38,39,39,39,39,39,38,39,38,39]
        for cell in (raw, '['+raw+']', json.dumps(raw), json.dumps([raw]), '[['+raw+']]', raw.replace(',', '，'), raw.replace(',', ';'), raw.replace(',', '\n'), ','.join(json.dumps(x) for x in raw.split(',')), [raw]):
            self.assertEqual(parse_cell(cell),(expected,True))
        self.assertEqual(parse_cell('1,234.5'),([1234.5],False))
        self.assertEqual(parse_cell('hello, world'),(['hello, world'],False))
        self.assertEqual(parse_cell('38.0,,39.0'),([38,None,39],True))
        states='ON,OFF,ON,OFF,ON,OFF,ON,OFF,ON,OFF'
        self.assertEqual(parse_cell(states),(['ON','OFF']*5,True))
        t=to_ns('2026-08-04 18:51:30')
        sig=expand_signal('bms2ncmatempmin',[t,t+10*NS],[raw,raw],hold=True)
        self.assertIsNone(sig.categories)
        self.assertEqual(len(sig.t),20)
        self.assertEqual(sig.y.tolist(),expected*2)
        self.assertEqual(sig.duplicates,0)
        self.assertEqual(sig.odd,0)
        self.assertEqual(sig.value_at(t+6*NS),38)
        self.assertEqual(sig.delta(t,t+NS),'1')
        self.assertEqual(sample_row([sig],t+NS),['2026-08-04 18:51:31','39'])
        self.assertTrue(all(',' not in x for x in numeric_axis(sig.y)[2]))

if __name__=='__main__': unittest.main()
