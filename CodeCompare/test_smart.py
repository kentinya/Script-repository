import random
import tempfile
import unittest
from pathlib import Path
import engine as E
import smart as S

OPT=E.Options(comments=True,smart=True)

def doc(text,name='unit.c'):
    return E.Document(Path(name),E.split_lines(text))

def diff(a,b,name='unit.c',opts=OPT):
    return E.compare_documents(doc(a,name),doc(b,name),opts)

ONE='int one(void) {\n    return 1;\n}\n'
TWO='int two(void) {\n    return 2;\n}\n'
THREE='int three(void) {\n    return 3;\n}\n'

class SmartTests(unittest.TestCase):
    def test_move_only(self):
        r=diff(ONE+'\n'+TWO,TWO+'\n'+ONE)
        self.assertTrue(r.hunks);self.assertEqual(r.smart.status,'moved');self.assertEqual(r.smart.moved,1);self.assertEqual(r.smart.changed,0)
        c=r.smart.changes[0];self.assertNotEqual(c.left,c.right)
    def test_move_and_change(self):
        for name,value in [('one',1),('two',2)]:
            r=diff(ONE+'\n'+TWO,(TWO+'\n'+ONE).replace(f'return {value};',f'return {value+10};'))
            self.assertEqual([(c.name,c.kind) for c in r.smart.changes],[(name,'move_change')]);self.assertEqual(r.smart.status,'modified')
    def test_shift_is_not_move(self):
        r=diff(ONE+'\n'+TWO,THREE+'\n'+ONE+'\n'+TWO)
        self.assertEqual([(c.name,c.kind) for c in r.smart.changes],[('three','insert')])
    def test_change_in_place(self):
        r=diff(ONE+'\n'+TWO,ONE.replace('return 1','return 10')+'\n'+TWO)
        self.assertEqual([(c.name,c.kind) for c in r.smart.changes],[('one','change')])
    def test_residual(self):
        r=diff('#define RATE 10\n'+ONE+'\n'+TWO,'#define RATE 20\n'+TWO+'\n'+ONE)
        self.assertEqual(r.smart.status,'modified');self.assertTrue(any(c.kind=='other' for c in r.smart.changes));self.assertEqual(r.smart.moved,1)
    def test_function_removal(self):
        r=diff(ONE+'\n'+TWO,TWO)
        self.assertEqual([(c.name,c.kind) for c in r.smart.changes],[('one','delete')])
    def test_python(self):
        a='@staticmethod\ndef one():\n    return 1\n\ndef two():\n    return 2\n';b='def two():\n    return 2\n\n@staticmethod\ndef one():\n    return 3\n';r=diff(a,b,'test.py')
        self.assertEqual([(c.name,c.kind) for c in r.smart.changes],[('one','move_change')])
    def test_generic_exact_block(self):
        a='unique section one\nfirst value\nunique section two\nsecond value\n';b='unique section two\nsecond value\nunique section one\nfirst value\n';r=diff(a,b,'test.txt')
        self.assertEqual(r.smart.status,'moved');self.assertEqual(r.smart.moved,1)
    def test_generic_residual(self):
        a='unique block A\nfirst value 123\nunique block B\nsecond value 456\nunchanged ending\n';b='unique block B\nsecond value 456\nunique block A\nfirst value 123\nchanged ending\n';r=diff(a,b,'test.txt')
        self.assertEqual(r.smart.status,'modified');self.assertTrue(any(c.kind=='other' for c in r.smart.changes))
    def test_c_comments(self):
        a='int x=1; // old\n/* old\n text */\nchar *s="// keep";\n';b='// heading\nint x=1; /* new */\nchar *s="// keep";\n';r=diff(a,b)
        self.assertFalse(r.hunks);self.assertTrue(any(x.kind=='ignored' for x in r.rows));self.assertTrue(diff(a,b,opts=E.Options()).hunks)
        self.assertEqual([x.left for x in r.rows if x.left is not None],list(range(len(E.split_lines(a)))))
        self.assertEqual([x.right for x in r.rows if x.right is not None],list(range(len(E.split_lines(b)))))
    def test_comment_inline(self):
        self.assertFalse(diff('int x=a/* old */+b;\n','int x=a+b;\n').hunks)
        self.assertFalse(diff('int x=a /* old */ +b;\n','int x=a +b;\n').hunks)
        self.assertFalse(diff('int/**/x;\n','int x;\n').hunks)
    def test_token_fusion_not_ignored(self):
        self.assertTrue(diff('int x=a+/* c */+b;\n','int x=a++b;\n').hunks)
        self.assertTrue(diff('int/**/x;\n','intx;\n').hunks)
        self.assertTrue(diff('#define F/**/(x)\n','#define F(x)\n').hunks)
        self.assertTrue(diff('double n=1e/**/+2;\n','double n=1e+2;\n').hunks)
    def test_c_strings(self):
        self.assertTrue(diff('char *s="// x";\n','char *s="// y";\n').hunks)
        self.assertTrue(diff('char *s="/* x */";\n','char *s="/* y */";\n').hunks)
        self.assertTrue(diff('auto x=R"tag(//x\n/*y*/)tag";\n','auto x=R"tag(//z\n/*y*/)tag";\n','x.cpp').hunks)
        self.assertFalse(diff('auto x=R"tag(//x\n/*y*/)tag"; // a\n','auto x=R"tag(//x\n/*y*/)tag"; // b\n','x.cpp').hunks)
    def test_conditional_directive(self):
        self.assertTrue(diff('#if 0\nint x=1;\n#endif\n','#if 0\nint x=2;\n#endif\n').hunks)
    def test_python_comments(self):
        self.assertFalse(diff('x = 1 # old\n# test\nprint("# keep")\n','x = 1 # new\nprint("# keep")\n','x.py').hunks)
        self.assertTrue(diff('def f():\n    """old"""\n    pass\n','def f():\n    """new"""\n    pass\n','x.py').hunks)
        self.assertTrue(diff('x=1 # type: int\n','x=1 # type: str\n','x.py').hunks)
        self.assertTrue(diff('if True:\n    x=1 # a\n','if True:\n  x=1 # b\n','x.py').hunks)
    def test_matlab_comments(self):
        self.assertFalse(diff('a = 1; % x\n%{\nfoo\n%}\nb = 2;\n','a = 1; % y\nb = 2;\n','x.m').hunks)
        self.assertTrue(diff("s = 'hello%old';\n","s = 'hello%new';\n",'x.m').hunks)
    def test_xml_comments(self):
        self.assertFalse(diff('<a>\n<!-- old -->\n<x>1</x>\n</a>\n','<a>\n<x>1</x>\n</a>\n','x.arxml').hunks)
        self.assertTrue(diff('<a><![CDATA[<!-- old -->]]></a>\n','<a><![CDATA[<!-- new -->]]></a>\n','x.xml').hunks)
    def test_unsupported_ignoring_comments(self):
        self.assertTrue(diff('a // x\n','a // y\n','file.txt').hunks)
    def test_whitespace_independent(self):
        self.assertTrue(diff('int x=1;  \n','int x=1;\n').hunks)
    def test_folder_classification(self):
        with tempfile.TemporaryDirectory() as t:
            a,b=Path(t)/'a',Path(t)/'b';a.mkdir();b.mkdir()
            for name,x,y in [('move.c',ONE+'\n'+TWO,TWO+'\n'+ONE),('both.c',ONE+'\n'+TWO,TWO+'\n'+ONE.replace('return 1','return 10')),('comment.c','// a\nint x;\n','// b\nint x;\n')]:
                (a/name).write_text(x);(b/name).write_text(y)
            (a/'binary').write_bytes(b'\x00\x01');(b/'binary').write_bytes(b'\x00\x02')
            rows=E.compare_dirs(a,b,opts=OPT)
            self.assertEqual({r.rel:r.status for r in rows},{'move.c':'moved','both.c':'moved_modified','comment.c':'ignored','binary':'modified'})
    def test_content_merge_keeps_order(self):
        a=doc(ONE+'\n'+TWO);b=doc(TWO+'\n'+ONE.replace('return 1','return 10'))
        result=E.compare_documents(a,b,OPT);c=result.smart.changes[0];x,y=c.left;u,v=c.right
        inner=E.compare_lines(a.lines[x:y],b.lines[u:v],OPT,a.path,b.path);out=b.lines
        for h in reversed(inner.hunks):out=E.merged_lines(out,a.lines,(u+h.r0,u+h.r1),(x+h.l0,x+h.l1),'\n')
        self.assertEqual(out,E.split_lines(TWO+'\n'+ONE));self.assertEqual(E.compare_documents(a,E.Document(b.path,out),OPT).smart.status,'moved')
    def test_random_comment_mapping(self):
        rng=random.Random(921)
        for _ in range(500):
            n=rng.randrange(1,35);base=[f'int var{i} = {rng.randrange(100)};' for i in range(n)]
            def version():
                lines=[]
                for i,x in enumerate(base):
                    if rng.random()<.35:lines.extend(['/* generated','comment */'])
                    lines.append(x+(' // comment '+str(rng.randrange(100)) if rng.random()<.7 else ''))
                return '\n'.join(lines)+'\n'
            x,y=version(),version();r=diff(x,y)
            self.assertFalse(r.hunks);self.assertEqual([v.left for v in r.rows if v.left is not None],list(range(len(E.split_lines(x)))));self.assertEqual([v.right for v in r.rows if v.right is not None],list(range(len(E.split_lines(y)))))

if __name__=='__main__':unittest.main()
