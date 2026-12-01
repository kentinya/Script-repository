# -*- coding: utf-8 -*-
"""Excel 车辆信号曲线分析器；Python 3.10+，离线运行。"""
from __future__ import annotations
import ast
import csv
import io
import json
import math
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from datetime import datetime

import numpy as np
import pandas as pd
import matplotlib
from matplotlib import font_manager
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

NS = 1_000_000_000
PACK = 10
MISSING = {'', 'null', 'none', 'nan', 'nat', 'n/a', '<na>'}
COL_ALIASES = {'vin': ('车辆VIN码','VIN码','VIN','车辆VIN'),
               'collect': ('采集时间','采样时间','collection_time','采集时刻'),
               'report': ('上报时间','report_time','上传时间')}
ANCHORS = ['采集时间 = 首样本 (t ~ t+9s)', '采集时间 = 末样本 (t-9s ~ t)', '采集时间 = 包结束 (t-10s ~ t-1s)']
SCALARS = ['单值仅在采集时刻有样本', '单值展开为整包恒定值（假设）']
COLORS = ['#1976D2','#0B967D','#C65B12','#8A56B5','#B73F77','#607D8B','#6A8A20','#AD593A']
CURSOR_COLORS = {'A':'#D42B39','B':'#7B3DD0'}


def is_missing(v):
    if v is None or v is pd.NA: return True
    if isinstance(v, str): return v.strip().lower() in MISSING
    try: return bool(pd.isna(v))
    except (TypeError, ValueError): return False


def atom(v):
    if is_missing(v): return None
    if isinstance(v, (bool, np.bool_)): return 'TRUE' if v else 'FALSE'
    if isinstance(v, (int,float,np.number)):
        v = float(v)
        return v if math.isfinite(v) else None
    s = str(v).strip()
    if len(s)>=2 and s[0]==s[-1] and s[0] in "\"'": s=s[1:-1].strip()
    if s.lower() in MISSING: return None
    try:
        normalized=unicodedata.normalize('NFKC',s).replace('−','-').strip()
        if re.fullmatch(r'[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?',normalized): normalized=normalized.replace(',','')
        n=float(normalized)
        if math.isfinite(n): return n
        if s.lower() in {'inf','-inf','+inf','infinity','-infinity','+infinity'}: return None
    except ValueError: pass
    return s


def parse_cell(v):
    """Parse numeric/text packets, including quoted and multiline Excel cells."""
    if isinstance(v, (list,tuple,np.ndarray)): return [atom(x) for x in v], True
    if is_missing(v): return [None], False
    if not isinstance(v,str): return [atom(v)], False
    s=v.strip().lstrip('\ufeff').replace('［','[').replace('］',']')
    # Some cloud exports encode an array as a JSON string or quote the whole cell.
    for _ in range(3):
        if len(s)<2 or s[0]!=s[-1] or s[0] not in "\"'": break
        inner=None
        for parser in (json.loads,ast.literal_eval):
            try:
                val=parser(s)
                if isinstance(val,str): inner=val; break
            except (ValueError,SyntaxError,TypeError): pass
        inner=(inner if inner is not None else s[1:-1]).strip().replace('［','[').replace('］',']')
        if not (inner.startswith('[') or inner.startswith('"') or inner.startswith("'")): break
        s=inner
    if s.startswith('[') and s.endswith(']'):
        if not s[1:-1].strip(): return [], True
        for parser in (json.loads, ast.literal_eval):
            try:
                vals=parser(s)
                if isinstance(vals,(tuple,list)): return [atom(x) for x in vals], True
            except (ValueError,SyntaxError,TypeError): pass
        body=s[1:-1].replace('，',',').replace('；',';')
        if ',' not in body and ';' in body: body=body.replace(';',',')
        # Preserve commas and empty slots. Newlines in unquoted packets are
        # formatting whitespace, not new CSV records.
        if ',' in body: body=body.replace('\r',' ').replace('\n',' ')
        else: body=re.sub(r'[\r\n]+',',',body.strip())
        try: vals=next(csv.reader(io.StringIO(body),skipinitialspace=True))
        except (csv.Error,StopIteration): vals=body.split(',')
        return [atom(x) for x in vals], True
    return [atom(v)], False


def to_ns(v):
    if is_missing(v): return None
    try:
        if (isinstance(v,(int,float,np.number)) and not isinstance(v,bool)) or (isinstance(v,str) and re.fullmatch(r'[+-]?\d+(?:\.\d+)?',v.strip()) and (len(v.strip().split('.')[0])>=9 or 20000<=float(v)<=100000)):
            n=float(v)
            if 20000 <= n <= 100000: t=pd.to_datetime(n, unit='D', origin='1899-12-30')
            elif abs(n)>=1e17: t=pd.to_datetime(int(n),unit='ns')
            elif abs(n)>=1e14: t=pd.to_datetime(int(n),unit='us')
            elif abs(n)>=1e11: t=pd.to_datetime(n,unit='ms')
            elif abs(n)>=1e9: t=pd.to_datetime(n,unit='s')
            else: return None
        else: t=pd.Timestamp(v)
        if pd.isna(t): return None
        if t.tzinfo is not None: t=t.tz_localize(None)
        return int(t.value)
    except (ValueError,TypeError,OverflowError): return None


