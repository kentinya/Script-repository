"""Conservative statement-level alignment for C/C++ generated runnable code.

Recognizes standalone calls at the outermost function-body level, including
(void) casts, multi-line arguments and nested parentheses. It never treats
control-flow changes or moving across non-call statements as semantic equality.
"""
from __future__ import annotations
import bisect
import collections
import re
from dataclasses import dataclass

@dataclass(frozen=True)
class Call:
    name: str
    start: int
    end: int
    group: int
    fingerprint: tuple
    guard: tuple=()

# Standalone call, not assignment, return, declaration, if/for/while or macro definition.
HEAD = re.compile(r'\s*(?:\(\s*void\s*\)\s*)?((?:[A-Za-z_]\w*\s*::\s*)*[A-Za-z_]\w*)\s*\(')
# Simple generated RTE calls may be rewrapped by a code generator. Normalize
# only unambiguous identifier/address/integer arguments, not arbitrary C syntax.
SIMPLE_ARG=r'(?:&\s*)?[A-Za-z_]\w*|[0-9]+[uUlL]*'
SIMPLE_RTE=re.compile(r'\s*(?P<cast>\(\s*void\s*\)\s*)?(?P<name>Rte_[A-Za-z0-9_]+)\s*\(\s*(?P<args>(?:(?:'+SIMPLE_ARG+r')(?:\s*,\s*(?:'+SIMPLE_ARG+r'))*)?)\s*\)\s*;\s*')
EXCLUDED = {'if','else','for','while','switch','return','sizeof','alignof','static_assert','do','catch','throw','case','goto','new','delete','asm','__asm__'}


