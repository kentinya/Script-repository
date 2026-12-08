"""Conservative source-aware comparison. Original text is never reordered or changed.

Position and content are separate views. This is not a compiler or equivalence checker.
"""
from __future__ import annotations
import ast
import bisect
import collections
import difflib
import re
from dataclasses import dataclass
from pathlib import Path

C_EXT = {'.c','.h','.cc','.cpp','.cxx','.hpp','.hh','.hxx','.ino','.cs','.java','.js','.ts'}
C_FUNCTION_EXT = {'.c','.h','.cc','.cpp','.cxx','.hpp','.hh','.hxx','.ino'}
PY_EXT = {'.py','.pyw'}
MAT_EXT = {'.m'}
XML_EXT = {'.xml','.arxml','.html','.htm','.xhtml','.svg'}
# Literal alternatives precede comments: keep //, /* and */ inside literals.
C_SCAN = re.compile(r'(?P<header>^[ \t]*#[ \t]*(?:include|include_next|import)[ \t]*<[^>\n]*>)|(?P<raw>(?:u8|u|U|L)?R"(?P<delim>[^\s()\\]{0,16})\(.*?\)(?P=delim)")|(?P<string>"(?:\\[\s\S]|[^"\\])*"|\'(?:\\[\s\S]|[^\'\\])*\')|(?P<comment>/\*[\s\S]*?(?:\*/|\Z)|//(?:\\\n|[^\n])*)',re.S|re.M)


def suffix(path):
    return Path(path).suffix.lower() if path else ''


def language(path):
    ext=suffix(path)
    if ext in C_FUNCTION_EXT: return 'c'
    if ext in PY_EXT: return 'python'
    if ext in MAT_EXT: return 'matlab'
    if ext in XML_EXT: return 'xml'
    return None


def source(lines):
    return ''.join(x.body+ ('\n' if x.end else '') for x in lines)


def comment_spans(text, lang):
    if lang=='c':
        return [(m.start(),m.end()) for m in C_SCAN.finditer(text) if m.group('comment') is not None]
    if lang in ('python','matlab','xml'):
        from pygments.lexers import PythonLexer, MatlabLexer, XmlLexer
        from pygments.token import Token
        lexer={'python':PythonLexer,'matlab':MatlabLexer,'xml':XmlLexer}[lang]()
        spans=[]
        for start,tok,val in lexer.get_tokens_unprocessed(text):
            if tok in Token.Comment and tok not in Token.Comment.Preproc and tok not in Token.Comment.Hashbang:
                # Preserve Python encoding declarations / type comments and tooling directives.
                if lang=='python' and (re.search(r'coding[:=]\s*[-\w.]+',val) or re.match(r'#\s*(type:|noqa\b|fmt:|pylint:|pyright:)',val)):continue
                if spans and spans[-1][1]==start: spans[-1]=(spans[-1][0],start+len(val))
                else: spans.append((start,start+len(val)))
        return spans
    return []