def fmt(v):
    if v is None: return '—'
    if isinstance(v,(float,int,np.number)): return f'{v:.10g}'
    return str(v)


def fmt_time(t):
    if t is None: return '—'
    return pd.Timestamp(int(t),unit='ns').isoformat(sep=' ')


def identify_columns(df):
    df=df.copy(); df.columns=[str(c).strip().lstrip('\ufeff') for c in df.columns]
    if df.columns.duplicated().any(): raise ValueError('存在重复列名，请先修改 Excel 表头。')
    lookup={c.casefold():c for c in df.columns}
    found={k:next((lookup[a.casefold()] for a in aliases if a.casefold() in lookup),None) for k,aliases in COL_ALIASES.items()}
    if not found['vin'] or not found['collect']: raise ValueError('缺少必要表头：车辆VIN码、采集时间。请确认首行是列名。')
    signals=[c for c in df.columns if c not in found.values() and not c.startswith('Unnamed:')]
    if not signals: raise ValueError('未找到信号列。')
    return df,found,signals


def vin_text(v): return '(空VIN)' if is_missing(v) else str(v).strip()


@dataclass
class Signal:
    name: str
    t: np.ndarray
    values: list
    y: np.ndarray
    categories: list | None
    gap: float
    odd: int = 0
    duplicates: int = 0
    packet_starts: np.ndarray = field(default_factory=lambda: np.empty(0,dtype=np.int64))
    missing_slots: np.ndarray = field(default_factory=lambda: np.empty(0,dtype=np.int64))
    def value_at(self,t):
        if t is None or not len(self.t): return None
        i=int(np.searchsorted(self.t,t))
        return self.values[i] if i<len(self.t) and self.t[i]==t else None
    @property
    def text_count(self):
        return int(np.count_nonzero(~np.isfinite(self.y))) if self.categories is None else 0
    def delta(self,a,b):
        va,vb=self.value_at(a),self.value_at(b)
        if va is None or vb is None: return '—'
        if isinstance(va,(int,float)) and isinstance(vb,(int,float)): return fmt(vb-va)
        return '未变化' if va==vb else f'{fmt(va)} → {fmt(vb)}'


def expand_signal(name, times, cells, anchor=0, hold=False, progress=None):
    data={}; packet_starts=set(); missing_slots=set(); odd=dups=0; has_dense=False
    offset=(0,-(PACK-1),-PACK)[anchor]
    for row,(t,cell) in enumerate(zip(times,cells)):
        if progress is not None and row % 512 == 0: progress(row,len(times))
        if t is None: continue
        vals,arr=parse_cell(cell)
        if arr:
            if len(vals)!=PACK: odd+=1
            has_dense=True
        elif hold:
            vals=vals*PACK; has_dense=True
        start=t+offset*NS if arr or hold else t
        if arr or hold:
            packet_starts.add(start)
            # Preserve the actual time position of missing samples; never
            # invent a signal value. A malformed short packet retains its
            # nominal ten-second time slots and is reported as abnormal.
            for i in range(len(vals),PACK): missing_slots.add(start+i*NS)
        for i,v in enumerate(vals):
            ti=start+i*NS
            if v is None:
                if arr or hold: missing_slots.add(ti)
                continue
            if ti in data: dups+=1
            data[ti]=v
    if progress is not None: progress(len(times),len(times))
    times_sorted=sorted(data)
    t=np.array(times_sorted,dtype=np.int64); values=[data[x] for x in times_sorted]
    # Never map physical numeric values to first-occurrence category indices.
    # A single textual status/fault value must not reorder a whole numeric axis.
    if not values or any(isinstance(v,(float,int)) for v in values):
        cats=None
        y=np.fromiter((float(v) if isinstance(v,(float,int)) else np.nan for v in values),dtype=float,count=len(values))
    else:
        cats=sorted(set(values),key=lambda v:(str(v).casefold(),str(v)))
        for order in (('OFF','ON'),('FALSE','TRUE'),('DISABLED','ENABLED')):
            if all(isinstance(v,str) and v.upper() in order for v in cats):
                cats.sort(key=lambda v:order.index(v.upper())); break
        mapping={v:i for i,v in enumerate(cats)}
        y=np.asarray([mapping[v] for v in values],dtype=float)
    return Signal(name,t,values,y,cats,1.5 if has_dense else 15,odd,dups,np.asarray(sorted(packet_starts),dtype=np.int64),np.asarray(sorted(missing_slots.difference(data)),dtype=np.int64))


