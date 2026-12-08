#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CodeDiff Studio: standalone comparison engine."""
from __future__ import annotations

import bisect
import collections
import difflib
import fnmatch
import hashlib
import os
import queue
import re
import stat
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 4 * 1024 * 1024
MAX_LINES = 30_000
MATCH_BUDGET = 2_000_000
PAIR_BUDGET = 12_000
DEFAULT_EXCLUDES = '.git; .svn; __pycache__; *.pyc'
STATUS = {'same': '相同', 'modified': '修改', 'left': '仅左侧', 'right': '仅右侧',
          'conflict': '类型冲突', 'error': '读取失败', 'skip': '已跳过', 'folder': '目录差异', 'moved': '位置变化', 'moved_modified':'移+改', 'ignored': '规则忽略'}


@dataclass(frozen=True)
class Options:
    whitespace: bool = False
    case: bool = False
    eol: bool = True
    comments: bool = False
    smart: bool = False


@dataclass(frozen=True)
class Line:
    body: str
    end: str = ''


@dataclass
class Document:
    path: Path | None
    lines: list[Line]
    encoding: str = 'utf-8'
    bom: bytes = b''
    original_digest: str | None = None
    dirty: bool = False
    exists: bool = True

    @property
    def eol(self):
        c = collections.Counter(line.end for line in self.lines if line.end)
        return c.most_common(1)[0][0] if c else '\n'

    def bytes(self):
        return self.bom + ''.join(x.body + x.end for x in self.lines).encode(self.encoding)


def split_lines(text):
    parts = re.split(r'(\r\n|\n|\r)', text)
    lines = [Line(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]
    if parts[-1]:
        lines.append(Line(parts[-1]))
    return lines


def digest(data):
    return hashlib.sha256(data).hexdigest()


def digest_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(256*1024),b''): h.update(chunk)
    return h.hexdigest()


def decode_text(data):
    for bom, enc in [(b'\xff\xfe\x00\x00', 'utf-32-le'), (b'\x00\x00\xfe\xff', 'utf-32-be'),
                     (b'\xef\xbb\xbf', 'utf-8'), (b'\xff\xfe', 'utf-16-le'), (b'\xfe\xff', 'utf-16-be')]:
        if data.startswith(bom):
            return data[len(bom):].decode(enc), enc, bom
    if b'\x00' in data:
        raise ValueError('疑似二进制文件（含 NUL），不进行文本比较')
    for enc in ('utf-8', 'gb18030'):
        try:
            text = data.decode(enc)
        except UnicodeError:
            continue
        bad = sum(ord(c) < 32 and c not in '\t\r\n\f' for c in text)
        if bad > max(1, len(text) * .01):
            raise ValueError('疑似二进制文件（含控制字符）')
        return text, enc, b''
    raise ValueError('无法识别编码（支持 UTF-8、带 BOM 的 UTF-16/32、GB18030）')


def read_document(path):
    if path is None:
        return Document(None, [], exists=False)
    path = Path(path)
    if not path.exists():
        return Document(path, [], exists=False)
    if path.is_symlink() or not path.is_file():
        raise ValueError('不支持符号链接或非普通文件')
    with path.open('rb') as f:
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f'文件大于 {MAX_BYTES // 1024 // 1024} MiB，保留目录比较结果，不打开文本')
    text, enc, bom = decode_text(data)
    lines = split_lines(text)
    if len(lines) > MAX_LINES:
        raise ValueError(f'文件超过 {MAX_LINES:,} 行，保留目录比较结果，不打开文本')
    return Document(path, lines, enc, bom, digest(data))


def key(line, opts):
    s = line.body
    if opts.whitespace:
        s = re.sub(r'\s+', '', s)
    if opts.case:
        s = s.casefold()
    return s, bool(line.end) if opts.eol else line.end


def anchors(a, b, i, j, u, v):
    ca = collections.Counter(a[i:u]); cb = collections.Counter(b[j:v])
    pos = {b[k]: k for k in range(j, v) if cb[b[k]] == 1}
    candidates = [(k, pos[a[k]]) for k in range(i, u) if ca[a[k]] == 1 and a[k] in pos]
    tails, ids, prev = [], [], []
    for k, (_, y) in enumerate(candidates):
        p = bisect.bisect_left(tails, y)
        prev.append(ids[p-1] if p else -1)
        if p == len(tails):
            tails.append(y); ids.append(k)
        else:
            tails[p] = y; ids[p] = k
    result = []
    k = ids[-1] if ids else -1
    while k >= 0:
        result.append(candidates[k]); k = prev[k]
    return result[::-1]