def projection(lines,path,ignore_comments):
    """Return normalized Line values, source indexes and comment-only indexes.
    Remove comment-only lines; preserve newline style and all non-comment content.
    """
    import engine as E
    lang=language(path)
    if not ignore_comments or not lang:return list(lines),list(range(len(lines))),set()
    text=source(lines); spans=comment_spans(text,lang)
    if not spans:return list(lines),list(range(len(lines))),set()
    # Per-line comment ranges, with original line coordinates retained.
    starts=[]; pos=0
    for line in lines:starts.append(pos);pos+=len(line.body)+(1 if line.end else 0)
    per=collections.defaultdict(list)
    for a,b in spans:
        n=max(0,bisect.bisect_right(starts,a)-1)
        while n<len(lines) and starts[n]<b:
            x=max(0,a-starts[n]); y=min(len(lines[n].body),b-starts[n]);
            if y>=x:per[n].append((x,y))
            n+=1
    out=[]; indexes=[]; skipped=set()
    for i,line in enumerate(lines):
        s=line.body
        if i in per:
            pieces=[]; k=0
            for a,b in per[i]:
                pieces.append(s[k:a]);
                # Comments are whitespace, not deletion that may fuse tokens.
                # Preserve a separator for identifiers and C compound operators;
                # e.g. x/**/+y == x+y, but +/**/+ is not ++.
                before=s[a-1] if a else '';after=s[b] if b<len(s) else ''
                if before and after and not before.isspace() and not after.isspace():
                    if lang!='c' or s.lstrip().startswith('#') or ((before.isalnum() or before=='_') and (after.isalnum() or after=='_')) or before+after in {'++','--','->','<<','>>','<=','>=','==','!=','&&','||','+=','-=','*=','/=','%=','&=','|=','^=','##','/*','//','::','.*','..','%.','%:','<:',':>','<%','%>'} or (before in 'eEpP' and after in '+-' and re.search(r'(?:\d|\.\d)[\w.]*[eEpP]$',s[:a])) or (before.isalnum() and after in '\"\'') or (before.isdigit() and after=='.') or (before=='.' and after.isdigit()):
                        pieces.append(' ')
                # Two runs of spacing on either side of a C comment are
                # one separator in the projected text; leave Python indentation alone.
                if lang=='c' and a and b<len(s) and s[a-1] in ' \t' and s[b] in ' \t' and s[:a].strip():
                    while b<len(s) and s[b] in ' \t':b+=1
                k=b
            pieces.append(s[k:]); s=''.join(pieces)
            if not s.strip():skipped.add(i);continue
            s=s.rstrip()
        out.append(E.Line(s,line.end));indexes.append(i)
    return out,indexes,skipped


@dataclass(frozen=True)
class Unit:
    name:str
    start:int
    end:int
    signature:str=''
    guard:tuple[str,...]=()
    identity:str=''

@dataclass(frozen=True)
class Change:
    name:str
    kind:str
    left:tuple[int,int]|None
    right:tuple[int,int]|None
    detail:str=''
    merge_safe:bool=True
    is_call:bool=False

@dataclass
class Report:
    changes:list[Change]
    matched:int
    supported:bool
    note:str=''
    pairs:list[Change]|None=None
    call_pairs:list[Change]|None=None
    @property
    def moved(self):return sum(c.kind=='move' for c in self.changes)
    @property
    def moved_changed(self):return sum(c.kind=='move_change' for c in self.changes)
    @property
    def changed(self):return sum(c.kind!='move' for c in self.changes)
    @property
    def status(self):return 'moved' if self.moved and not self.changed else 'modified' if self.changed else 'ignored'


# Tokens, rather than deleting whitespace, keep distinct identifiers distinct.
TOKEN=re.compile(r'[A-Za-z_]\w*|\d+(?:\.\d+)?|::|->|&&|\|\||==|!=|<=|>=|<<|>>|\S')
def signature_key(s):
    return ' '.join(TOKEN.findall(s))


def simple_overload_key(args,rest):
    """Parameter type key for simple declarations, not a C++ type resolver.
    Complex templates, function pointers and arrays use the full signature instead.
    """
    if any(c in args for c in '()[]<>{}') :return ''
    types=[]
    for arg in args.split(',') if args.strip() else []:
        tokens=TOKEN.findall(arg.split('=',1)[0])
        if not tokens:return ''
        if not all(re.fullmatch(r'[A-Za-z_]\w*|::|\*|&|&&',t) for t in tokens):return ''
        last=tokens[-1]
        # Do not strip an unnamed type, qualification, or builtin type keyword.
        reserved={'void','bool','char','wchar_t','char8_t','char16_t','char32_t','short','int','long','float','double','signed','unsigned','const','volatile','restrict','__restrict','__restrict__','auto','decltype'}
        if len(tokens)>1 and re.fullmatch(r'[A-Za-z_]\w*',last) and last not in reserved:
            prefix=tokens[:-1]
            if prefix[-1] not in {'::','struct','class','enum','union','typename'} and any(t not in {'const','volatile','restrict','__restrict','__restrict__'} for t in prefix):
                tokens=prefix
        types.append(' '.join(tokens))
    # C++ const/volatile/ref qualifiers distinguish overloads; storage and
    # return type do not. Ignore other suffixes only after header validation.
    tail=rest.split('->',1)[0]
    tail=re.sub(r'\b(?:noexcept|__attribute__|__declspec)\s*\(.*\)', '',tail,flags=re.S)
    tail=re.sub(r'\[\[.*?\]\]','',tail,flags=re.S)
    qual=[t for t in TOKEN.findall(tail) if t in {'const','volatile','&','&&'}]
    return '('+', '.join(types)+') '+' '.join(qual)