def plot_arrays(sig,origin):
    x=(sig.t-origin)/NS; y=sig.y
    if len(x)<2: return x,y
    breaks=np.flatnonzero(np.diff(x)>sig.gap)+1
    if not len(breaks): return x,y
    return np.insert(x,breaks,np.nan),np.insert(y,breaks,np.nan)


def choose_font():
    installed={f.name for f in font_manager.fontManager.ttflist}
    for n in ('Microsoft YaHei','Microsoft YaHei UI','PingFang SC','Noto Sans CJK SC','Noto Sans CJK JP','SimHei','WenQuanYi Zen Hei','Arial Unicode MS','Heiti SC'):
        if n in installed:
            matplotlib.rcParams['font.family']=[n,'DejaVu Sans']; break
    matplotlib.rcParams['axes.unicode_minus']=False

def numeric_axis(values):
    """Use complete equal-width tick intervals; never clip outer grid cells."""
    y=np.asarray(values,dtype=float); y=y[np.isfinite(y)]
    if not len(y): return (-1.,1.),[-1.,0.,1.],['-1','0','1']
    lo,hi=float(y.min()),float(y.max())
    if lo>=0 and hi<=1 and np.all((y==0)|(y==1)):
        return (-.5,1.5),[0.,1.],['0','1']
    integral=bool(np.all(y==np.rint(y)))
    span=hi-lo
    pad=(max(1.,abs(lo)*.03) if integral else max(abs(lo)*.03,.000001)) if span==0 else span*.08
    if integral and span>=1: pad=max(.1,pad)
    lower,upper=lo-pad,hi+pad
    if lo>=0 and lower<0: lower=0.
    if upper<=lower: upper=lower+1.
    # MaxNLocator provides nice, uniform ticks including BOTH outer bounds.
    # The former implementation removed those bounds, leaving short end cells.
    locator=MaxNLocator(nbins=4,steps=[1,2,2.5,5,10],integer=integral,min_n_ticks=2)
    ticks=np.asarray(locator.tick_values(lower,upper),dtype=float)
    if lo>=0 and ticks[0]<0 and lower==0: ticks=ticks[ticks>=0]
    ticks=np.unique(ticks[np.isfinite(ticks)])
    if len(ticks)<2 or ticks[0]>lo or ticks[-1]<hi: ticks=np.linspace(lower,upper,3)
    limits=(float(ticks[0]),float(ticks[-1]))
    return limits,list(ticks),axis_labels(ticks)

def manual_axis(low,high):
    """Respect exact user bounds, divide the entire range into equal intervals."""
    ticks=np.linspace(low,high,5)
    return (low,high),list(ticks),axis_labels(ticks)

def axis_labels(ticks):
    ticks=np.asarray(ticks,dtype=float)
    diffs=np.abs(np.diff(ticks)); diffs=diffs[diffs>0]
    step=float(diffs.min()) if len(diffs) else 1.
    decimals=min(14,max(0,int(-math.floor(math.log10(step)))+1)) if step>0 else 0
    labels=[]
    for value in ticks:
        if abs(value)<step*1e-8: value=0.
        if (value and abs(value)<1e-8) or abs(value)>=1e12: text=f'{value:.10g}'
        else:
            text=f'{value:.{decimals}f}'
            if '.' in text: text=text.rstrip('0').rstrip('.')
        labels.append(text)
    if len(set(labels))!=len(labels): labels=[repr(float(v)) for v in ticks]
    return labels

def sample_timeline(signals):
    """Union of real sample timestamps and explicitly missing packet slots."""
    parts=[a for sig in signals for a in (sig.t,sig.missing_slots) if len(a)]
    return np.unique(np.concatenate(parts)) if parts else np.empty(0,dtype=np.int64)

def packet_timeline(signals):
    parts=[sig.packet_starts for sig in signals if len(sig.packet_starts)]
    return np.unique(np.concatenate(parts)) if parts else np.empty(0,dtype=np.int64)

def time_tick_step(span, max_ticks=9):
    """Select whole-second, human-readable tick intervals, never fractions."""
    target=max(1.,span/max(1,max_ticks-1))
    choices=(1,2,5,10,15,20,30,60,120,300,600,900,1200,1800,3600,7200,10800,21600,43200,86400,172800,604800)
    return next((s for s in choices if s>=target),math.ceil(target/86400)*86400)

def nearest_sample(samples,t):
    if not len(samples): return None
    i=int(np.searchsorted(samples,t))
    candidates=samples[max(0,i-1):min(len(samples),i+1)]
    return int(min(candidates,key=lambda v:abs(int(v)-int(t))))

def sample_row(signals,t):
    """The same exact timestamp lookup used by cursor readouts and the data grid."""
    return [fmt_time(t)]+[fmt(sig.value_at(t)) for sig in signals]