def matching_pairs(a, b):
    out = []
    approximate = False
    budget = MATCH_BUDGET
    # Iterative Patience-style unique anchors; bounded fallback for repeated lines.
    tasks = [('range', 0, 0, len(a), len(b), 0)]
    while tasks:
        typ, i, j, u, v, depth = tasks.pop()
        if typ == 'equal':
            out.extend((x, j + x - i) for x in range(i, u))
            continue
        while i < u and j < v and a[i] == b[j]:
            out.append((i, j)); i += 1; j += 1
        uu, vv = u, v
        while i < u and j < v and a[u-1] == b[v-1]:
            u -= 1; v -= 1
        if u < uu:
            tasks.append(('equal', u, v, uu, vv, 0))
        if i >= u or j >= v:
            continue
        pairs = anchors(a, b, i, j, u, v) if depth < 32 else []
        if pairs:
            subtasks = []
            for x, y in pairs:
                subtasks.append(('range', i, j, x, y, depth+1))
                subtasks.append(('equal', x, y, x+1, y+1, 0))
                i, j = x+1, y+1
            subtasks.append(('range', i, j, u, v, depth+1))
            tasks.extend(reversed(subtasks))
        elif (u-i)*(v-j) <= budget:
            budget -= (u-i)*(v-j)
            matcher = difflib.SequenceMatcher(None, a[i:u], b[j:v], autojunk=False)
            for x, y, n in matcher.get_matching_blocks():
                out.extend((i+x+k, j+y+k) for k in range(n))
        else:
            approximate = True
            # No quadratic work on huge repetitive gaps; preserve every line.
    return out, approximate


def grams(s):
    s = s.strip()[:500]
    if len(s) < 2:
        return collections.Counter([s])
    return collections.Counter(s[i:i+2] for i in range(len(s)-1))


def similarity(a, b):
    return 2 * sum(min(v, b.get(k, 0)) for k, v in a.items()) / (sum(a.values()) + sum(b.values()))


@dataclass(frozen=True)
class Row:
    left: int | None
    right: int | None
    kind: str


@dataclass(frozen=True)
class Hunk:
    start: int
    end: int
    l0: int
    l1: int
    r0: int
    r1: int


@dataclass
class DiffResult:
    rows: list[Row]
    hunks: list[Hunk]
    approximate: bool
    smart: object = None


def align_gap(a, b, i, j, u, v, pair_budget):
    m, n = u-i, v-j
    if not m or not n or m*n > pair_budget:
        return [Row(x, None, 'delete') for x in range(i, u)] + [Row(None, y, 'insert') for y in range(j, v)], bool(m and n and m*n > pair_budget)
    x = [grams(k[0]) for k in a[i:u]]; y = [grams(k[0]) for k in b[j:v]]
    d = [[0.] * (n+1) for _ in range(m+1)]
    op = [bytearray(n) for _ in range(m)]
    for p in range(m-1, -1, -1):
        for q in range(n-1, -1, -1):
            s = similarity(x[p], y[q]); match = s + d[p+1][q+1] if s >= .52 else -1
            down, right = d[p+1][q], d[p][q+1]
            if match >= max(down, right):
                d[p][q], op[p][q] = match, 3
            elif down >= right:
                d[p][q], op[p][q] = down, 1
            else:
                d[p][q], op[p][q] = right, 2
    rows = []; p = q = 0
    while p < m or q < n:
        o = op[p][q] if p < m and q < n else 1 if p < m else 2
        if o == 3:
            rows.append(Row(i+p, j+q, 'change')); p += 1; q += 1
        elif o == 1:
            rows.append(Row(i+p, None, 'delete')); p += 1
        else:
            rows.append(Row(None, j+q, 'insert')); q += 1
    return rows, False