def c_header(header,scope):
    # Locate outer parameter lists: FUNC(type, mem) Name(args), attributes,
    # nested P2VAR/FUNC_PTR arguments, multiline declarations and qualifiers.
    groups=[];depth=0;opener=None
    for p,ch in enumerate(header):
        if ch=='(':
            if depth==0:opener=p
            depth+=1
        elif ch==')':
            depth-=1
            if depth<0:return None
            if depth==0:groups.append((opener,p+1))
        elif ch=='=' and depth==0:return None  # initializer, not a function
    if depth or not groups:return None
    excluded={'if','while','for','switch','catch','sizeof','alignof','__attribute__','__declspec','noexcept','decltype','requires','alignas','static_assert','FUNC','P2FUNC','P2VAR','P2CONST','CONST','VAR'}
    for a,b in reversed(groups):
        before=header[:a];m=re.search(r'((?:[A-Za-z_]\w*\s*::\s*)*~?[A-Za-z_]\w*)\s*$',before)
        if not m:continue
        name=re.sub(r'\s+','',m.group(1));short=name.split('::')[-1]
        if short in excluded:continue
        rest=header[b:].strip()
        # Do not mistake a leading macro for the function. Allow common trailing
        # qualifiers and attributes, but not another arbitrary declarator.
        suffix=re.sub(r'\b(?:noexcept|__attribute__|__declspec)\s*\(.*\)', '', rest,flags=re.S)
        suffix=re.sub(r'\[\[.*?\]\]', '', suffix,flags=re.S)
        suffix=re.sub(r'\b(?:const|volatile|override|final|noexcept)\b|&&|&','',suffix).strip()
        if suffix and not suffix.startswith('->'):continue
        prefix=before[:m.start()].strip()
        if not prefix and not scope and '::' not in name:continue
        if re.search(r'\b(?:namespace|typedef)\b',prefix) or re.search(r'\boperator\b',prefix):continue
        qualified='::'.join((*scope,name)) if scope else name
        # Argument list plus trailing qualifiers distinguish overloads. Include
        # declaration prefix for exact identity, even where return type changes.
        return qualified,signature_key(prefix+' '+header[a:b]+' '+rest),simple_overload_key(header[a+1:b-1],rest)
    return None


