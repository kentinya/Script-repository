"""Regression fixtures derived from the photographed generated C fragment.
The original project files were not provided; these are synthetic examples.
"""
import random
import tempfile
import unittest
from pathlib import Path
import engine as E
import smart as S
from call_compare import extract

POWER='Rte_Read_ZCUL_SystemPowerSource_Value'
MODE='Rte_Read_ZCUL_SystemPowerModeValid_Value'
WIPER='Rte_Read_ZCUL_Fwiper_washing_Sts_Value'
PATH=Path('AppSwcTMS.c')
OPT=E.Options(comments=True,smart=True)

def call(name,argument=None,comment=None):
    if argument is None:argument='SIN_VeICCAN_'+name.removeprefix('Rte_Read_').removesuffix('_Value')
    note=f"  /* DataTypeConversion: '<S2>/{comment}'\n   * Inport: '<Root>/{name.removeprefix('Rte_Read_')}'\n   */\n" if comment else ''
    return note+f'  (void){name}\n    (&{argument});\n\n'

def runnable(body):return '#include "AppSwcTMS_MemMap.h"\nvoid AppSwcTMS_Step(void)\n{\n'+body+'}\n'

def photo_fixture():
    a=runnable(call(POWER,comment='Data_Conversion_5989')+call(MODE,comment='Data_Conversion_5583'))
    b=runnable(call(WIPER)+call(POWER,comment='DTC_In_0164')+call(MODE,comment='DTC_In_0163'))
    return a,b

def diff(a,b,opts=OPT):
    return E.compare_documents(E.Document(PATH,E.split_lines(a)),E.Document(PATH,E.split_lines(b)),opts)