def _compare_core(left, right, opts=Options()):
    a = [key(x, opts) for x in left]; b = [key(x, opts) for x in right]
    pairs, approximate = matching_pairs(a, b)
    rows = []; i = j = 0; budget = PAIR_BUDGET
    for u, v in [*pairs, (len(a), len(b))]:
        gap, coarse = align_gap(a, b, i, j, u, v, budget)
        rows.extend(gap); approximate |= coarse
        budget = max(0, budget - (u-i)*(v-j))
        if u < len(a):
            rows.append(Row(u, v, 'equal' if left[u] == right[v] else 'ignored'))
        i, j = u+1, v+1
    return result_from_rows(rows, approximate)


def result_from_rows(rows, approximate=False):
    hunks = []; l = r = 0; start = None
    for k, row in enumerate(rows):
        changed = row.kind not in ('equal', 'ignored')
        if changed and start is None:
            start = (k, l, r)
        if not changed and start is not None:
            h, l0, r0 = start; hunks.append(Hunk(h, k, l0, l, r0, r)); start = None
        l += row.left is not None; r += row.right is not None
    if start is not None:
        h, l0, r0 = start; hunks.append(Hunk(h, len(rows), l0, l, r0, r))
    return DiffResult(rows, hunks, approximate)


def compare_lines(left, right, opts=Options(), left_path=None, right_path=None):
    if not opts.comments:
        return _compare_core(left,right,opts)
    from smart import projection,language
    if language(left_path)!=language(right_path) or not language(left_path):
        return _compare_core(left,right,opts)
    a,li,_=projection(left,left_path,True); b,ri,_=projection(right,right_path,True)
    base=_compare_core(a,b,opts); rows=[]; l=r=0
    for row in base.rows:
        x=li[row.left] if row.left is not None else None
        y=ri[row.right] if row.right is not None else None
        # All gaps before the next projected line are comment-only lines.
        lx=x if x is not None else l; ry=y if y is not None else r
        while l<lx or r<ry:
            rows.append(Row(l if l<lx else None,r if r<ry else None,'ignored'))
            l+=l<lx; r+=r<ry
        kind=row.kind
        if kind in ('equal','ignored'):
            kind='equal' if left[x]==right[y] else 'ignored'
        rows.append(Row(x,y,kind));l+=x is not None;r+=y is not None
    while l<len(left) or r<len(right):
        rows.append(Row(l if l<len(left) else None,r if r<len(right) else None,'ignored'))
        l+=l<len(left);r+=r<len(right)
    return result_from_rows(rows,base.approximate)


def compare_documents(left,right,opts=Options()):
    result=compare_lines(left.lines,right.lines,opts,left.path,right.path)
    if opts.smart:
        from smart import analyze
        result.smart=analyze(left.lines,right.lines,opts,left.path,right.path,result)
    return result


def classify_paths(left,right,opts=Options()):
    """Return directory status for existing, byte-different files."""
    if not (opts.smart or opts.comments or opts.whitespace or opts.case):return 'modified',''
    try:
        a,b=read_document(left),read_document(right)
        result=compare_documents(a,b,opts)
        if not result.hunks:return 'ignored','文本内容在当前比较规则下相同（字节不同）'
        if result.smart and result.smart.status=='moved':return 'moved','配对函数/调用内容相同，相对顺序变化；请检查语义影响'
        if result.smart and result.smart.status=='ignored' and result.smart.call_pairs:return 'ignored','调用级内容相同；原始空白/换行排版差异仍可在位置比较查看'
        if result.smart and (result.smart.moved or result.smart.moved_changed):return 'moved_modified','含位置变化及内容差异'
    except (OSError,ValueError,UnicodeError,ImportError):
        pass # Binary/oversized/unsupported remain byte-different.
    return 'modified',''


def merged_lines(dest, src, dest_range, src_range, eol, preserve_source=False):
    a, b = dest_range; x, y = src_range
    inserted = [Line(line.body, line.end if preserve_source else (eol if line.end else '')) for line in src[x:y]]
    out = list(dest[:a]) + inserted + list(dest[b:])
    # A missing newline is valid only on the last logical line.
    return [Line(line.body, line.end or eol) if i < len(out)-1 else line for i, line in enumerate(out)]


@dataclass(frozen=True)
class Entry:
    kind: str
    size: int = 0
    detail: str = ''


@dataclass(frozen=True)
class DirRow:
    rel: str
    left: Entry | None
    right: Entry | None
    status: str
    detail: str = ''

    @property
    def folder(self):
        return any(e and e.kind == 'dir' for e in (self.left, self.right))

    @property
    def openable(self):
        return all(e is None or e.kind == 'file' for e in (self.left, self.right)) and self.status != 'error'


