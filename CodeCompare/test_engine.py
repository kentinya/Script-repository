import sys, tempfile, pathlib, random, time, unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
import engine as c

class Engine(unittest.TestCase):
    def test_roundtrip(self):
        for s in ['', '\n', '\r\n', 'x\n', 'a\r\nb\rc\n', 'a\n\n', 'x']:
            self.assertEqual(''.join(l.body+l.end for l in c.split_lines(s)),s)
    def test_insert(self):
        r=c.compare_lines(c.split_lines('a\nb\nc\n'),c.split_lines('a\nx\nb\nc\n'))
        self.assertEqual([x.kind for x in r.rows],['equal','insert','equal','equal'])
    def test_edit(self):
        r=c.compare_lines(c.split_lines('    int speed = 10;\n'),c.split_lines('    int speed = 20;\n'))
        self.assertEqual(r.rows[0].kind,'change')
    def test_eol(self):
        self.assertFalse(c.compare_lines(c.split_lines('a\r\n'),c.split_lines('a\n')).hunks)
        self.assertTrue(c.compare_lines(c.split_lines('a\n'),c.split_lines('a')).hunks)
        self.assertTrue(c.compare_lines(c.split_lines('a\r\n'),c.split_lines('a\n'),c.Options(eol=False)).hunks)
    def test_random(self):
        rng=random.Random(44)
        for _ in range(1200):
            a=[c.Line(rng.choice(['x','y','foo','foo1','foo2','', '  a']),'\n') for i in range(rng.randrange(45))]
            b=[c.Line(rng.choice(['x','y','foo','foo1','foo2','', '  a']),'\n') for i in range(rng.randrange(45))]
            r=c.compare_lines(a,b)
            self.assertEqual([x.left for x in r.rows if x.left is not None],list(range(len(a))))
            self.assertEqual([x.right for x in r.rows if x.right is not None],list(range(len(b))))
            copy=a
            for h in reversed(r.hunks): copy=c.merged_lines(copy,b,(h.l0,h.l1),(h.r0,h.r1),'\n')
            self.assertEqual(copy,b)
    def test_dirs(self):
        with tempfile.TemporaryDirectory() as t:
            a=pathlib.Path(t)/'a'; b=pathlib.Path(t)/'b'; a.mkdir(); b.mkdir()
            for p in (a,b): (p/'sub').mkdir(); (p/'.git').mkdir(); (p/'.git'/'x').write_bytes(b'ignored'); (p/'same').write_bytes(b'\x00'); (p/'sub'/'x.c').write_bytes(b'abc')
            (b/'sub'/'x.c').write_bytes(b'abd'); (a/'left').write_bytes(b''); (b/'right').write_bytes(b''); (a/'conf').mkdir(); (b/'conf').write_bytes(b''); (a/'symlink').symlink_to(b)
            r={x.rel:x.status for x in c.compare_dirs(a,b,['.git'])}
            self.assertEqual(r,{'conf':'conflict','left':'left','right':'right','same':'same','sub':'same','sub/x.c':'modified','symlink':'skip'})
    def test_save(self):
        with tempfile.TemporaryDirectory() as t:
            p=pathlib.Path(t)/'x'; p.write_bytes(b'\xef\xbb\xbfabc\r\n'); d=c.read_document(p); self.assertEqual(d.bytes(),p.read_bytes()); d.lines=c.split_lines('xyz\r\n'); c.safe_save(d,p,d.original_digest); self.assertEqual(p.read_bytes(),b'\xef\xbb\xbfxyz\r\n');
            with self.assertRaises(ValueError): c.safe_save(d,p,d.original_digest)
    def test_budget(self):
        a=[c.Line('a','\n')]*3000; b=[c.Line('b','\n')]*3000
        r=c.compare_lines(a,b); self.assertTrue(r.approximate); self.assertEqual(len(r.rows),6000)

if __name__=='__main__': unittest.main()
