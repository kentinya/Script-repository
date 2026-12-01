# -*- coding: utf-8 -*-
"""ExcelCurve Studio — local vehicle signal analysis, Python 3.10+."""
from __future__ import annotations
import sys
from pathlib import Path
from PySide6.QtCore import Qt, QSignalBlocker, QTimer, QEventLoop
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut, QPalette
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QFrame,QLabel,QPushButton,QComboBox,QLineEdit,QListWidget,QListWidgetItem,QVBoxLayout,QHBoxLayout,QSplitter,QScrollArea,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QFileDialog,QMessageBox,QSizePolicy,QButtonGroup)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, FuncFormatter
from signal_core import *

PALETTES={
 'dark':dict(bg='#10151f',panel='#171e2b',surface='#202a3a',input='#121925',border='#303d50',text='#e4eaf3',muted='#91a0b6',accent='#367bf5',hover='#255ed1',selected='#263b5c',grid='#29384a',chart='#141d2a',a='#ff827b',b='#b39aff',series=['#61a5ff','#49d6aa','#ffc36a','#c0a1ff','#f582ba','#6fd6e7','#d1d86e','#f69980']),
 'light':dict(bg='#f0f3f8',panel='#ffffff',surface='#f3f6fa',input='#f8fafc',border='#dbe3ee',text='#1c293c',muted='#63738b',accent='#2563eb',hover='#1d4ed8',selected='#e4edff',grid='#e3e9f1',chart='#fbfcfe',a='#d13a42',b='#7949c7',series=['#2468d5','#008f75','#b96c13','#8055b8','#c43c82','#087d99','#738216','#b65b42'])}