class Cancelled(Exception):
    pass


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def excluded(rel, patterns):
    name = rel.rsplit('/', 1)[-1]
    return any(fnmatch.fnmatchcase(name, p) or fnmatch.fnmatchcase(rel, p) for p in patterns)


def scan_tree(root, patterns, cancel=None):
    result = {}; todo = [(Path(root), '')]
    while todo:
        check_cancel(cancel)
        folder, base = todo.pop()
        try:
            with os.scandir(folder) as it:
                for e in it:
                    check_cancel(cancel)
                    rel = f'{base}/{e.name}' if base else e.name
                    if excluded(rel, patterns):
                        continue
                    try:
                        if e.is_symlink():
                            result[rel] = Entry('skip', detail='符号链接，不跟随')
                        elif e.is_dir(follow_symlinks=False):
                            result[rel] = Entry('dir'); todo.append((Path(e.path), rel))
                        elif e.is_file(follow_symlinks=False):
                            result[rel] = Entry('file', e.stat(follow_symlinks=False).st_size)
                        else:
                            result[rel] = Entry('skip', detail='非普通文件')
                    except OSError as exc:
                        result[rel] = Entry('error', detail=str(exc))
        except OSError as exc:
            if not base:
                raise
            result[base] = Entry('error', detail=str(exc))
    return result


def equal_files(a, b, cancel=None):
    with open(a, 'rb') as x, open(b, 'rb') as y:
        while True:
            check_cancel(cancel)
            p, q = x.read(256*1024), y.read(256*1024)
            if p != q:
                return False
            if not p:
                return True


def compare_dirs(left, right, patterns=(), cancel=None, progress=None, opts=Options()):
    a = scan_tree(left, patterns, cancel); b = scan_tree(right, patterns, cancel)
    paths = sorted(a.keys() | b.keys()); result = []
    for n, rel in enumerate(paths):
        check_cancel(cancel)
        x, y = a.get(rel), b.get(rel); detail = ''
        kinds = {e.kind for e in (x, y) if e}
        ancestor=rel.rsplit('/',1)[0] if '/' in rel else ''
        blocked=False
        while ancestor:
            if any(e and e.kind=='error' for e in (a.get(ancestor),b.get(ancestor))): blocked=True; break
            ancestor=ancestor.rsplit('/',1)[0] if '/' in ancestor else ''
        if blocked and (x is None or y is None):
            status='error'; detail='上级目录读取失败，无法确认文件是否存在'
        elif 'error' in kinds:
            status = 'error'; detail = ' / '.join(e.detail for e in (x,y) if e and e.detail)
        elif 'skip' in kinds:
            status = 'skip'; detail = ' / '.join(e.detail for e in (x,y) if e and e.detail)
        elif x is None:
            status = 'right'
        elif y is None:
            status = 'left'
        elif x.kind != y.kind:
            status = 'conflict'; detail = '一侧为目录，另一侧为文件'
        elif x.kind == 'dir':
            status = 'same'
        else:
            try:
                status = 'same' if x.size == y.size and equal_files(Path(left)/rel, Path(right)/rel, cancel) else 'modified'
                if status=='modified':status,detail=classify_paths(Path(left)/rel,Path(right)/rel,opts)
            except OSError as exc:
                status = 'error'; detail = str(exc)
        result.append(DirRow(rel, x, y, status, detail))
        if progress and n % 100 == 0:
            progress(n+1, len(paths))
    return result


def safe_save(doc, target, expected):
    """Atomic replacement; preserve existing permission bits; check known bytes before writing."""
    target = Path(target)
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError('不允许覆盖链接或非普通文件')
    if target.exists():
        current = digest_file(target)
        if expected is not None and current != expected:
            raise ValueError('磁盘文件已变化，请另存或重新加载，避免覆盖他人修改')
        if expected is None:
            raise ValueError('目标已存在，请重新选择或确认另存覆盖')
    elif expected is not None:
        raise ValueError('磁盘文件已被删除，请另存')
    data = doc.bytes()
    if not target.parent.is_dir():
        raise ValueError('目标父目录不存在，请先创建或另存到已有目录')
    mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else None
    fd, tmp = tempfile.mkstemp(prefix='.codediff-', dir=target.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return digest(data)