def c_units(lines):
    text=source(lines)
    if not text:return []
    blank=lambda s:re.sub(r'[^\n]',' ',s)
    masked=C_SCAN.sub(lambda m:blank(m.group()),text)
    starts=[0]+[m.end() for m in re.finditer('\n',text)]
    # Record conditional compilation branch identity before masking directives.
    directives=list(re.finditer(r'(?m)^[ \t]*#(?:\\\n|[^\n])*',masked))
    guards=[];active=[];di=0
    for ln,start in enumerate(starts):
        while di<len(directives) and directives[di].start()<=start:
            d=directives[di];raw=text[d.start():d.end()];m=re.match(r'\s*#\s*(\w+)(.*)',raw,re.S)
            if m:
                op,arg=m.groups();arg=signature_key(C_SCAN.sub(lambda x:blank(x.group()) if x.group('comment') is not None else x.group(),arg))
                if op in ('if','ifdef','ifndef'):active.append((op+' '+arg,))
                elif op in ('elif','elifdef','elifndef','else') and active:active[-1]=(*active[-1],op+' '+arg)
                elif op=='endif' and active:active.pop()
            di+=1
        guards.append(tuple(' / '.join(x) for x in active))
    # Keep directives out of the function header scanner. Their text is still
    # compared in the residual, and within functions in the original range.
    masked=re.sub(r'(?m)^[ \t]*#(?:\\\n|[^\n])*',lambda m:blank(m.group()),masked)
    units=[];stack=[];scope=[];boundary=0;parens=0;brackets=0
    for m in re.finditer(r'[{};():\[\]]',masked):
        k=m.start();ch=m.group()
        # A function body is opaque here; only brace balance matters.
        opaque=bool(stack and stack[-1][0]!='scope')
        if opaque:
            if ch=='{':stack.append(('body',None))
            elif ch=='}':
                typ,candidate=stack.pop()
                if typ=='function':
                    ln=bisect.bisect_right(starts,k)-1;line_end=starts[ln+1] if ln+1<len(starts) else len(text)
                    name,sig,identity,begin=candidate
                    if not masked[k+1:line_end].strip():units.append(Unit(name,begin,ln+1,sig,guards[begin],identity))
                if not stack or stack[-1][0]=='scope':boundary=k+1;parens=brackets=0
            continue
        if ch=='(':parens+=1;continue
        if ch==')':parens=max(0,parens-1);continue
        if ch=='[':brackets+=1;continue
        if ch==']':brackets=max(0,brackets-1);continue
        if parens or brackets:continue
        if ch==';':boundary=k+1;continue
        if ch==':' and scope and re.fullmatch(r'\s*(public|protected|private)\s*',masked[boundary:k]):boundary=k+1;continue
        if ch=='}':
            if not stack:return []
            typ,n=stack.pop()
            if typ=='scope':del scope[-n:]
            boundary=k+1;continue
        if ch!='{':continue
        header=masked[boundary:k];trimmed=header.strip();start=boundary+len(header)-len(header.lstrip())
        ns=re.fullmatch(r'(?:inline\s+)?namespace\s+([A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*)',trimmed)
        cls=re.fullmatch(r'(?:class|struct)\s+([A-Za-z_]\w*)(?:\s+final)?(?:\s*:[^{};]+)?',trimmed)
        if ns or cls:
            names=re.split(r'\s*::\s*',(ns or cls).group(1));scope.extend(names);stack.append(('scope',len(names)));boundary=k+1;continue
        if re.fullmatch(r'namespace',trimmed):scope.append('<anonymous>');stack.append(('scope',1));boundary=k+1;continue
        # extern "C" blocks (literal is masked) are kept as structural scope.
        if trimmed=='extern':scope.append('<extern>');stack.append(('scope',1));boundary=k+1;continue
        parsed=c_header(trimmed,scope)
        ln=bisect.bisect_right(starts,start)-1
        if parsed and not text[starts[ln]:start].strip():stack.append(('function',(*parsed,ln)))
        else:stack.append(('body',None))
    return units if not stack else []


def py_units(lines):
    try:root=ast.parse(source(lines))
    except (SyntaxError,ValueError,RecursionError):return []
    units=[]
    for n in root.body:
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and n.end_lineno:
            sig=ast.dump(n.args,include_attributes=False) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) else ast.dump(ast.Tuple(elts=n.bases,ctx=ast.Load()),include_attributes=False)
            units.append(Unit(n.name,min([n.lineno]+[x.lineno for x in n.decorator_list])-1,n.end_lineno,type(n).__name__+' '+sig))
    return units


