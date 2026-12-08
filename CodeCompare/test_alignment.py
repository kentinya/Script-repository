"""Regression tests for same-name function alignment."""
import random
import tempfile
import unittest
from pathlib import Path
import engine as E
import smart as S

OPT=E.Options(comments=True,smart=True)

def diff(a,b,name='test.c'):
    return E.compare_documents(E.Document(Path(name),E.split_lines(a)),E.Document(Path(name),E.split_lines(b)),OPT)

def f(arg,body,name='run'):
    return f'int {name}({arg}) {{\n    {body}\n}}\n'

class AlignmentTests(unittest.TestCase):
    def assert_pairs(self,a,b,name='test.cpp'):
        r=diff(a,b,name).smart
        self.assertIsNotNone(r.pairs)
        la=E.split_lines(a);rb=E.split_lines(b)
        lu={u.start:u for u in S.c_units(la)};ru={u.start:u for u in S.c_units(rb)}
        self.assertEqual(len(set(c.left for c in r.pairs)),len(r.pairs))
        self.assertEqual(len(set(c.right for c in r.pairs)),len(r.pairs))
        for c in r.pairs:
            self.assertEqual(lu[c.left[0]].name,ru[c.right[0]].name)
            self.assertEqual(lu[c.left[0]].guard,ru[c.right[0]].guard)
            self.assertEqual(lu[c.left[0]].signature,ru[c.right[0]].signature)
        return r
    def test_overload_reorder_change(self):
        x=f('int x','return x + 1;');y=f('double x','return int(x) + 2;')
        r=self.assert_pairs(x+y,y+x.replace('x + 1','x + 9'))
        self.assertEqual(r.matched,2)
        self.assertEqual([(c.kind,c.left,c.right) for c in r.pairs],[('move_change',(0,3),(3,6)),('equal',(3,6),(0,3))])
    def test_duplicate_same_signature_exact_content(self):
        x=f('int x','return x + 1;');y=f('int x','return x * 20;')
        r=self.assert_pairs(x+y,y+x)
        self.assertEqual(r.matched,2);self.assertEqual(r.status,'moved')
        self.assertEqual(r.pairs[0].right,(3,6));self.assertEqual(r.pairs[1].right,(0,3))
    def test_duplicate_remaining_unique_signature(self):
        x=f('int x','return x + 1;');y=f('int x','return x * 20;')
        r=self.assert_pairs(x+y,y+x.replace('x + 1','x + 9'))
        self.assertEqual(r.matched,2);self.assertEqual(r.pairs[0].kind,'move_change');self.assertEqual(r.pairs[0].right,(3,6))
    def test_ambiguous_duplicates_never_paired(self):
        a=f('int x','return 10;')+f('int x','return 20;')
        b=f('int x','return 30;')+f('int x','return 40;')
        r=diff(a,b).smart
        self.assertEqual(r.matched,0);self.assertEqual(len(r.changes),4)
        self.assertTrue(all(c.kind=='ambiguous' and (c.left is None or c.right is None) for c in r.changes))
    def test_high_similarity_requires_review(self):
        x=f('int x','read_sensor(x); filter_sensor(x); update_sensor(x); return sensor + 1;')
        y=f('int x','stop_motor(x); reset_motor(x); clear_motor(x); return motor * 20;')
        r=self.assert_pairs(x+y,y.replace('motor * 20','motor * 30')+x.replace('sensor + 1','sensor + 9'))
        self.assertEqual(r.matched,2);self.assertEqual(r.pairs[0].right,(3,6));self.assertTrue(all(not c.merge_safe for c in r.pairs))
    def test_identical_copies_no_false_difference(self):
        x=f('int x','return x;');r=diff(x+x,x+x).smart
        self.assertEqual(r.matched,2);self.assertFalse(r.changes)
    def test_qualified_names(self):
        a=f('int x','return x;','A::run');b=f('int x','return x + 1;','B::run')
        r=self.assert_pairs(a+b,b+a.replace('return x;','return x + 2;'))
        self.assertEqual(r.matched,2);self.assertEqual(r.pairs[0].name,'A::run')
    def test_namespaces_classes_qualifiers(self):
        a='namespace N {\nclass C {\npublic:\nint run(int x) const noexcept {\nreturn x;\n}\nint run(double x) const noexcept {\nreturn int(x);\n}\n};\n}\n'
        b='namespace N {\nclass C {\npublic:\nint run(double x) const noexcept {\nreturn int(x);\n}\nint run(int x) const noexcept {\nreturn x+1;\n}\n};\n}\n'
        r=self.assert_pairs(a,b);self.assertEqual(r.matched,2);self.assertEqual(r.pairs[0].right,(6,9));self.assertEqual(r.pairs[0].kind,'move_change')
    def test_autosar_multiline(self):
        macro='STATIC FUNC(void, RTE_CODE)\nrun(\n    P2VAR(uint8, AUTOMATIC, RTE_APPL_DATA) p\n)\n{\n    *p = 1;\n}\n'
        other='FUNC(void, RTE_CODE) stop(void)\n{\n    stop_motor();\n}\n'
        r=self.assert_pairs(macro+other,other+macro.replace('*p = 1;','*p = 2; // comment'),'test.c');self.assertEqual(r.matched,2);self.assertEqual(r.pairs[0].right,(4,11));self.assertEqual(r.pairs[0].kind,'move_change')
    def test_conditional_same_name(self):
        x=f('void','return 1;');y=f('void','return 2;')
        a='#if MODE == 1\n'+x+'#else\n'+y+'#endif\n'
        b='#if MODE == 1\n'+x.replace('return 1','return 3')+'#else\n'+y+'#endif\n'
        r=self.assert_pairs(a,b,'test.c');self.assertEqual(r.matched,2);self.assertEqual(r.pairs[0].kind,'change');self.assertEqual(r.pairs[1].kind,'equal')
    def test_conditional_swap_not_move_only(self):
        x=f('void','return 1;');y=f('void','return 2;')
        a='#ifdef FEATURE\n'+x+'#else\n'+y+'#endif\n';b='#ifdef FEATURE\n'+y+'#else\n'+x+'#endif\n'
        r=self.assert_pairs(a,b,'test.c');self.assertEqual(r.matched,2);self.assertEqual(r.status,'modified');self.assertTrue(all(c.kind=='change' for c in r.pairs))
    def test_multiline_condition(self):
        x=f('void','return 1;');a='#if FEATURE && \\\n ENABLED\n'+x+'#endif\n';u=S.c_units(E.split_lines(a))
        self.assertEqual(len(u),1);self.assertEqual(u[0].start,2);self.assertIn('ENABLED',u[0].guard[0])
    def test_attribute_and_default_arguments(self):
        a='static int run(int x = 1) __attribute__((unused)) {\n return x;\n}\n'
        u=S.c_units(E.split_lines(a));self.assertEqual(len(u),1);self.assertEqual(u[0].name,'run');self.assertIn('unused',u[0].signature)
    def test_comment_changes_do_not_break_alignment(self):
        x=f('int x','return x;');y=f('double x','return int(x);')
        r=self.assert_pairs(x+y,y+x.replace('return x;','return x; // new comment'))
        self.assertEqual(r.matched,2);self.assertEqual(r.status,'moved')
    def test_random_overload_permutations(self):
        rng=random.Random(323)
        args=['int','double','long','short','float','char','bool','unsigned']
        base=[f(t+' x',f'return {i};') for i,t in enumerate(args)]
        for _ in range(150):
            order=list(range(len(base)));rng.shuffle(order);changed=rng.randrange(len(base))
            b=''.join(base[i].replace(f'return {i};',f'return {i+100};') if i==changed else base[i] for i in order)
            r=self.assert_pairs(''.join(base),b)
            self.assertEqual(r.matched,len(base));self.assertEqual(r.changed,1)
            for i,c in enumerate(r.pairs):self.assertEqual(c.right[0],order.index(i)*3)
    def test_directory_classification(self):
        a=f('int x','return x;');b=f('double x','return int(x);')
        with tempfile.TemporaryDirectory() as t:
            l,r=Path(t)/'a',Path(t)/'b';l.mkdir();r.mkdir()
            (l/'overload.cpp').write_text(a+b);(r/'overload.cpp').write_text(b+a)
            (l/'modified.cpp').write_text(a+b);(r/'modified.cpp').write_text(b+a.replace('return x;','return x+9;'))
            self.assertEqual({x.rel:x.status for x in E.compare_dirs(l,r,opts=OPT)},{'overload.cpp':'moved','modified.cpp':'moved_modified'})
    def test_merge_uses_correct_original_range(self):
        a=f('int x','return x;');b=f('double x','return int(x);')
        left=E.split_lines(a+b);right=E.split_lines(b+a.replace('return x;','return x+9;'))
        report=diff(a+b,b+a.replace('return x;','return x+9;'),'test.cpp').smart
        c=next(x for x in report.changes if x.kind=='move_change')
        self.assertTrue(c.merge_safe)
        l0,l1=c.left;r0,r1=c.right;inner=E.compare_lines(left[l0:l1],right[r0:r1],OPT,'test.cpp','test.cpp')
        for h in reversed(inner.hunks):right=E.merged_lines(right,left,(r0+h.r0,r0+h.r1),(l0+h.l0,l0+h.l1),'\n')
        self.assertEqual(right,E.split_lines(b+a))
    def test_parameter_rename_and_body_change(self):
        a=f('int x','return x;')+f('double y','return int(y);')
        b=f('double sample','reset(); return 23;')+f('int value','update(); return 99;')
        r=diff(a,b,'test.cpp').smart
        self.assertEqual(r.matched,2)
        self.assertEqual([x.right for x in r.pairs],[(3,6),(0,3)])
        self.assertTrue(all('唯一参数类型' in x.detail for x in r.pairs))
    def test_parameter_type_qualifiers(self):
        x='int A::run(int x) const {\n return x;\n}\n';y='int A::run(int x) {\n return x+1;\n}\n'
        r=diff(x+y,y.replace('int x','int value').replace('return x+1','return value+9')+x.replace('int x','int v').replace('return x','return v+2'),'test.cpp').smart
        self.assertEqual(r.matched,2);self.assertEqual([x.right for x in r.pairs],[(3,6),(0,3)])
    def test_python_duplicate_defs(self):
        a='def run(x):\n    return x + 1\n';b='def run(x, y):\n    return x + y\n'
        r=diff(a+b,b+a.replace('x + 1','x + 9'),'test.py').smart
        self.assertEqual(r.matched,2);self.assertEqual(r.pairs[0].right,(2,4));self.assertEqual(r.pairs[0].kind,'move_change')

if __name__=='__main__':unittest.main()