class RTERegression(unittest.TestCase):
    def test_photo_power_source(self):
        a,b=photo_fixture();r=diff(a,b).smart
        p=next(c for c in r.call_pairs if c.name==POWER)
        self.assertEqual(p.kind,'equal');self.assertNotEqual(p.left,p.right)
        self.assertEqual(E.split_lines(a)[slice(*p.left)],E.split_lines(b)[slice(*p.right)])
        self.assertEqual(p.left[1]-p.left[0],2);self.assertEqual(p.right[1]-p.right[0],2)
        self.assertEqual([(c.name,c.kind) for c in r.changes],[(WIPER,'insert')])
    def test_moved_not_modified(self):
        a=runnable(call(POWER)+call(MODE)+call(WIPER));b=runnable(call(WIPER)+call(POWER)+call(MODE));r=diff(a,b).smart
        self.assertEqual(r.status,'moved');self.assertEqual([(c.name,c.kind) for c in r.changes],[(WIPER,'move')])
        self.assertTrue(all(c.left and c.right for c in r.call_pairs))
    def test_moved_and_modified(self):
        a=runnable(call(POWER)+call(MODE)+call(WIPER));b=runnable(call(WIPER,'changed')+call(POWER)+call(MODE));r=diff(a,b).smart
        self.assertEqual([(c.name,c.kind) for c in r.changes],[(WIPER,'move_change')])
    def test_power_argument_modified(self):
        a,b=photo_fixture();b=b.replace('&SIN_VeICCAN_ZCUL_SystemPowerSource','&OtherPowerSource');r=diff(a,b).smart
        p=next(c for c in r.call_pairs if c.name==POWER)
        self.assertEqual(p.kind,'change');self.assertTrue(p.merge_safe)
        x,y=p.left;u,v=p.right
        a1,b1=E.split_lines(a),E.split_lines(b)
        result=E.compare_lines(a1[x:y],b1[u:v],OPT,PATH,PATH)
        for h in reversed(result.hunks):b1=E.merged_lines(b1,a1,(u+h.r0,u+h.r1),(x+h.l0,x+h.l1),'\n')
        self.assertEqual(S.source(b1),photo_fixture()[1]);self.assertIn('DTC_In_0164',S.source(b1))
    def test_only_comments(self):
        a=runnable(call(POWER,comment='Data_Conversion_5989'));b=runnable(call(POWER,comment='DTC_In_0164'))
        r=diff(a,b);self.assertFalse(r.hunks);self.assertFalse(r.smart.changes);self.assertEqual(r.smart.call_pairs[0].kind,'equal')
        r=diff(a,b,E.Options(comments=False,smart=True));self.assertTrue(r.hunks);self.assertTrue(r.smart.changes)
    def test_duplicate_callee_distinct_args(self):
        a=runnable(call(POWER,'a')+call(POWER,'b')+call(POWER,'c'));b=runnable(call(POWER,'c')+call(POWER,'a')+call(POWER,'b'))
        r=diff(a,b).smart;self.assertEqual(r.status,'moved');self.assertEqual(len(r.call_pairs),3)
        for c in r.call_pairs:self.assertEqual(E.split_lines(a)[slice(*c.left)],E.split_lines(b)[slice(*c.right)])
    def test_duplicate_callee_ambiguous(self):
        a=runnable(call(POWER,'a')+call(POWER,'b'));b=runnable(call(POWER,'x')+call(POWER,'y'))
        r=diff(a,b).smart;self.assertEqual(len(r.call_pairs),4);self.assertTrue(all(c.kind=='ambiguous' and not c.merge_safe for c in r.call_pairs))
    def test_identical_repeated_call_changed(self):
        a=runnable(call(POWER,'a')+call(POWER,'a'));b=runnable(call(POWER,'a')+call(POWER,'b'))
        r=diff(a,b).smart;self.assertEqual(sum(c.kind=='ambiguous' for c in r.call_pairs),2)
    def test_branch_isolation(self):
        a=runnable('#if USE_A\n'+call(POWER,'a')+'#else\n'+call(POWER,'b')+'#endif\n');b=runnable('#if USE_A\n'+call(POWER,'b')+'#else\n'+call(POWER,'a')+'#endif\n')
        r=diff(a,b).smart;self.assertEqual(len(r.call_pairs),2);self.assertTrue(all(c.kind=='change' for c in r.call_pairs));self.assertEqual(r.status,'modified')
    def test_directive_later_does_not_block_earlier_calls(self):
        a,b=photo_fixture();a=a[:-2]+'#if ENABLED\n  int x = 1;\n#endif\n}\n';b=b[:-2]+'#if ENABLED\n  int x = 1;\n#endif\n}\n'
        self.assertEqual(next(c for c in diff(a,b).smart.call_pairs if c.name==POWER).kind,'equal')
    def test_move_across_assignment(self):
        a=runnable(call(POWER)+'  signal = 1;\n'+call(MODE));b=runnable('  signal = 1;\n'+call(POWER)+call(MODE));r=diff(a,b).smart
        c=next(c for c in r.call_pairs if c.name==POWER);self.assertEqual(c.kind,'move');self.assertFalse(c.merge_safe)
    def test_other_code_kept(self):
        a=runnable(call(POWER)+'  x = 1;\n');b=runnable(call(POWER)+'  x = 2;\n');r=diff(a,b).smart
        self.assertEqual(r.status,'modified');self.assertEqual(r.changes[0].name,'AppSwcTMS_Step');self.assertEqual(r.call_pairs[0].kind,'equal')
    def test_unbraced_and_nested_if_not_flattened(self):
        a=runnable('  if (fault)\n'+call(POWER)+'  if (ok) {\n'+call(MODE)+'  }\n'+call(WIPER));r=diff(a,a).smart
        self.assertEqual([c.name for c in r.call_pairs],[WIPER])
    def test_nested_args(self):
        a=runnable('  (void)Rte_Call_Foo(\n    wrap(x, "// keep ; )"),\n    &v);\n');b=a.replace('&v','&w');r=diff(a,b).smart
        self.assertEqual(len(r.call_pairs),1);self.assertEqual(r.call_pairs[0].kind,'change');self.assertEqual(r.call_pairs[0].left[1]-r.call_pairs[0].left[0],3)
    def test_same_line_calls_not_unsafe(self):
        a=runnable('  first(); second();\n');b=a.replace('second','third');r=diff(a,b).smart
        self.assertFalse(r.call_pairs);self.assertEqual(r.status,'modified')
    def test_directory_classification(self):
        a=runnable(call(POWER)+call(MODE)+call(WIPER));b=runnable(call(WIPER)+call(POWER)+call(MODE))
        with tempfile.TemporaryDirectory() as t:
            x,y=Path(t)/'a.c',Path(t)/'b.c';x.write_text(a);y.write_text(b);self.assertEqual(E.classify_paths(x,y,OPT)[0],'moved')
            y.write_text(b.replace('&SIN_VeICCAN_ZCUL_SystemPowerSource','&Other'));self.assertEqual(E.classify_paths(x,y,OPT)[0],'moved_modified')
    def test_simple_rte_rewrap(self):
        a=runnable(call(POWER));b=runnable(f'  (void){POWER}(&SIN_VeICCAN_ZCUL_SystemPowerSource);\n')
        r=diff(a,b);self.assertEqual(r.smart.call_pairs[0].kind,'equal');self.assertFalse(r.smart.changes);self.assertTrue(r.hunks)
        c=diff(a,b.replace('&SIN_','SIN_')).smart.call_pairs[0];self.assertEqual(c.kind,'change')
    def test_cast_not_ignored(self):
        a=runnable(call(POWER));b=a.replace('  (void)Rte_','  Rte_')
        self.assertEqual(diff(a,b).smart.call_pairs[0].kind,'change')
    def test_random_permutations(self):
        rng=random.Random(8164)
        for _ in range(120):
            names=[f'Rte_Read_Signal_{n}_Value' for n in range(rng.randint(3,28))];right=names[:];rng.shuffle(right);changed=rng.choice(names)
            a=runnable(''.join(call(n,comment='Data_Conversion_'+str(i)) for i,n in enumerate(names)))
            b=runnable(''.join(call(n,'new_value' if n==changed else None,comment='DTC_In_'+str(i)) for i,n in enumerate(right)))
            r=diff(a,b).smart;self.assertEqual(len(r.call_pairs),len(names));self.assertEqual([c.name for c in r.call_pairs if c.kind in ('change','move_change')],[changed])
            self.assertFalse(any(c.kind in ('delete','insert','ambiguous') for c in r.call_pairs))

if __name__=='__main__':unittest.main()