class Studio(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('ExcelCurve Studio  /  车辆信号分析'); self.resize(1440,900); self.setMinimumSize(1040,680)
        self.theme='dark'; self.path=None; self.df=None; self.signals=[]; self.selected=set(); self.cache={}; self.series=[]; self.axes=[]; self.groups=[]; self.origin=0
        self.snap=np.array([],dtype=np.int64); self.cursors={'A':None,'B':None}; self.lines={'A':[],'B':[]}; self.points={'A':[],'B':[]}; self.drag=None; self.shades=[]; self.active='A'; self.full_range=None
        self._building=True; self.build(); self._building=False; self.apply_theme(); self.placeholder('打开数据文件，开始分析','支持 Excel / CSV，自动展开 10 秒数据包')
        self.shortcut=QShortcut(QKeySequence.StandardKey.Open,self); self.shortcut.activated.connect(self.open_file)
        self.set_status('就绪  ·  数据仅在本地处理')
    @property
    def p(self): return PALETTES[self.theme]
    def label(self,s,kind=''):
        w=QLabel(s); w.setObjectName(kind); return w
    def button(self,s,fn,kind='',check=False):
        w=QPushButton(s); w.setObjectName(kind); w.setCheckable(check); w.clicked.connect(fn); w.setCursor(Qt.CursorShape.PointingHandCursor); return w
    def panel(self):
        w=QFrame(); w.setObjectName('panel'); l=QVBoxLayout(w); l.setContentsMargins(14,14,14,14); l.setSpacing(10); return w,l
    def combo(self,items=()):
        w=QComboBox(); w.addItems(list(items)); w.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed); return w
    def h(self,*widgets):
        l=QHBoxLayout(); l.setSpacing(8)
        for w in widgets: l.addWidget(w)
        return l
    def build(self):
        root=QWidget(); root.setObjectName('workspace'); self.setCentralWidget(root); outer=QVBoxLayout(root); outer.setContentsMargins(18,12,18,8); outer.setSpacing(12)
        top=QHBoxLayout(); brand=QVBoxLayout(); brand.setSpacing(2); brand.addWidget(self.label('ExcelCurve  /  STUDIO','brand')); brand.addWidget(self.label('VEHICLE SIGNAL ANALYTICS   ·   车辆信号分析','eyebrow')); top.addLayout(brand); top.addStretch(); self.file_label=self.label('尚未加载文件','muted'); self.file_label.setMaximumWidth(360); top.addWidget(self.file_label); top.addSpacing(8)
        top.addWidget(self.button('演示数据',self.demo)); top.addWidget(self.button('＋  打开文件',self.open_file,'primary')); self.theme_btn=self.button('切换浅色',self.toggle_theme); top.addWidget(self.theme_btn); outer.addLayout(top)
        split=QSplitter(Qt.Orientation.Horizontal); split.setChildrenCollapsible(False); outer.addWidget(split,1)
        sidebar,sl=self.panel(); sidebar.setMinimumWidth(255); sidebar.setMaximumWidth(360); split.addWidget(sidebar)
        sl.addWidget(self.label('01   数据源','section')); self.sheet=self.combo(); self.vin=self.combo(); self.anchor=self.combo(ANCHORS); self.scalar=self.combo(SCALARS)
        for label,w in [('工作表',self.sheet),('车辆 VIN',self.vin),('时间基准',self.anchor),('标量处理',self.scalar)]: sl.addWidget(self.label(label,'muted')); sl.addWidget(w)
        self.anchor.setToolTip('首样本 T～T+9 秒；末样本 T−9～T；包结束 T−10～T−1 秒'); self.scalar.setToolTip('默认仅采集时刻有值，可选择假设整包恒定。')
        self.sheet.currentIndexChanged.connect(self.load_sheet); self.vin.currentIndexChanged.connect(self.changed_settings); self.anchor.currentIndexChanged.connect(self.changed_settings); self.scalar.currentIndexChanged.connect(self.changed_settings)
        line=QFrame(); line.setObjectName('rule'); line.setFixedHeight(1); sl.addWidget(line); sl.addWidget(self.label('02   信号库','section')); self.search=QLineEdit(); self.search.setPlaceholderText('搜索信号名称…'); self.search.setClearButtonEnabled(True); self.search.textChanged.connect(self.refresh_list); sl.addWidget(self.search)
        self.lst=QListWidget(); self.lst.setAlternatingRowColors(False); self.lst.itemChanged.connect(self.on_check); sl.addWidget(self.lst,1); sl.addLayout(self.h(self.button('全选可见',self.select_visible),self.button('清空',self.clear_selection))); self.count=self.label('已选 0 / 0','muted'); sl.addWidget(self.count); sl.addWidget(self.button('绘制 / 刷新曲线',self.draw,'primary'))
        work=QSplitter(Qt.Orientation.Vertical); work.setChildrenCollapsible(False); split.addWidget(work); split.setStretchFactor(1,1); split.setSizes([280,1120]);
        chart,cl=self.panel(); work.addWidget(chart); chart.setMinimumHeight(260); ch=QHBoxLayout(); ch.addWidget(self.label('03   信号趋势','section')); ch.addStretch(); self.layout=self.combo(['独立子图','数值叠加 + 状态独立']); self.layout.setMaximumWidth(210); self.layout.currentIndexChanged.connect(self.draw); ch.addWidget(self.layout); cl.addLayout(ch)
        tools=QHBoxLayout(); tools.setSpacing(6); self.a_btn=self.button('光标 A',lambda:self.set_active('A'),'cursorA',True); self.b_btn=self.button('光标 B',self.arm_b,'cursorB',True); self.a_btn.setChecked(True); self.group=QButtonGroup(self); self.group.setExclusive(True); self.group.addButton(self.a_btn); self.group.addButton(self.b_btn)
        for w in [self.a_btn,self.b_btn,self.button('＋ B',self.add_b),self.button('清除',self.clear_cursors)]: tools.addWidget(w)
        tools.addStretch(); self.pan_btn=self.button('平移',self.toggle_pan,'',True); self.zoom_btn=self.button('框选',self.toggle_zoom,'',True); tools.addWidget(self.pan_btn); tools.addWidget(self.zoom_btn); tools.addWidget(self.button('全局',self.reset_view)); tools.addWidget(self.button('保存图像',self.save_image)); cl.addLayout(tools)
        self.figure=Figure(figsize=(10,5),dpi=100); self.canvas=FigureCanvasQTAgg(self.figure); self.canvas.setMinimumHeight(200); self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding); self.scroll=QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.Shape.NoFrame); self.scroll.setWidget(self.canvas); cl.addWidget(self.scroll,1)
        self.nav=NavigationToolbar2QT(self.canvas,chart); self.nav.hide()
        for ev,fn in [('button_press_event',self.press),('motion_notify_event',self.motion),('button_release_event',self.release),('scroll_event',self.zoom)]: self.canvas.mpl_connect(ev,fn)
        cl.addWidget(self.label('点击 / 拖动光标  ·  滚轮缩放  ·  平移或框选后再次点击退出工具','muted'))
        comp,co=self.panel(); comp.setMinimumHeight(205); work.addWidget(comp); work.setSizes([610,240]); work.setStretchFactor(0,3); work.setStretchFactor(1,1)
        head=QHBoxLayout(); head.addWidget(self.label('04   光标对比','section')); head.addStretch(); head.addWidget(self.button('复制结果',self.copy_compare)); head.addWidget(self.button('导出 CSV',self.export_compare)); co.addLayout(head)
        metrics=QHBoxLayout(); self.metric_labels={}
        for key,title in [('A','A  /  采样时间'),('B','B  /  采样时间'),('D','Δt  /  B − A')]:
            card=QFrame(); card.setObjectName('metric'); ml=QVBoxLayout(card); ml.setContentsMargins(10,6,10,6); ml.setSpacing(3); ml.addWidget(self.label(title,'muted')); val=self.label('—','metric'+key); self.metric_labels[key]=val; ml.addWidget(val); metrics.addWidget(card,1)
        co.addLayout(metrics); self.table=QTableWidget(0,4); self.table.setHorizontalHeaderLabels(['信号名称','光标 A','光标 B','B − A / 状态变化']); self.table.verticalHeader().hide(); self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.table.setAlternatingRowColors(True); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); self.table.verticalHeader().setDefaultSectionSize(29); co.addWidget(self.table,1)
        self.status=self.label('','muted'); self.status.setWordWrap(True); outer.addWidget(self.status)
    def apply_theme(self):
        p=self.p
        palette=QPalette()
        for role,key in [('Window','panel'),('WindowText','text'),('Base','input'),('AlternateBase','surface'),('Text','text'),('Button','surface'),('ButtonText','text'),('Highlight','accent'),('HighlightedText','text'),('ToolTipBase','panel'),('ToolTipText','text'),('PlaceholderText','muted')]:
            palette.setColor(getattr(QPalette.ColorRole,role),QColor(p[key]))
        QApplication.instance().setPalette(palette)
        self.setStyleSheet(f'''QWidget {{color:{p['text']};font-size:12px;}} QMainWindow,QWidget#workspace {{background:{p['bg']};}} QFrame#panel {{background:{p['panel']};border:1px solid {p['border']};border-radius:11px;}} QLabel {{background:transparent;}} QLabel#brand {{font-size:22px;font-weight:700;}} QLabel#eyebrow {{font-size:10px;font-weight:600;color:{p['muted']};}} QLabel#section {{font-size:14px;font-weight:700;}} QLabel#muted {{color:{p['muted']};font-size:11px;}} QFrame#rule {{background:{p['border']};}} QFrame#metric {{background:{p['surface']};border:1px solid {p['border']};border-radius:8px;}} QLabel#metricA,QLabel#metricB,QLabel#metricD {{font-size:14px;font-weight:700;}} QLabel#metricA {{color:{p['a']};}} QLabel#metricB {{color:{p['b']};}} QPushButton {{background:{p['surface']};border:1px solid {p['border']};border-radius:7px;padding:7px 12px;min-height:17px;font-weight:500;}} QPushButton:hover {{background:{p['selected']};border-color:{p['accent']};}} QPushButton:checked {{background:{p['selected']};border-color:{p['accent']};}} QPushButton#primary {{background:{p['accent']};color:white;border-color:{p['accent']};font-weight:700;}} QPushButton#primary:hover {{background:{p['hover']};}} QPushButton#cursorA {{color:{p['a']};}} QPushButton#cursorA:checked {{border-color:{p['a']};}} QPushButton#cursorB {{color:{p['b']};}} QPushButton#cursorB:checked {{border-color:{p['b']};}} QComboBox,QLineEdit {{background:{p['input']};border:1px solid {p['border']};border-radius:7px;padding:6px 8px;min-height:19px;}} QComboBox::drop-down {{width:22px;border:none;}} QComboBox QAbstractItemView {{background:{p['panel']};color:{p['text']};selection-background-color:{p['selected']};}} QListWidget,QTableWidget {{background:{p['input']};alternate-background-color:{p['surface']};border:1px solid {p['border']};border-radius:7px;gridline-color:{p['border']};outline:none;}} QListWidget::item {{padding:7px 6px;border-radius:4px;}} QListWidget::item:hover,QListWidget::item:selected,QTableWidget::item:selected {{background:{p['selected']};color:{p['text']};}} QHeaderView::section {{background:{p['surface']};color:{p['muted']};border:0;border-bottom:1px solid {p['border']};padding:7px;font-weight:600;}} QScrollArea {{background:{p['chart']};border:none;}} QScrollBar:vertical {{background:transparent;width:9px;}} QScrollBar::handle:vertical {{background:{p['border']};min-height:24px;border-radius:4px;}} QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}} QSplitter::handle {{background:transparent;}} QToolTip {{background:{p['panel']};color:{p['text']};border:1px solid {p['border']};}}''')
        self.theme_btn.setText('切换浅色' if self.theme=='dark' else '切换深色')
    def toggle_theme(self):
        limits=self.axes[0].get_xlim() if self.axes and set(s.name for s in self.series)==self.selected else None; self.theme='light' if self.theme=='dark' else 'dark'; self.apply_theme()
        if self.df is not None: self.draw(limits=limits)
        else: self.placeholder('打开数据文件，开始分析','支持 Excel / CSV，自动展开 10 秒数据包')
    def set_status(self,s): self.status.setText(s)
    def placeholder(self,title,sub=''):
        self.figure.clear(); self.figure.set_facecolor(self.p['chart']); self.canvas.setMinimumHeight(200); ax=self.figure.add_subplot(111); ax.axis('off'); ax.text(.5,.55,title,ha='center',color=self.p['text'],fontsize=16,weight='medium',transform=ax.transAxes); ax.text(.5,.43,sub,ha='center',color=self.p['muted'],fontsize=10,transform=ax.transAxes); self.canvas.draw_idle()
    def open_file(self):
        path,_=QFileDialog.getOpenFileName(self,'打开数据文件','','数据文件 (*.xlsx *.xls *.xlsm *.csv);;所有文件 (*)');
        if path: self.open_path(path)
    def demo(self): self.open_path(str(Path(__file__).with_name('demo.xlsx')))
    def error(self,title,e):
        self.set_status(title+' · '+str(e))
        if '--smoke-test' in sys.argv: raise RuntimeError(title) from e
        QMessageBox.critical(self,title,str(e))
    def open_path(self,path):
        try:
            if Path(path).suffix.lower()=='.csv': sheets=['CSV']
            else:
                with pd.ExcelFile(path) as x: sheets=x.sheet_names
            self.path=path
            with QSignalBlocker(self.sheet): self.sheet.clear(); self.sheet.addItems(sheets)
            self.load_sheet()
        except Exception as e: self.error('打开失败',e)
    def load_sheet(self,*_):
        if not self.path: return
        self.set_status('读取工作表…'); QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        try:
            if Path(self.path).suffix.lower()=='.csv':
                try: df=pd.read_csv(self.path,dtype=object,encoding='utf-8-sig',keep_default_na=False)
                except UnicodeDecodeError: df=pd.read_csv(self.path,dtype=object,encoding='gb18030',keep_default_na=False)
            else: df=pd.read_excel(self.path,sheet_name=self.sheet.currentText(),dtype=object,keep_default_na=False)
            df,cols,signals=identify_columns(df); vins=[vin_text(v) for v in df[cols['vin']]]; times=[to_ns(v) for v in df[cols['collect']]]
            if not vins: raise ValueError('工作表没有数据行。')
            self.df=df; self.signals=signals; self.vins=np.asarray(vins,dtype=object); self.times=np.asarray(times,dtype=object); self.selected=set(signals[:min(4,len(signals))]); self.cache.clear(); self.cursors={'A':None,'B':None}
            with QSignalBlocker(self.vin): self.vin.clear(); self.vin.addItems(sorted(set(vins)))
            self.file_label.setText(Path(self.path).name); self.file_label.setToolTip(self.path); self.search.clear(); self.refresh_list(); self.draw()
        except Exception as e: self.error('读取失败',e)
    def refresh_list(self,*_):
        term=self.search.text().casefold()
        with QSignalBlocker(self.lst):
            self.lst.clear()
            for name in self.signals:
                if term not in name.casefold(): continue
                item=QListWidgetItem(name); item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable); item.setCheckState(Qt.CheckState.Checked if name in self.selected else Qt.CheckState.Unchecked); item.setToolTip(name); self.lst.addItem(item)
        self.update_count()
    def update_count(self): self.count.setText(f'已选 {len(self.selected)} / {len(self.signals)} 个信号')
    def on_check(self,item):
        if item.checkState()==Qt.CheckState.Checked: self.selected.add(item.text())
        else: self.selected.discard(item.text())
        self.update_count()
    def select_visible(self): self.selected.update(self.lst.item(i).text() for i in range(self.lst.count())); self.refresh_list()
    def clear_selection(self): self.selected.clear(); self.refresh_list(); self.draw()
    def changed_settings(self,*_):
        if self._building or self.df is None: return
        self.cache.clear(); self.cursors={'A':None,'B':None}; self.draw()
    def draw(self,*_,limits=None):
        if self.df is None or self._building: return
        self.set_status('正在展开信号并绘制…'); QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents); names=[s for s in self.signals if s in self.selected]; p=self.p
        try:
            mask=self.vins==self.vin.currentText(); times=self.times[mask]; rows=self.df.loc[mask]; anchor=self.anchor.currentIndex(); hold=self.scalar.currentIndex()==1
            self.series=[]
            for name in names:
                if name not in self.cache: self.cache[name]=expand_signal(name,times,rows[name],anchor,hold)
                self.series.append(self.cache[name])
            self.exit_tools(); self.figure.clear(); self.figure.set_facecolor(p['chart']); self.axes=[]; self.groups=[]; self.lines={'A':[],'B':[]}; self.points={'A':[],'B':[]}; self.shades=[]; self.drag=None
            nonempty=[s for s in self.series if len(s.t)]
            if not nonempty:
                self.snap=np.array([],dtype=np.int64); self.cursors={'A':None,'B':None}; self.placeholder('请选择信号' if not names else '当前信号没有有效样本'); self.update_compare(); self.set_status('没有可绘制的有效样本。'); return
            self.snap=np.unique(np.concatenate([s.t for s in nonempty])); self.origin=int(self.snap[0]); self.cursors={k:self.nearest((t-self.origin)/NS) if t is not None else None for k,t in self.cursors.items()}
            numeric=[s for s in self.series if s.categories is None]; self.groups=[[s] for s in self.series] if self.layout.currentIndex()==0 else ([numeric] if numeric else [])+[[s] for s in self.series if s.categories is not None]
            self.canvas.setMinimumHeight(max(260,106*len(self.groups)+55))
            for idx,group in enumerate(self.groups):
                ax=self.figure.add_subplot(len(self.groups),1,idx+1,sharex=self.axes[0] if self.axes else None); self.axes.append(ax); ax.set_facecolor(p['chart']); ax.set_axisbelow(True)
                for sig in group:
                    color=p['series'][names.index(sig.name)%len(p['series'])]; x,y=plot_arrays(sig,self.origin); ax.plot(x,y,color=color,lw=1.6,label=sig.name,drawstyle='steps-post' if sig.categories is not None else 'default',marker='.' if len(sig.t)<600 else None,markersize=3)
                    if sig.categories is not None:
                        step=max(1,math.ceil(len(sig.categories)/8)); inds=list(range(0,len(sig.categories),step)); ax.set_yticks(inds,[fmt(sig.categories[i]) for i in inds]); ax.set_ylim(-.35,max(.65,len(sig.categories)-.65))
                if len(group)==1: ax.set_title(group[0].name,loc='left',fontsize=10,color=p['series'][names.index(group[0].name)%len(p['series'])],pad=5)
                else:
                    leg=ax.legend(loc='upper right',fontsize=8,ncol=min(4,len(group)),facecolor=p['panel'],edgecolor=p['border'],labelcolor=p['text']); leg.set_draggable(True)
                ax.grid(True,color=p['grid'],lw=.65); ax.spines[['top','right']].set_visible(False)
                for side in ['left','bottom']: ax.spines[side].set_color(p['border'])
                ax.tick_params(colors=p['muted'],labelsize=8,length=3)
                if group[0].categories is None: ax.yaxis.set_major_locator(MaxNLocator(nbins=4))
                if idx<len(self.groups)-1: ax.tick_params(labelbottom=False)
            hi=float((int(self.snap[-1])-self.origin)/NS); margin=max(.5,hi*.015); self.full_range=(-margin,hi+margin); self.axes[0].set_xlim(limits or self.full_range); self.axes[-1].xaxis.set_major_locator(MaxNLocator(nbins=7)); self.axes[-1].xaxis.set_major_formatter(FuncFormatter(self.format_axis)); self.figure.subplots_adjust(left=.115,right=.98,top=.94,bottom=min(.16,56/max(260,self.canvas.minimumHeight())),hspace=.42)
            self.nav.update(); self.nav.push_current(); self.update_cursors(); self.update_compare(); self.canvas.draw_idle()
            bad=sum(t is None for t in times); odd=sum(s.odd for s in self.series); dup=sum(s.duplicates for s in self.series); self.set_status(f'{len(rows):,} 数据包  ·  {len(self.snap):,} 时间点  ·  {len(self.series)} 信号  |  无效时间 {bad}  ·  非10项数组 {odd}  ·  重叠样本 {dup}  |  本地分析')
        except Exception as e: self.error('绘图失败',e)
    def format_axis(self,x,pos):
        try: return pd.Timestamp(self.origin+int(round(x*NS)),unit='ns').strftime('%m-%d\n%H:%M:%S')
        except (ValueError,OverflowError): return ''
    def nearest(self,x):
        if not len(self.snap) or x is None: return None
        t=self.origin+int(round(x*NS)); i=int(np.searchsorted(self.snap,t)); candidates=self.snap[max(0,i-1):min(len(self.snap),i+1)]; return int(min(candidates,key=lambda v:abs(int(v)-t)))
    def set_active(self,k):
        self.exit_tools(); self.active=k; (self.a_btn if k=='A' else self.b_btn).setChecked(True)
    def arm_b(self): self.set_active('B')
    def press(self,e):
        if e.inaxes not in self.axes or e.button!=1 or self.nav.mode or e.xdata is None: return
        hits=[]
        for k,t in self.cursors.items():
            if t is not None:
                d=abs(e.inaxes.transData.transform(((t-self.origin)/NS,0))[0]-e.x)
                if d<=7: hits.append((d,k))
        k=min(hits,key=lambda a:(a[0],a[1]!=self.active))[1] if hits and self.cursors[self.active] is not None else self.active
        self.set_active(k); self.drag=k; self.set_cursor(k,e.xdata)
    def motion(self,e):
        if self.drag and e.inaxes in self.axes and e.xdata is not None: self.set_cursor(self.drag,e.xdata)
    def release(self,e): self.drag=None
    def zoom(self,e):
        if e.inaxes not in self.axes or e.xdata is None or self.nav.mode: return
        lo,hi=e.inaxes.get_xlim(); factor=.8 if e.step>0 else 1.25; c=e.xdata
        if (hi-lo)*factor>=.05: e.inaxes.set_xlim(c+(lo-c)*factor,c+(hi-c)*factor); self.canvas.draw_idle()
    def exit_tools(self):
        mode=str(self.nav.mode).lower()
        if 'pan' in mode: self.nav.pan()
        elif 'zoom' in mode: self.nav.zoom()
        self.pan_btn.setChecked(False); self.zoom_btn.setChecked(False)
    def toggle_pan(self):
        enabled=self.pan_btn.isChecked(); self.exit_tools()
        if enabled and self.axes: self.nav.pan(); self.pan_btn.setChecked(True)
    def toggle_zoom(self):
        enabled=self.zoom_btn.isChecked(); self.exit_tools()
        if enabled and self.axes: self.nav.zoom(); self.zoom_btn.setChecked(True)
    def reset_view(self):
        self.exit_tools()
        if self.axes and self.full_range: self.nav.home(); self.axes[0].set_xlim(self.full_range); self.canvas.draw_idle()
    def set_cursor(self,k,x):
        t=self.nearest(x)
        if t is None or self.cursors[k]==t: return
        self.cursors[k]=t; self.update_cursors(); self.update_compare(); self.canvas.draw_idle()
    def add_b(self):
        if not len(self.snap): return
        if self.cursors['A'] is None: self.cursors['A']=int(self.snap[0])
        if self.cursors['B'] is None:
            i=int(np.searchsorted(self.snap,self.cursors['A'])); j=min(i+1,len(self.snap)-1); j=max(0,i-1) if j==i else j; self.cursors['B']=int(self.snap[j])
        self.set_active('B'); self.update_cursors(); self.update_compare(); self.canvas.draw_idle()
    def clear_cursors(self): self.cursors={'A':None,'B':None}; self.set_active('A'); self.drag=None; self.update_cursors(); self.update_compare(); self.canvas.draw_idle()
    def update_cursors(self):
        for k,t in self.cursors.items():
            if t is None:
                for pt,_ in self.points[k]: pt.remove()
                for line,label in self.lines[k]: line.remove(); label.remove()
                self.points[k]=[]; self.lines[k]=[]; continue
            x=(t-self.origin)/NS; color=self.p[k.lower()]
            if not self.lines[k]:
                for ax in self.axes:
                    line=ax.axvline(x,color=color,lw=1.4,ls='--' if k=='B' else '-',zorder=8); label=ax.text(x,.98,k,transform=ax.get_xaxis_transform(),ha='left' if k=='A' else 'right',va='top',color=color,weight='bold',clip_on=True,zorder=9); self.lines[k].append((line,label))
                for ax,group in zip(self.axes,self.groups):
                    for sig in group:
                        pt,=ax.plot([],[],marker='o',ms=5,linestyle='none',mfc=self.p['chart'],mec=color,mew=1.5,zorder=10); self.points[k].append((pt,sig))
            else:
                for line,label in self.lines[k]: line.set_xdata([x,x]); label.set_x(x)
            for pt,sig in self.points[k]:
                i=int(np.searchsorted(sig.t,t)); pt.set_data([x],[sig.y[i]]) if i<len(sig.t) and sig.t[i]==t else pt.set_data([],[])
        for shade in self.shades: shade.remove()
        self.shades=[]; a,b=self.cursors['A'],self.cursors['B']
        if a is not None and b is not None:
            for ax in self.axes: self.shades.append(ax.axvspan((min(a,b)-self.origin)/NS,(max(a,b)-self.origin)/NS,color=self.p['b'],alpha=.07,zorder=0))
    def compare_rows(self):
        a,b=self.cursors['A'],self.cursors['B']; return [[s.name,fmt(s.value_at(a)),fmt(s.value_at(b)),s.delta(a,b)] for s in self.series]
    def update_compare(self):
        a,b=self.cursors['A'],self.cursors['B']; self.metric_labels['A'].setText(fmt_time(a)); self.metric_labels['B'].setText(fmt_time(b)); self.metric_labels['D'].setText(fmt((b-a)/NS)+' s' if a is not None and b is not None else '—'); rows=self.compare_rows(); self.table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,v in enumerate(row):
                item=QTableWidgetItem(v); item.setToolTip(v)
                if j: item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if j in (1,2): item.setForeground(QColor(self.p['a' if j==1 else 'b']))
                self.table.setItem(i,j,item)
    def comparison_csv(self,delimiter=','):
        out=io.StringIO(); w=csv.writer(out,delimiter=delimiter,lineterminator='\n'); a,b=self.cursors['A'],self.cursors['B']; w.writerow(['VIN',self.vin.currentText()]); w.writerow(['光标 A',fmt_time(a)]); w.writerow(['光标 B',fmt_time(b)]); w.writerow(['Δt (B-A) / s',fmt((b-a)/NS) if a is not None and b is not None else '—']); w.writerow(['信号','A','B','B-A / 状态变化']); w.writerows(self.compare_rows()); return out.getvalue()
    def copy_compare(self): QApplication.clipboard().setText(self.comparison_csv('\t')); self.set_status('已复制比较结果。')
    def export_compare(self):
        if not self.series: return
        path,_=QFileDialog.getSaveFileName(self,'导出比较结果','cursor_comparison.csv','CSV (*.csv)')
        if path:
            try: Path(path).write_text(self.comparison_csv(),encoding='utf-8-sig'); self.set_status('已导出 · '+path)
            except OSError as e: self.error('导出失败',e)
    def save_image(self):
        if not self.axes: return
        path,_=QFileDialog.getSaveFileName(self,'保存曲线','signal_curves.png','PNG (*.png);;SVG (*.svg);;PDF (*.pdf)')
        if path:
            try: self.figure.savefig(path,dpi=180,facecolor=self.figure.get_facecolor()); self.set_status('已保存 · '+path)
            except Exception as e: self.error('保存失败',e)

def main():
    choose_font(); app=QApplication(sys.argv); app.setStyle('Fusion'); app.setFont(QFont('Microsoft YaHei UI' if sys.platform=='win32' else 'PingFang SC' if sys.platform=='darwin' else 'Noto Sans CJK SC',10)); window=Studio()
    if '--smoke-test' in sys.argv:
        window.demo()
        assert len(window.snap)==60 and len(window.series)==4
        window.set_cursor('A',0); window.set_cursor('B',5)
        assert window.metric_labels['D'].text()=='5 s'
        assert window.compare_rows()[0][1:]==['30','35','5']
        window.canvas.draw()
        window.toggle_theme(); window.canvas.draw()
        return
    window.show()
    if len(sys.argv)>1: QTimer.singleShot(100,lambda:window.open_path(sys.argv[1]))
    sys.exit(app.exec())
if __name__=='__main__': main()