def extract(lines, unit, opts, path):
    """Return calls and non-call fingerprint; ranges use original file lines.
    Only complete, line-isolated statements are accepted for safe line merges.
    Conditional compilation branches are recorded; a call never spans a directive.
    """
    import engine as E
    from smart import source, C_SCAN, projection
    part = lines[unit.start:unit.end]
    text = source(part)
    if not text:return [], ()
    blank=lambda s:re.sub(r'[^\n]',' ',s)
    masked=C_SCAN.sub(lambda m:blank(m.group()),text)
    directives=list(re.finditer(r'(?m)^[ \t]*#(?:\\\n|[^\n])*',masked))
    # Track branch identity and retain directive barriers in the residual.
    active=[];guards=[];events={};chunks=[];cursor=0
    for d in directives:
        raw=text[d.start():d.end()];m=re.match(r'\s*#\s*(\w+)(.*)',raw,re.S)
        if m:
            op,arg=m.groups();arg=' '.join(C_SCAN.sub(lambda z:' ' if z.group('comment') else z.group(),arg).split())
            if op in ('if','ifdef','ifndef'):active.append((op+' '+arg,))
            elif op in ('elif','elifdef','elifndef','else') and active:active[-1]=(*active[-1],op+' '+arg)
            elif op=='endif' and active:active.pop()
        guards.append((d.end(),tuple(active)))
        events[d.start()]=d.end();chunks.append(masked[cursor:d.start()]);chunks.append('#'+blank(masked[d.start()+1:d.end()]));cursor=d.end()
    chunks.append(masked[cursor:]);masked=''.join(chunks)
    guard_ends=[p for p,_ in guards]
    starts=[0]+[m.end() for m in re.finditer('\n',text)]
    def line_at(pos):return bisect.bisect_right(starts,pos)-1
    depth=paren=bracket=0; boundary=None; spans=[]
    # Function header can contain macros and parentheses. Once inside a body,
    # only consider complete semicolon-terminated outer-scope statements.
    for m in re.finditer(r'[#{}();\[\]]',masked):
        ch=m.group(); pos=m.start()
        if ch=='#' and pos in events:
            if depth==1 and not paren and not bracket and boundary is not None and not masked[boundary:pos].strip():boundary=events[pos]
            continue
        if ch=='(':paren+=1;continue
        if ch==')':paren-=1;continue
        if ch=='[':bracket+=1;continue
        if ch==']':bracket-=1;continue
        if paren or bracket:continue
        if ch=='{':
            depth+=1
            if depth==1:boundary=pos+1
            continue
        if ch=='}':
            depth-=1
            if depth==1:boundary=pos+1
            continue
        if ch!=';' or depth!=1 or boundary is None:continue
        raw=masked[boundary:pos+1]; match=HEAD.match(raw)
        if match:
            name=re.sub(r'\s+','',match.group(1)); opener=boundary+match.end()-1
            # The first argument list must close immediately before the ;.
            n=0;close=None
            for token in re.finditer(r'[()]',masked[opener:pos]):
                n+=1 if token.group()=='(' else -1
                if n==0:close=opener+token.end();break
            begin=boundary+len(raw)-len(raw.lstrip()); lo=line_at(begin);hi=line_at(pos)+1
            line_end=starts[hi] if hi<len(starts) else len(text)
            if (name not in EXCLUDED and close is not None and not masked[close:pos].strip()
                and not text[starts[lo]:begin].strip() and not masked[pos+1:line_end].strip() and '#' not in raw):
                gi=bisect.bisect_right(guard_ends,begin)-1
                spans.append((name,lo,hi,guards[gi][1] if gi>=0 else ()))
        boundary=pos+1
    # Guard against overlapping ranges and block comments spanning boundaries.
    if depth or paren or bracket:return [],None
    comment_ranges=[(m.start(),m.end()) for m in C_SCAN.finditer(text) if m.group('comment')]
    safe=[]; ci=0
    for name,lo,hi,guard in spans:
        start=starts[lo];end=starts[hi] if hi<len(starts) else len(text)
        while ci<len(comment_ranges) and comment_ranges[ci][1]<=start:ci+=1
        if ci<len(comment_ranges) and comment_ranges[ci][0]<start<comment_ranges[ci][1]:continue
        cj=ci
        while cj<len(comment_ranges) and comment_ranges[cj][1]<=end:cj+=1
        if cj<len(comment_ranges) and comment_ranges[cj][0]<end<comment_ranges[cj][1]:continue
        if safe and lo<safe[-1][2]:continue
        safe.append((name,lo,hi,guard))
    # Project whole function once so comments retain their original context.
    projected,idx,_=projection(part,path,opts.comments)
    keys={i:E.key(line,opts) for line,i in zip(projected,idx)}
    projected_map=dict(zip(idx,projected))
    residual=[];calls=[];cursor=0
    for name,lo,hi,guard in safe:
        residual.extend(keys[i] for i in range(cursor,lo) if i in keys and keys[i][0].strip())
        # Empty lines between standalone calls are presentation-only in smart view.
        group=len(residual)
        fp=tuple(keys[i] for i in range(lo,hi) if i in keys)
        if opts.eol and name.startswith('Rte_'):
            # Preserve the cast, callee and all argument tokens. Complex
            # expressions/literals fall back to the original line comparison.
            simple=SIMPLE_RTE.fullmatch('\n'.join(projected_map[i].body for i in range(lo,hi) if i in projected_map))
            if simple:
                identity=(bool(simple.group('cast')),simple.group('name'),re.sub(r'\s+','',simple.group('args')))
                if opts.case:identity=(identity[0],identity[1].casefold(),identity[2].casefold())
                fp=('simple-rte',*identity)
        calls.append(Call(name,unit.start+lo,unit.start+hi,group,fp,guard));cursor=hi
    residual.extend(keys[i] for i in range(cursor,len(part)) if i in keys and keys[i][0].strip())
    return calls,tuple(residual)