def exact_moves(left,right,opts,left_path,right_path,positional):
    import engine as E
    ignore=opts.comments and language(left_path)==language(right_path)
    la,li,_=projection(left,left_path,ignore);ra,ri,_=projection(right,right_path,ignore)
    a=[E.key(x,opts) for x in la];b=[E.key(x,opts) for x in ra]
    pairs,approx=E.matching_pairs(a,b)
    if approx:return None
    used_a={x for x,y in pairs};used_b={y for x,y in pairs}
    ca=collections.Counter(a);cb=collections.Counter(b)
    bp={k:i for i,k in enumerate(b) if cb[k]==1 and i not in used_b}
    candidates=[];seen=set();budget=2*(len(a)+len(b))+1
    for i,k in enumerate(a):
        if i in used_a or i in seen or ca[k]!=1 or k not in bp:continue
        # A substantive, unique line serves as anchor; extend over matching
        # adjacent unmatched lines. Ignore isolated braces/blank/repeated lines.
        if len(re.sub(r'[^A-Za-z0-9_\u0080-\uffff]','',la[i].body))<5:continue
        j=bp[k];x,y=i,j;u,v=i+1,j+1
        while x>0 and y>0 and x-1 not in used_a and y-1 not in used_b and a[x-1]==b[y-1] and budget>0:x-=1;y-=1;budget-=1
        while u<len(a) and v<len(b) and u not in used_a and v not in used_b and a[u]==b[v] and budget>0:u+=1;v+=1;budget-=1
        if u-x>=2 or len(la[i].body.strip())>=12:
            candidates.append((x,u,y,v));seen.update(range(x,u))
    if not candidates:return None
    # Non-overlapping block pairs, original line ranges and independent content.
    aa=set();bb=set();changes=[]
    for x,u,y,v in sorted(candidates,key=lambda t:(-(t[1]-t[0]),t[0])):
        if any(i in aa for i in range(x,u)) or any(i in bb for i in range(y,v)):continue
        aa.update(range(x,u));bb.update(range(y,v))
        l=(li[x],li[u-1]+1);r=(ri[y],ri[v-1]+1)
        changes.append(Change(f'代码块 A:{l[0]+1}', 'move',l,r,'唯一锚点匹配的完全相同文本块；顺序变化仍可能影响逻辑。'))
    if not changes:return None
    if [k for i,k in enumerate(a) if i not in aa]!=[k for i,k in enumerate(b) if i not in bb]:
        changes.append(Change('剩余未匹配内容','other',None,None,'去除已识别的移动块后仍有差异，请检查位置比较。'))
    changes.sort(key=lambda c:c.left[0] if c.left else len(left))
    return Report(changes,0,True,'通用文本模式仅识别有唯一锚点的完全相同移动块；不推断修改后移动或语义等价。')


def match_units(left,right,lu,ru,opts,left_path,right_path):
    """One-to-one matches. Exact contents, unique signatures, then guarded
    mutual-best similarity. Never pair across different conditional guards.
    """
    import engine as E
    lg=collections.defaultdict(list);rg=collections.defaultdict(list)
    for i,u in enumerate(lu):lg[(u.name,u.guard)].append(i)
    for j,u in enumerate(ru):rg[(u.name,u.guard)].append(j)
    def fingerprint(lines,u,path):
        projected,_,_=projection(lines[u.start:u.end],path,opts.comments)
        return tuple(E.key(x,opts) for x in projected)
    lf={i:fingerprint(left,u,left_path) for i,u in enumerate(lu)}
    rf={j:fingerprint(right,u,right_path) for j,u in enumerate(ru)}
    pairs=[];amb_l=set();amb_r=set()
    budget=2_000_000
    for k in sorted(lg.keys()&rg.keys()):
        aa=set(lg[k]);bb=set(rg[k]);original=(len(aa),len(bb))
        def pair(i,j,reason):
            pairs.append((i,j,reason));aa.remove(i);bb.remove(j)
        # Same signature and exact normalized text; multiple identical copies
        # are paired in occurrence order only (no changed-content merge).
        ag=collections.defaultdict(list);bg=collections.defaultdict(list)
        for i in sorted(aa):ag[(lu[i].signature,lf[i])].append(i)
        for j in sorted(bb):bg[(ru[j].signature,rf[j])].append(j)
        for key in ag.keys()&bg.keys():
            for i,j in zip(ag[key],bg[key]):pair(i,j,'完整内容相同' if len(ag[key])==len(bg[key])==1 else '相同副本按出现顺序配对')
        # Unique signature amongst remaining overloads, independent of order.
        ag=collections.defaultdict(list);bg=collections.defaultdict(list)
        for i in sorted(aa):ag[lu[i].signature].append(i)
        for j in sorted(bb):bg[ru[j].signature].append(j)
        for key in ag.keys()&bg.keys():
            if key and len(ag[key])==len(bg[key])==1:pair(ag[key][0],bg[key][0],'唯一函数签名')
        # Simple parameter-type identity survives renaming arguments, changing
        # defaults/return type or adding storage qualifiers. Complex declarations
        # deliberately fall back to the full signature and similarity.
        ag=collections.defaultdict(list);bg=collections.defaultdict(list)
        for i in sorted(aa):ag[lu[i].identity].append(i)
        for j in sorted(bb):bg[ru[j].identity].append(j)
        for key in ag.keys()&bg.keys():
            if key and len(ag[key])==len(bg[key])==1:pair(ag[key][0],bg[key][0],'唯一参数类型及成员限定符')
        if original==(1,1) and len(aa)==len(bb)==1:
            pair(next(iter(aa)),next(iter(bb)),'作用域内唯一同名函数（签名可能变化）')
        # For remaining duplicates, use normalized content and signature.
        # Only strong mutual best matches with a clear margin are accepted.
        # Similarity uses bounded token samples and never breaks a tie by line number.
        if aa and bb and len(aa)*len(bb)<=256 and budget>0:
            def tokens(fp):
                t=TOKEN.findall('\n'.join(x[0] for x in fp));return t if len(t)<=450 else t[:225]+t[-225:]
            at={i:tokens(lf[i]) for i in aa};bt={j:tokens(rf[j]) for j in bb}
            matrix={}
            for i in sorted(aa):
                for j in sorted(bb):
                    cost=max(1,len(at[i])*len(bt[j]));budget-=cost
                    if budget<0:break
                    score=difflib.SequenceMatcher(None,at[i],bt[j],autojunk=False).ratio()
                    if lu[i].signature==ru[j].signature:score=min(1.,score+.06)
                    matrix[i,j]=score
                if budget<0:break
            if len(matrix)==len(aa)*len(bb):
                def best(values):
                    values=sorted(values,reverse=True)
                    return values[0] if values and values[0][0]>=.76 and (len(values)==1 or values[0][0]-values[1][0]>=.09) else None
                # Compute against the original matrix before removing any candidates.
                candidates=[]
                for i in sorted(aa):
                    row=best([(matrix[i,j],j) for j in bb])
                    if row is None:continue
                    score,j=row;col=best([(matrix[x,j],x) for x in aa])
                    if col and col[1]==i:candidates.append((i,j,score))
                for i,j,score in candidates:pair(i,j,f'双向唯一高相似度 {score:.0%}（启发式，请核对）')
        if aa and bb:amb_l.update(aa);amb_r.update(bb)
    return sorted(pairs),amb_l,amb_r