def analyze_calls(left,right,x,y,opts,left_path,right_path):
    """Return call entries and whether they fully explain function differences.
    A function with changed non-call code retains its ordinary parent diff.
    """
    from smart import Change
    import engine as E
    a,ar=extract(left,x,opts,left_path);b,br=extract(right,y,opts,right_path)
    if not a and not b:return [],False
    if ar is None or br is None:return [],False
    complete=ar==br
    # If non-call code changed, show independent call identity for review but
    # never let this refinement hide the parent change or enable unsafe merges.
    pairs=[];amb_a=set();amb_b=set();used_a=set();used_b=set()
    ag=collections.defaultdict(list);bg=collections.defaultdict(list)
    for i,c in enumerate(a):ag[(c.name,c.guard)].append(i)
    for j,c in enumerate(b):bg[(c.name,c.guard)].append(j)
    for key in sorted(ag.keys()&bg.keys()):
        aa=set(ag[key]);bb=set(bg[key]);af=collections.defaultdict(list);bf=collections.defaultdict(list)
        def pair(i,j,reason):
            pairs.append((i,j,reason));aa.remove(i);bb.remove(j);used_a.add(i);used_b.add(j)
        # Full content first, preferring the same statement context for duplicates.
        for i in sorted(aa):af[a[i].fingerprint].append(i)
        for j in sorted(bb):bf[b[j].fingerprint].append(j)
        for fp in af.keys()&bf.keys():
            xg=collections.defaultdict(list);yg=collections.defaultdict(list)
            for i in af[fp]:xg[a[i].group].append(i)
            for j in bf[fp]:yg[b[j].group].append(j)
            if complete:
                for g in xg.keys()&yg.keys():
                    for i,j in zip(xg[g],yg[g]):pair(i,j,'完整调用名称及内容一致')
            for i,j in zip([i for i in af[fp] if i in aa],[j for j in bf[fp] if j in bb]):
                pair(i,j,'完整调用名称及内容一致')
        if len(aa)==len(bb)==1:
            i,j=next(iter(aa)),next(iter(bb))
            # Identical repeated copies leave no reliable way to know which
            # occurrence was edited. Keep that case review-only.
            if len(af[a[i].fingerprint])==len(bf[b[j].fingerprint])==1:
                pair(i,j,'同一 Runnable 内唯一剩余同名调用')
        if aa and bb:amb_a.update(aa);amb_b.update(bb)
    # Longest increasing subsequence: inserted calls shift line numbers but do
    # not mark every following call as moved. Favor keeping unchanged calls.
    pairs.sort();tree=[-1]*(len(b)+1);scores=[];prev=[]
    def better(i,j):
        if i<0:return j
        if j<0:return i
        return i if scores[i]>=scores[j] else j
    for k,(i,j,_) in enumerate(pairs):
        p=j;best=-1
        while p:best=better(best,tree[p]);p-=p&-p
        prev.append(best);old=scores[best] if best>=0 else (0,0)
        scores.append((old[0]+1,old[1]+int(a[i].fingerprint==b[j].fingerprint)))
        p=j+1
        while p<len(tree):tree[p]=better(tree[p],k);p+=p&-p
    keep=set();k=max(range(len(scores)),key=scores.__getitem__) if scores else -1
    while k>=0:keep.add(k);k=prev[k]
    entries=[]
    context=f'所属函数：{x.name}；完整语句级匹配。'
    for k,(i,j,reason) in enumerate(pairs):
        p,q=a[i],b[j];changed=p.fingerprint!=q.fingerprint;moved=k not in keep or (complete and p.group!=q.group)
        kind='move_change' if changed and moved else 'change' if changed else 'move' if moved else 'equal'
        d=context+reason+'；保留原始行号。'+('相对执行顺序变化可能影响行为，需人工评审。' if moved else '仅行号偏移不是移动。')
        entries.append(Change(p.name,kind,(p.start,p.end),(q.start,q.end),d,complete and p.group==q.group,True))
    for calls,used,amb,side in ((a,used_a,amb_a,0),(b,used_b,amb_b,1)):
        for i,p in enumerate(calls):
            if i in used:continue
            span=(p.start,p.end);kind='ambiguous' if i in amb else 'delete' if side==0 else 'insert'
            entries.append(Change(p.name,kind,span if side==0 else None,span if side==1 else None,context+('重名调用无法可靠配对。' if i in amb else '未找到同一语句上下文的配对。'),False,True))
    entries.sort(key=lambda c:(c.left is None,c.left[0] if c.left else c.right[0]))
    return entries,complete