def analyze(left,right,opts,left_path,right_path,positional):
    """Separate original positions and independently aligned function pairs."""
    import engine as E
    lang=language(left_path)
    if lang!=language(right_path) or lang not in ('c','python'):
        return (exact_moves(left,right,opts,left_path,right_path,positional) if positional.hunks else None) or Report([Change('原始文本差异','other',None,None,'此文件类型使用常规比较')] if positional.hunks else [],0,False,'没有可靠的移动块；函数识别仅支持常见 C/C++ 函数、Python 顶层函数/类。')
    extract=c_units if lang=='c' else py_units
    lu,ru=extract(left),extract(right)
    if not lu and not ru:
        return (exact_moves(left,right,opts,left_path,right_path,positional) if positional.hunks else None) or Report([Change('原始文本差异','other',None,None,'没有可可靠匹配的同名函数')] if positional.hunks else [],0,False,'未识别到可配对的函数或移动块，保留常规差异。')
    pairs,amb_l,amb_r=match_units(left,right,lu,ru,opts,left_path,right_path)
    lc=collections.Counter(u.name for u in lu);rc=collections.Counter(u.name for u in ru)
    def label(u,side='A'):
        if max(lc[u.name],rc[u.name])<=1:return u.name
        # Short labels fit the compact view; tooltips retain complete signature.
        return f'{u.name}{u.identity.strip()} [{side}:{u.start+1}]'
    def detail(u):return ('签名: '+u.signature)+('；条件: '+' > '.join(u.guard) if u.guard else '')
    # LIS over paired unit indexes, not names: every overload has its own identity.
    modified=[bool(E.compare_lines(left[lu[i].start:lu[i].end],right[ru[j].start:ru[j].end],opts,left_path,right_path).hunks) for i,j,_ in pairs]
    tree=[-1]*(len(ru)+1);scores=[];prev=[]
    def better(i,j):
        if i<0:return j
        if j<0:return i
        return i if scores[i]>=scores[j] else j
    for k,(_,y,_) in enumerate(pairs):
        j=y;best=-1
        while j>0:best=better(best,tree[j]);j-=j&-j
        prev.append(best);old=scores[best] if best>=0 else (0,0)
        scores.append((old[0]+1,old[1]+int(not modified[k])))
        j=y+1
        while j<len(tree):tree[j]=better(tree[j],k);j+=j&-j
    keep=set();k=max(range(len(scores)),key=scores.__getitem__) if scores else -1
    while k>=0:keep.add(k);k=prev[k]
    changes=[];all_pairs=[];call_pairs=[];used_l=set();used_r=set()
    for k,(i,j,reason) in enumerate(pairs):
        x,y=lu[i],ru[j];used_l.add(i);used_r.add(j)
        moved=k not in keep;changed=modified[k]
        kind='move_change' if moved and changed else 'move' if moved else 'change' if changed else 'equal'
        d=reason+'；A '+detail(x)+'；B '+detail(y)
        c=Change(label(x),kind,(x.start,x.end),(y.start,y.end),d,not reason.startswith('双向'))
        if lang=='c':
            from call_compare import analyze_calls
            calls,complete=analyze_calls(left,right,x,y,opts,left_path,right_path)
            if not c.merge_safe:
                # Ambiguous parent functions must not authorize child merges.
                from dataclasses import replace
                calls=[replace(v,merge_safe=False) for v in calls];complete=False
            call_pairs.extend(calls)
            if complete:
                actual=[v for v in calls if v.kind!='equal']
                # Report nested changes once, not as a second whole-function diff.
                # Keep the parent in the all-functions view, but prevent a whole
                # body merge from changing call order or including ignored comments.
                parent_kind='move_change' if moved and any(v.kind not in ('move','equal') for v in actual) else 'move' if moved else 'change' if any(v.kind not in ('move','equal') for v in actual) else 'equal'
                c=Change(c.name,parent_kind,c.left,c.right,d+'；调用级差异请在全部调用中查看。',False)
                all_pairs.append(c)
                if moved:changes.append(Change(c.name,'move',c.left,c.right,d+'；函数整体顺序变化；内部调用另列。',False))
                changes.extend(actual)
                continue
        all_pairs.append(c)
        if kind!='equal':changes.append(c)
    for i,u in enumerate(lu):
        if i not in used_l:
            if i in amb_l:changes.append(Change(label(u),'ambiguous',(u.start,u.end),None,'重名候选无法可靠区分，禁止自动合并；A '+detail(u)))
            else:changes.append(Change(label(u),'delete',(u.start,u.end),None,'未找到相同作用域/条件的配对；A '+detail(u)))
    for j,u in enumerate(ru):
        if j not in used_r:
            if j in amb_r:changes.append(Change(label(u,'B'),'ambiguous',None,(u.start,u.end),'重名候选无法可靠区分，禁止自动合并；B '+detail(u)))
            else:changes.append(Change(label(u,'B'),'insert',None,(u.start,u.end),'未找到相同作用域/条件的配对；B '+detail(u)))
    def residual(lines,units,path):
        normalized,idx,_=projection(lines,path,opts.comments)
        covered=set(i for u in units for i in range(u.start,u.end))
        return [E.key(line,opts) for line,i in zip(normalized,idx) if i not in covered and line.body.strip()]
    if residual(left,lu,left_path)!=residual(right,ru,right_path):
        changes.append(Change('函数外代码','other',None,None,'全局变量、宏、声明或未识别结构存在差异，请检查位置比较。'))
    if positional.hunks and not changes and not call_pairs:
        fallback=exact_moves(left,right,opts,left_path,right_path,positional)
        if fallback:
            fallback.pairs=all_pairs;fallback.call_pairs=call_pairs;fallback.matched=len(pairs);return fallback
        changes.append(Change('其他位置或格式差异','other',None,None,'存在未归类的原始差异，请检查位置比较。'))
    changes.sort(key=lambda c:(c.left is None,c.left[0] if c.left else c.right[0] if c.right else len(left)))
    return Report(changes,len(pairs),True,'作用域、条件编译、签名与内容一对一匹配；不确定候选单独列出。移动按最小相对顺序变化集识别，不代表编译/运行语义等价。独立调用按完整语句配对；控制流或非调用内容变化仍保留父级差异。',all_pairs,call_pairs)
