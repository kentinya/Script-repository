# -*- coding: utf-8 -*-
"""ExcelCurve Studio — local vehicle signal analysis, Python 3.10+."""
from __future__ import annotations
import sys
import re
import time
from pathlib import Path
from PySide6.QtCore import Qt, QSignalBlocker, QTimer, QEventLoop, QThread, Signal as QtSignal, Slot, QAbstractTableModel, QModelIndex
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut, QPalette
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QFrame,QLabel,QPushButton,QComboBox,QLineEdit,QListWidget,QListWidgetItem,QVBoxLayout,QHBoxLayout,QSplitter,QScrollArea,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QFileDialog,QMessageBox,QSizePolicy,QButtonGroup,QGridLayout,QDialog,QProgressBar,QMenu,QInputDialog,QTableView,QStackedWidget)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, FuncFormatter, Locator, NullLocator
from signal_core import *

PALETTES={
 'dark':dict(bg='#10151f',panel='#171e2b',surface='#202a3a',input='#121925',border='#303d50',text='#e4eaf3',muted='#91a0b6',accent='#367bf5',hover='#255ed1',selected='#263b5c',grid='#29384a',chart='#141d2a',a='#ff827b',b='#b39aff',series=['#61a5ff','#49d6aa','#ffc36a','#c0a1ff','#f582ba','#6fd6e7','#d1d86e','#f69980']),
 'light':dict(bg='#f0f3f8',panel='#ffffff',surface='#f3f6fa',input='#f8fafc',border='#dbe3ee',text='#1c293c',muted='#63738b',accent='#2563eb',hover='#1d4ed8',selected='#e4edff',grid='#e3e9f1',chart='#fbfcfe',a='#d13a42',b='#7949c7',series=['#2468d5','#008f75','#b96c13','#8055b8','#c43c82','#087d99','#738216','#b65b42'])}

class SecondsLocator(Locator):
    """Time-aligned ticks, with every second shown in a ten-second detail."""
    def __init__(self,origin,detail=False,minor=False):
        super().__init__(); self.origin=origin; self.detail=detail; self.minor=minor
    def __call__(self):
        return self.tick_values(*self.axis.get_view_interval())
    def tick_values(self,vmin,vmax):
        lo,hi=sorted((vmin,vmax)); span=hi-lo
        step=1 if span<=10.01 else time_tick_step(span)
        if self.minor:
            if span>60 or step<=1: return []
            step=1
        # Align whole-second timestamps to the recorded sampling phase;
        # longer intervals align to wall-clock boundaries.
        offset=-(int(self.origin//NS)%step) if step>1 else 0
        start=math.ceil((lo-offset)/step)*step+offset
        stop=math.floor((hi-offset)/step)*step+offset
        if stop<start: return []
        return self.raise_if_exceeds(np.arange(start,stop+step*.5,step,dtype=float))

class ExpandedSamples(QAbstractTableModel):
    """Virtual table: no Qt item allocation for the complete recording."""
    def __init__(self,parent=None):
        super().__init__(parent); self.times=np.empty(0,dtype=np.int64); self.series=[]; self.cursors={'A':None,'B':None}
    def set_samples(self,times,series):
        self.beginResetModel(); self.times=times; self.series=list(series); self.cursors={'A':None,'B':None}; self.endResetModel()
    def rowCount(self,parent=QModelIndex()): return 0 if parent.isValid() else len(self.times)
    def columnCount(self,parent=QModelIndex()): return 0 if parent.isValid() else len(self.series)+2
    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if role!=Qt.ItemDataRole.DisplayRole: return None
        if orientation==Qt.Orientation.Vertical: return str(section+1)
        return ['光标','采样时间'][section] if section<2 else self.series[section-2].name
    def row_at(self,t):
        if t is None or not len(self.times): return -1
        i=int(np.searchsorted(self.times,t))
        return i if i<len(self.times) and int(self.times[i])==t else -1
    def set_cursors(self,cursors):
        affected={self.row_at(t) for t in list(self.cursors.values())+list(cursors.values())}
        self.cursors=dict(cursors)
        for i in affected:
            if i>=0: self.dataChanged.emit(self.index(i,0),self.index(i,self.columnCount()-1),[])
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid(): return None
        t=int(self.times[index.row()]); col=index.column()
        keys=' / '.join(k for k,v in self.cursors.items() if v==t)
        if role in (Qt.ItemDataRole.DisplayRole,Qt.ItemDataRole.ToolTipRole):
            if col==0: return keys
            if col==1: return fmt_time(t)
            return fmt(self.series[col-2].value_at(t))
        if role==Qt.ItemDataRole.BackgroundRole and keys:
            dark=QApplication.instance().palette().color(QPalette.ColorRole.Base).lightness()<128
            return QColor(('#4a2932' if keys=='A' else '#382b53' if keys=='B' else '#1c4a44') if dark else ('#ffe7e7' if keys=='A' else '#eee5ff' if keys=='B' else '#d8f6e8'))
        if role==Qt.ItemDataRole.ForegroundRole and keys and col==0:
            dark=QApplication.instance().palette().color(QPalette.ColorRole.Base).lightness()<128
            return QColor(('#ff9a94' if keys=='A' else '#cdbbff' if keys=='B' else '#79e2c7') if dark else ('#a81d28' if keys=='A' else '#6534ad' if keys=='B' else '#007d62'))
        if role==Qt.ItemDataRole.TextAlignmentRole and col!=1: return int(Qt.AlignmentFlag.AlignCenter)
        return None

class TaskThread(QThread):
    progress=QtSignal(str,int,int)
    def __init__(self,task,parent=None):
        super().__init__(parent); self.task=task; self.result=None; self.failure=None
    def run(self):
        try: self.result=self.task(self.progress.emit)
        except Exception as e: self.failure=e

class BusyDialog(QDialog):
    def __init__(self,title,parent):
        super().__init__(parent); self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint,False)
        self.setMinimumWidth(365); self.started=time.monotonic(); self.stage='准备中…'
        layout=QVBoxLayout(self); layout.setContentsMargins(18,16,18,16); layout.setSpacing(10)
        heading=QLabel(title); heading.setStyleSheet('font-size:17px;font-weight:700;'); layout.addWidget(heading)
        self.detail=QLabel(self.stage); self.detail.setWordWrap(True); layout.addWidget(self.detail)
        self.bar=QProgressBar(); self.bar.setRange(0,0); self.bar.setMinimumHeight(15); self.bar.setStyleSheet(f"QProgressBar {{border:1px solid {parent.p['border']};border-radius:5px;text-align:center;}} QProgressBar::chunk {{background:{parent.p['accent']};border-radius:4px;}}")
        layout.addWidget(self.bar); self.elapsed=QLabel('已用时 0 秒'); layout.addWidget(self.elapsed)
        self.timer=QTimer(self); self.timer.timeout.connect(self.update_elapsed); self.timer.start(250)
    @Slot(str,int,int)
    def set_stage(self,stage,done,total):
        self.detail.setText(stage)
        if total>0:
            self.bar.setRange(0,total); self.bar.setValue(min(done,total)); self.bar.setFormat('%v / %m  (%p%)')
        else: self.bar.setRange(0,0)
    def update_elapsed(self):
        self.elapsed.setText(f'已用时 {int(time.monotonic()-self.started)} 秒')
    def reject(self): pass

class SignalList(QListWidget):
    """Click anywhere on a row to toggle, with keyboard selection preserved."""
    def mousePressEvent(self, event):
        item=self.itemAt(event.position().toPoint())
        if item is not None and event.button()==Qt.MouseButton.LeftButton:
            self.setCurrentItem(item)
            item.setCheckState(Qt.CheckState.Unchecked if item.checkState()==Qt.CheckState.Checked else Qt.CheckState.Checked)
            event.accept()
            return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mouseReleaseEvent(event)
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space) and self.currentItem() is not None:
            item=self.currentItem()
            item.setCheckState(Qt.CheckState.Unchecked if item.checkState()==Qt.CheckState.Checked else Qt.CheckState.Checked)
            event.accept()
            return
        super().keyPressEvent(event)

def compact_text(value,limit=20):
    text=str(value)
    return text if len(text)<=limit else text[:limit-1]+'…'

class Studio(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('ExcelCurve Studio 2.7  /  车辆信号分析'); self.resize(1240,760); self.setMinimumSize(800,500)
        self.theme='dark'; self.path=None; self.df=None; self.signals=[]; self.selected=set(); self.cache={}; self.series=[]; self.axes=[]; self.groups=[]; self.origin=0
        self.snap=np.array([],dtype=np.int64); self.packets=np.array([],dtype=np.int64); self.cursors={'A':None,'B':None}; self.lines={'A':[],'B':[]}; self.points={'A':[],'B':[]}; self.drag=None; self.shades=[]; self.active='A'; self.full_range=None
        self.hover_t=None; self.hover_lines=[]; self.readouts=[]; self.sample_marks=[]; self._drawing=False; self._busy=False; self.y_locked=set(); self._building=True; self.build(); self._building=False; self.apply_theme(); self.placeholder('打开数据文件，开始分析','支持 Excel / CSV，自动展开 10 秒数据包')
        self.shortcut=QShortcut(QKeySequence.StandardKey.Open,self); self.shortcut.activated.connect(self.open_file)
        self.shortcuts=[]
        for key,fn in [('Ctrl+F',self.focus_search),('F2',self.toggle_sidebar),('F3',self.toggle_values),('Left',lambda:self.step_cursor(-1)),('Right',lambda:self.step_cursor(1))]:
            shortcut=QShortcut(QKeySequence(key),self); shortcut.activated.connect(fn); self.shortcuts.append(shortcut)
        self.set_status('就绪  ·  数据仅在本地处理')
    @property
    def p(self): return PALETTES[self.theme]
    def label(self,s,kind=''):
        w=QLabel(s); w.setObjectName(kind); return w
    def button(self,s,fn,kind='',check=False):
        w=QPushButton(s); w.setObjectName(kind); w.setCheckable(check); w.clicked.connect(fn); w.setCursor(Qt.CursorShape.PointingHandCursor); return w
    def panel(self):
        w=QFrame(); w.setObjectName('panel'); l=QVBoxLayout(w); l.setContentsMargins(9,8,9,8); l.setSpacing(5); return w,l
    def combo(self,items=()):
        w=QComboBox(); w.addItems(list(items)); w.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon); w.setMinimumContentsLength(8); return w
    def h(self,*widgets):
        l=QHBoxLayout(); l.setSpacing(8)
        for w in widgets: l.addWidget(w)
        return l
    def build(self):
        root=QWidget(); root.setObjectName('workspace'); self.setCentralWidget(root); outer=QVBoxLayout(root); outer.setContentsMargins(8,6,8,4); outer.setSpacing(6)
        top=QHBoxLayout(); brand=QVBoxLayout(); brand.setSpacing(2); brand.addWidget(self.label('ExcelCurve Studio  2.7','brand')); top.addLayout(brand); top.addStretch(); self.file_label=self.label('尚未加载文件','muted'); self.file_label.setMaximumWidth(180); self.file_label.setMinimumWidth(0); self.file_label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred); top.addWidget(self.file_label,1)
        self.sidebar_btn=self.button('信号库',self.toggle_sidebar,'',True); self.sidebar_btn.setChecked(True); self.sidebar_btn.setToolTip('F2：显示或隐藏信号库'); top.addWidget(self.sidebar_btn); top.addWidget(self.button('演示',self.demo)); top.addWidget(self.button('＋  打开文件',self.open_file,'primary')); self.theme_btn=self.button('切换浅色',self.toggle_theme); top.addWidget(self.theme_btn); outer.addLayout(top)
        split=QSplitter(Qt.Orientation.Horizontal); self.split=split; split.setChildrenCollapsible(False); outer.addWidget(split,1)
        sidebar,sl=self.panel(); self.sidebar=sidebar; sidebar.setMinimumWidth(190); sidebar.setMaximumWidth(500); split.addWidget(sidebar)
        source_head=QHBoxLayout(); source_head.addWidget(self.label('数据源','section')); source_head.addStretch(); self.settings_btn=self.button('设置 ▸',self.toggle_settings,'',True); source_head.addWidget(self.settings_btn); sl.addLayout(source_head)
        self.sheet=self.combo(); self.vin=self.combo(); self.anchor=self.combo(ANCHORS); self.scalar=self.combo(SCALARS)
        sl.addLayout(self.h(self.label('VIN','muted'),self.vin))
        self.settings=QWidget(); settings=QGridLayout(self.settings); settings.setContentsMargins(0,0,0,0); settings.setSpacing(4)
        for i,(label,w) in enumerate([('工作表',self.sheet),('时间基准',self.anchor),('标量处理',self.scalar)]):
            settings.addWidget(self.label(label,'muted'),i,0); settings.addWidget(w,i,1)
        settings.setColumnStretch(1,1); sl.addWidget(self.settings); self.settings.hide()
        self.anchor.setToolTip('首样本 T～T+9 秒；末样本 T−9～T；包结束 T−10～T−1 秒'); self.scalar.setToolTip('默认仅采集时刻有值，可选择假设整包恒定。')
        self.sheet.currentIndexChanged.connect(self.load_sheet); self.vin.currentIndexChanged.connect(self.changed_settings); self.anchor.currentIndexChanged.connect(self.changed_settings); self.scalar.currentIndexChanged.connect(self.changed_settings)
        line=QFrame(); line.setObjectName('rule'); line.setFixedHeight(1); sl.addWidget(line)
        sl.addWidget(self.label('信号库','section'))
        self.search=QLineEdit(); self.search.setPlaceholderText('搜索信号 / 多关键词'); self.search.setClearButtonEnabled(True); self.search.textChanged.connect(self.refresh_list); self.search.returnPressed.connect(self.toggle_search_result); sl.addWidget(self.search)
        self.only_selected=self.button('仅看已选',self.refresh_list,'',True); self.auto_btn=self.button('自动绘图',self.auto_changed,'',True); self.auto_btn.setChecked(True); sl.addLayout(self.h(self.only_selected,self.auto_btn))
        self.lst=SignalList(); self.lst.setAlternatingRowColors(False); self.lst.setUniformItemSizes(True); self.lst.setTextElideMode(Qt.TextElideMode.ElideNone); self.lst.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel); self.lst.itemChanged.connect(self.on_check); sl.addWidget(self.lst,1)
        sl.addLayout(self.h(self.button('全选结果',self.select_visible),self.button('清空已选',self.clear_selection)))
        self.count=self.label('已选 0 / 0','muted'); self.count.setWordWrap(True); sl.addWidget(self.count); sl.addWidget(self.button('绘制 / 刷新',self.redraw_selection,'primary'))
        self.redraw_timer=QTimer(self); self.redraw_timer.setSingleShot(True); self.redraw_timer.setInterval(280); self.redraw_timer.timeout.connect(self.redraw_selection)
        work=QSplitter(Qt.Orientation.Vertical); self.work=work; work.setChildrenCollapsible(False); split.addWidget(work); split.setStretchFactor(1,1); split.setSizes([255,985]);
        chart,cl=self.panel(); work.addWidget(chart); chart.setMinimumHeight(180); ch=QHBoxLayout(); ch.addWidget(self.label('信号趋势','section')); ch.addStretch(); self.layout=self.combo(['独立子图','数值叠加 + 状态独立']); self.layout.setMinimumWidth(135); self.layout.setMaximumWidth(178); self.layout.currentIndexChanged.connect(self.layout_changed); ch.addWidget(self.layout); self.values_btn=self.button('数据表',self.toggle_values,'',True); self.values_btn.setToolTip('F3：展开或隐藏逐秒数据和 A/B 比较表'); self.y_btn=self.button('Y 跟随',self.toggle_y_follow,'',True); self.y_btn.setChecked(True); self.y_btn.setToolTip('横轴缩放时，按可见的真实数值自动调整纵轴；右键单条曲线可锁定范围'); ch.addWidget(self.y_btn); ch.addWidget(self.values_btn); cl.addLayout(ch)
        tools=QHBoxLayout(); tools.setSpacing(3); self.a_btn=self.button('光标 A',lambda:self.set_active('A'),'cursorA',True); self.b_btn=self.button('光标 B',self.arm_b,'cursorB',True); self.a_btn.setChecked(True); self.group=QButtonGroup(self); self.group.setExclusive(True); self.group.addButton(self.a_btn); self.group.addButton(self.b_btn)
        for w in [self.a_btn,self.b_btn,self.button('＋ B',self.add_b),self.button('清除',self.clear_cursors)]: tools.addWidget(w)
        tools.addStretch(); self.pan_btn=self.button('平移',self.toggle_pan,'',True); self.zoom_btn=self.button('框选',self.toggle_zoom,'',True); tools.addWidget(self.pan_btn); tools.addWidget(self.zoom_btn); tools.addWidget(self.button('全局',self.reset_view)); tools.addWidget(self.button('导图',self.save_image)); cl.addLayout(tools)
        self.timebar=self.label('A —    B —    Δt —','timebar'); self.timebar.setToolTip('点击曲线固定光标；移动鼠标预览数据'); self.timebar.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred); timing=QHBoxLayout(); timing.setSpacing(3); timing.addWidget(self.timebar,1); prev=self.button('◀ 1点',lambda:self.step_cursor(-1,True)); prev.setToolTip('移动当前光标到上一个实际采样时间槽'); nxt=self.button('1点 ▶',lambda:self.step_cursor(1,True)); nxt.setToolTip('移动当前光标到下一个实际采样时间槽'); detail=self.button('10秒',self.detail_packet); detail.setToolTip('放大当前光标所在的十秒数据包；每秒一格'); locate=self.button('定位',self.goto_time); locate.setToolTip('输入精确采集时间定位光标');
        for w in (prev,nxt,detail,locate): timing.addWidget(w)
        cl.addLayout(timing); self.figure=Figure(figsize=(10,5),dpi=100); self.canvas=FigureCanvasQTAgg(self.figure); self.canvas.setFocusPolicy(Qt.FocusPolicy.StrongFocus); self.canvas.setMinimumHeight(140); self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding); self.scroll=QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.Shape.NoFrame); self.scroll.setWidget(self.canvas); cl.addWidget(self.scroll,1)
        self.nav=NavigationToolbar2QT(self.canvas,chart); self.nav.hide(); self.y_timer=QTimer(self); self.y_timer.setSingleShot(True); self.y_timer.setInterval(160); self.y_timer.timeout.connect(self.refresh_visible_y)
        for ev,fn in [('button_press_event',self.press),('motion_notify_event',self.motion),('button_release_event',self.release),('scroll_event',self.zoom),('figure_leave_event',self.leave_plot),('resize_event',self.on_canvas_resize)]: self.canvas.mpl_connect(ev,fn)
        cl.addWidget(self.label('悬停预览 · 点击锁定 · 滚轮缩放 · 右键设置纵轴 · F2 / F3','muted'))
        comp,co=self.panel(); self.comp=comp; comp.setMinimumHeight(132); work.addWidget(comp); work.setStretchFactor(0,3); work.setStretchFactor(1,1)
        head=QHBoxLayout(); head.addWidget(self.label('数据表','section')); self.sample_btn=self.button('逐秒数据',lambda:self.show_data_tab(0),'',True); self.compare_btn=self.button('A/B 比较',lambda:self.show_data_tab(1),'',True); self.data_group=QButtonGroup(self); self.data_group.addButton(self.sample_btn); self.data_group.addButton(self.compare_btn); self.sample_btn.setChecked(True); head.addWidget(self.sample_btn); head.addWidget(self.compare_btn); head.addStretch(); self.copy_btn=self.button('复制比较',self.copy_compare); head.addWidget(self.copy_btn); self.export_btn=self.button('导出逐秒 CSV',self.export_data_tab); head.addWidget(self.export_btn); co.addLayout(head)
        metrics=QHBoxLayout(); self.metric_labels={}
        for key,title in [('A','A  /  采样时间'),('B','B  /  采样时间'),('D','Δt  /  B − A')]:
            card=QFrame(); card.setObjectName('metric'); ml=QVBoxLayout(card); ml.setContentsMargins(10,6,10,6); ml.setSpacing(3); ml.addWidget(self.label(title,'muted')); val=self.label('—','metric'+key); self.metric_labels[key]=val; ml.addWidget(val); metrics.addWidget(card,1)
        self.metrics_widget=QWidget(); self.metrics_widget.setLayout(metrics); co.addWidget(self.metrics_widget); self.metrics_widget.hide(); self.table=QTableWidget(0,5); self.table.setHorizontalHeaderLabels(['信号名称','光标 A','光标 B','Δ / 状态变化','鼠标预览']); self.table.verticalHeader().hide(); self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.table.setAlternatingRowColors(True); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive); self.table.horizontalHeader().setStretchLastSection(True); self.table.setColumnWidth(0,200); self.table.setColumnWidth(1,85); self.table.setColumnWidth(2,85); self.table.setColumnWidth(3,120); self.table.setColumnWidth(4,92); self.table.verticalHeader().setDefaultSectionSize(26); self.data_stack=QStackedWidget(); self.sample_model=ExpandedSamples(self); self.sample_view=QTableView(); self.sample_view.setModel(self.sample_model); self.sample_view.setAlternatingRowColors(True); self.sample_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.sample_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection); self.sample_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.sample_view.verticalHeader().hide(); self.sample_view.verticalHeader().setDefaultSectionSize(26); self.sample_view.horizontalHeader().setDefaultSectionSize(115); self.sample_view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive); self.sample_view.clicked.connect(self.sample_clicked); self.data_stack.addWidget(self.sample_view); self.data_stack.addWidget(self.table); self.copy_btn.hide(); co.addWidget(self.data_stack,1); self.comp.hide()
        self.status=self.label('','muted'); self.status.setWordWrap(False); self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred); outer.addWidget(self.status)
    def apply_theme(self):
        p=self.p
        palette=QPalette()
        for role,key in [('Window','panel'),('WindowText','text'),('Base','input'),('AlternateBase','surface'),('Text','text'),('Button','surface'),('ButtonText','text'),('Highlight','accent'),('HighlightedText','text'),('ToolTipBase','panel'),('ToolTipText','text'),('PlaceholderText','muted')]:
            palette.setColor(getattr(QPalette.ColorRole,role),QColor(p[key]))
        QApplication.instance().setPalette(palette)
        self.setStyleSheet(f'''QWidget {{color:{p['text']};font-size:12px;}} QMainWindow,QWidget#workspace {{background:{p['bg']};}} QFrame#panel {{background:{p['panel']};border:1px solid {p['border']};border-radius:11px;}} QLabel {{background:transparent;}} QLabel#brand {{font-size:17px;font-weight:700;}} QLabel#eyebrow {{font-size:10px;font-weight:600;color:{p['muted']};}} QLabel#section {{font-size:14px;font-weight:700;}} QLabel#muted {{color:{p['muted']};font-size:11px;}} QFrame#rule {{background:{p['border']};}} QFrame#metric {{background:{p['surface']};border:1px solid {p['border']};border-radius:8px;}} QLabel#metricA,QLabel#metricB,QLabel#metricD {{font-size:14px;font-weight:700;}} QLabel#metricA {{color:{p['a']};}} QLabel#metricB {{color:{p['b']};}} QPushButton {{background:{p['surface']};border:1px solid {p['border']};border-radius:7px;padding:4px 7px;min-height:16px;font-weight:500;}} QPushButton:hover {{background:{p['selected']};border-color:{p['accent']};}} QPushButton:checked {{background:{p['selected']};border-color:{p['accent']};}} QPushButton#primary {{background:{p['accent']};color:white;border-color:{p['accent']};font-weight:700;}} QPushButton#primary:hover {{background:{p['hover']};}} QPushButton#cursorA {{color:{p['a']};}} QPushButton#cursorA:checked {{border-color:{p['a']};}} QPushButton#cursorB {{color:{p['b']};}} QPushButton#cursorB:checked {{border-color:{p['b']};}} QComboBox,QLineEdit {{background:{p['input']};border:1px solid {p['border']};border-radius:7px;padding:3px 6px;min-height:17px;}} QComboBox::drop-down {{width:22px;border:none;}} QComboBox QAbstractItemView {{background:{p['panel']};color:{p['text']};selection-background-color:{p['selected']};}} QListWidget,QTableWidget {{background:{p['input']};alternate-background-color:{p['surface']};border:1px solid {p['border']};border-radius:7px;gridline-color:{p['border']};outline:none;}} QListWidget::item {{padding:4px 5px;border-radius:4px;}} QListWidget::item:hover,QListWidget::item:selected,QTableWidget::item:selected {{background:{p['selected']};color:{p['text']};}} QHeaderView::section {{background:{p['surface']};color:{p['muted']};border:0;border-bottom:1px solid {p['border']};padding:4px;font-weight:600;}} QScrollArea {{background:{p['chart']};border:none;}} QScrollBar:vertical {{background:transparent;width:9px;}} QScrollBar::handle:vertical {{background:{p['border']};min-height:24px;border-radius:4px;}} QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}} QSplitter::handle {{background:transparent;}} QToolTip {{background:{p['panel']};color:{p['text']};border:1px solid {p['border']};}}''')
        self.theme_btn.setText('浅色' if self.theme=='dark' else '深色'); self.timebar.setStyleSheet(f"font-size:13px;font-weight:700;color:{p['text']};"); self.table.setStyleSheet('QTableWidget::item {font-size:14px;}'); self.sample_view.setStyleSheet(f"QTableView {{background:{p['input']};alternate-background-color:{p['surface']};gridline-color:{p['border']};border:1px solid {p['border']};font-size:13px;}} QTableView::item:selected {{background:{p['selected']};color:{p['text']};}}")
    def toggle_settings(self,*_):
        shown=self.settings_btn.isChecked()
        self.settings.setVisible(shown); self.settings_btn.setText('设置 ▾' if shown else '设置 ▸')
    def toggle_sidebar(self,*_):
        shown=self.sidebar.isHidden(); self.sidebar.setVisible(shown); self.sidebar_btn.setChecked(shown)
    def focus_search(self):
        if self.sidebar.isHidden(): self.toggle_sidebar()
        self.search.setFocus(); self.search.selectAll()
    def show_data_tab(self,index):
        self.data_stack.setCurrentIndex(index); self.sample_btn.setChecked(index==0); self.compare_btn.setChecked(index==1)
        self.copy_btn.setVisible(index==1); self.export_btn.setText('导出逐秒 CSV' if index==0 else '导出比较 CSV')
        self.update_compare()
        if index==0: self.follow_sample_cursor()
    def reset_sample_grid(self):
        self.sample_model.set_samples(self.snap,self.series); self.sample_view.setColumnWidth(0,58); self.sample_view.setColumnWidth(1,174)
        for i,sig in enumerate(self.series,2): self.sample_view.setColumnWidth(i,max(105,min(250,len(sig.name)*9+20)))
    def follow_sample_cursor(self):
        if self.comp.isHidden() or self.data_stack.currentIndex()!=0: return
        i=self.sample_model.row_at(self.cursors[self.active])
        if i>=0:
            self.sample_view.selectRow(i); self.sample_view.scrollTo(self.sample_model.index(i,1),QAbstractItemView.ScrollHint.EnsureVisible)
        else: self.sample_view.clearSelection()
    def sample_clicked(self,index):
        if not index.isValid(): return
        self.exit_tools(); t=int(self.sample_model.times[index.row()]); self.set_cursor_ns(self.active,t); self.reveal_cursor(t)
    def export_data_tab(self,*_):
        if self.data_stack.currentIndex()==1: self.export_compare(); return
        if not len(self.snap): return
        path,_=QFileDialog.getSaveFileName(self,'导出逐秒数据','expanded_samples.csv','CSV (*.csv)')
        if not path: return
        times=self.snap; signals=list(self.series); vin=self.vin.currentText()
        def task(progress):
            import os,tempfile
            tmp=None
            try:
                with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8-sig',newline='',delete=False,dir=str(Path(path).resolve().parent)) as f:
                    tmp=f.name; writer=csv.writer(f); writer.writerow(['车辆VIN码','采样时间']+[s.name for s in signals])
                    for i,t in enumerate(times):
                        writer.writerow([vin]+sample_row(signals,int(t)))
                        if (i+1)%512==0 or i+1==len(times): progress('写入逐秒数据…',i+1,len(times))
                os.replace(tmp,path); tmp=None
            finally:
                if tmp is not None: Path(tmp).unlink(missing_ok=True)
        try: self.run_task('导出逐秒数据',task); self.set_status('已导出 · '+path)
        except Exception as e: self.error('导出失败',e)
    def toggle_values(self,*_):
        self.set_values_visible(self.comp.isHidden())
    def set_values_visible(self,shown):
        self.comp.setVisible(shown); self.values_btn.setChecked(shown)
        if shown:
            height=max(330,self.work.height()); self.work.setSizes([int(height*.66),int(height*.34)]); self.update_compare(); self.follow_sample_cursor()
    def layout_changed(self,*_):
        if self._building: return
        if self.layout.currentIndex()==1: self.set_values_visible(True); self.show_data_tab(1)
        self.redraw_selection()
    def auto_changed(self,*_):
        if self.auto_btn.isChecked(): self.schedule_redraw()
        else: self.redraw_timer.stop()
    def schedule_redraw(self):
        if self.df is not None and self.auto_btn.isChecked() and not self._busy: self.redraw_timer.start()
    def redraw_selection(self,*_):
        limits=None
        if self.axes and self.full_range:
            current=self.axes[0].get_xlim()
            if not np.allclose(current,self.full_range,rtol=0,atol=.001): limits=current
        self.draw(limits=limits,limit_origin=self.origin)
    def step_cursor(self,step,force=False):
        if not len(self.snap): return
        if not force and (self.nav.mode or isinstance(QApplication.focusWidget(),(QLineEdit,QComboBox,SignalList,QTableWidget))): return
        if force: self.exit_tools()
        t=self.cursors[self.active]; i=0 if t is None else int(np.searchsorted(self.snap,t))+step
        i=max(0,min(i,len(self.snap)-1)); target=int(self.snap[i]); self.set_cursor_ns(self.active,target); self.reveal_cursor(target)
    def reveal_cursor(self,t):
        if not self.axes: return
        x=(int(t)-self.origin)/NS; lo,hi=self.axes[0].get_xlim()
        if x<lo or x>hi:
            width=max(1.,hi-lo); self.axes[0].set_xlim(x-width*.5,x+width*.5); self.canvas.draw_idle()
    def detail_packet(self,*_):
        if not len(self.snap) or not self.axes: return
        self.exit_tools(); t=self.cursors[self.active]
        if t is None: t=self.cursors['A'] if self.cursors['A'] is not None else int(self.snap[0])
        if len(self.packets):
            i=max(0,int(np.searchsorted(self.packets,t,side='right'))-1); start=int(self.packets[i])
            if not start<=t<start+10*NS:
                start=int(nearest_sample(self.packets,t))
                t=start
        else: start=int(t)
        self.set_cursor_ns(self.active,nearest_sample(self.snap,t))
        x=(start-self.origin)/NS
        self.axes[0].set_xlim(x-.38,x+9.38); self.autoscale_visible(); self.show_data_tab(0); self.set_values_visible(True); self.follow_sample_cursor()
        self.set_status(f'10秒细节 · {fmt_time(start)} 至 {fmt_time(start+9*NS)} · 每格1秒')
        self.canvas.draw_idle()
    def goto_time(self,*_):
        if not len(self.snap): return
        current=self.cursors[self.active]
        text,ok=QInputDialog.getText(self,'精确时间定位','输入采集时间（YYYY-MM-DD HH:MM:SS）',text=fmt_time(current if current is not None else int(self.snap[0])))
        if not ok: return
        t=to_ns(text)
        if t is None: self.error('时间格式无效',ValueError('示例：2026-08-04 18:51:35')); return
        self.exit_tools(); actual=nearest_sample(self.snap,t); self.set_cursor_ns(self.active,actual); self.reveal_cursor(actual)
        self.set_status(f'光标 {self.active}：{fmt_time(actual)}'+('（已吸附至最近采样点）' if actual!=t else ''))
    def toggle_theme(self):
        limits=self.axes[0].get_xlim() if self.axes and set(s.name for s in self.series)==self.selected else None; self.theme='light' if self.theme=='dark' else 'dark'; self.apply_theme()
        if self.df is not None: self.draw(limits=limits)
        else: self.placeholder('打开数据文件，开始分析','支持 Excel / CSV，自动展开 10 秒数据包')
    def set_status(self,s): self.status.setText(s); self.status.setToolTip(s)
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
    def run_task(self,title,task,finish=None):
        if self._busy: raise RuntimeError('正在处理其他任务')
        self._busy=True; self.redraw_timer.stop(); dialog=BusyDialog(title,self)
        worker=TaskThread(task,self); loop=QEventLoop(self)
        worker.progress.connect(dialog.set_stage); worker.finished.connect(loop.quit)
        dialog.show(); QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents); dialog.repaint()
        try:
            worker.start()
            if worker.isRunning(): loop.exec()
            worker.wait()
            if worker.failure is not None: raise worker.failure
            if finish is not None:
                dialog.set_stage('正在绘制曲线…',0,0); QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents); dialog.repaint()
                finish(worker.result)
            return worker.result
        finally:
            dialog.timer.stop(); dialog.hide(); dialog.deleteLater(); worker.deleteLater(); self._busy=False
    def open_path(self,path):
        if self._busy: return
        self.read_dataset(path,None)
    def load_sheet(self,*_):
        if self.path and not self._busy: self.read_dataset(self.path,self.sheet.currentText())
    def read_dataset(self,path,sheet_name):
        anchor=self.anchor.currentIndex(); hold=self.scalar.currentIndex()==1
        self.set_status('正在打开 '+Path(path).name+'…')
        def task(progress):
            progress('正在读取文件结构：'+Path(path).name,0,0)
            if Path(path).suffix.lower()=='.csv':
                sheets=['CSV']; sheet='CSV'; progress('正在读取 CSV 数据…',0,0)
                try: df=pd.read_csv(path,dtype=object,encoding='utf-8-sig',keep_default_na=False)
                except UnicodeDecodeError: df=pd.read_csv(path,dtype=object,encoding='gb18030',keep_default_na=False)
            else:
                with pd.ExcelFile(path) as x:
                    sheets=x.sheet_names; sheet=sheet_name if sheet_name in sheets else sheets[0]
                    progress('正在读取 Excel 工作表：'+sheet+'（读取阶段总量未知）',0,0)
                    df=x.parse(sheet_name=sheet,dtype=object,keep_default_na=False)
            df,cols,signals=identify_columns(df)
            if not len(df): raise ValueError('工作表没有数据行。')
            progress('正在解析 VIN 与采集时间…',0,len(df))
            vins=[]; times=[]
            for i,(v,t) in enumerate(zip(df[cols['vin']],df[cols['collect']])):
                vins.append(vin_text(v)); times.append(to_ns(t))
                if (i+1)%512==0 or i+1==len(df): progress('正在解析 VIN 与采集时间…',i+1,len(df))
            vins=np.asarray(vins,dtype=object); times=np.asarray(times,dtype=object); vin_names=sorted(set(vins)); names=signals[:min(4,len(signals))]
            mask=vins==vin_names[0]; rows=df.loc[mask,names]; selected_times=times[mask]; cache={}
            for i,name in enumerate(names):
                def advance(done,total,i=i,name=name):
                    progress(f'展开信号 {i+1}/{len(names)}：{name}',done,total)
                cache[name]=expand_signal(name,selected_times,rows[name],anchor,hold,progress=advance)
            return (sheets,sheet,df,signals,vins,times,vin_names,names,cache)
        def finish(result):
            sheets,sheet,df,signals,vins,times,vin_names,names,cache=result
            self.path=path
            with QSignalBlocker(self.sheet):
                self.sheet.clear(); self.sheet.addItems(sheets); self.sheet.setCurrentText(sheet)
            if len(sheets)>1 and self.settings.isHidden(): self.settings_btn.setChecked(True); self.toggle_settings()
            self.df=df; self.signals=signals; self.vins=vins; self.times=times; self.selected=set(names); self.cache=cache; self.cursors={'A':None,'B':None}
            with QSignalBlocker(self.vin): self.vin.clear(); self.vin.addItems(vin_names)
            self.file_label.setText(Path(path).name); self.file_label.setToolTip(path); self.only_selected.setChecked(False); self.search.clear(); self.refresh_list(); self.draw(); self.show_data_tab(0); self.set_values_visible(True)
        try: self.run_task('正在加载数据',task,finish)
        except Exception as e:
            # Keep the previous successfully opened file/sheet on a read failure.
            if self.path and hasattr(self,'loaded_sheet'):
                with QSignalBlocker(self.sheet): self.sheet.setCurrentText(self.loaded_sheet)
            self.error('读取失败',e)
        else: self.loaded_sheet=self.sheet.currentText()
    def refresh_list(self,*_):
        terms=[t for t in re.split(r'[\s,，;；]+',self.search.text().casefold().strip()) if t]
        prev=self.lst.currentItem().text() if self.lst.currentItem() else None
        current=None
        with QSignalBlocker(self.lst):
            self.lst.clear()
            for name in self.signals:
                if self.only_selected.isChecked() and name not in self.selected: continue
                if not all(t in name.casefold() for t in terms): continue
                item=QListWidgetItem(name); item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable); item.setCheckState(Qt.CheckState.Checked if name in self.selected else Qt.CheckState.Unchecked); item.setToolTip(name); self.lst.addItem(item)
                if name==prev: current=item
            if current: self.lst.setCurrentItem(current)
            elif self.lst.count(): self.lst.setCurrentRow(0)
        self.update_count()
    def toggle_search_result(self):
        item=self.lst.currentItem()
        if item: item.setCheckState(Qt.CheckState.Unchecked if item.checkState()==Qt.CheckState.Checked else Qt.CheckState.Checked)
    def update_count(self): self.count.setText(f'已选 {len(self.selected)} / {len(self.signals)}  ·  当前显示 {self.lst.count()}')
    def on_check(self,item):
        if item.checkState()==Qt.CheckState.Checked: self.selected.add(item.text())
        else:
            self.selected.discard(item.text())
            if self.only_selected.isChecked(): QTimer.singleShot(0,self.refresh_list)
        self.update_count(); self.schedule_redraw()
    def select_visible(self):
        self.selected.update(self.lst.item(i).text() for i in range(self.lst.count())); self.refresh_list(); self.schedule_redraw()
    def clear_selection(self):
        self.selected.clear(); self.refresh_list(); self.schedule_redraw()
    def changed_settings(self,*_):
        if self._building or self.df is None or self._busy: return
        self.cache.clear(); self.cursors={'A':None,'B':None}; self.draw()
    def draw(self,*_,limits=None,limit_origin=None):
        if self.df is None or self._building or self._drawing: return
        self.redraw_timer.stop(); self.y_timer.stop(); self._drawing=True; self.y_locked.clear()
        self.set_status('正在展开信号并绘制…'); QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents); names=[s for s in self.signals if s in self.selected]; p=self.p
        try:
            mask=self.vins==self.vin.currentText(); times=self.times[mask]; rows=self.df.loc[mask,names]; anchor=self.anchor.currentIndex(); hold=self.scalar.currentIndex()==1
            missing=[name for name in names if name not in self.cache]
            if missing:
                def parse_task(progress):
                    result={}
                    for i,name in enumerate(missing):
                        def advance(done,total,i=i,name=name): progress(f'展开信号 {i+1}/{len(missing)}：{name}',done,total)
                        result[name]=expand_signal(name,times,rows[name],anchor,hold,progress=advance)
                    return result
                self.cache.update(self.run_task('正在处理信号',parse_task))
            self.series=[self.cache[name] for name in names]
            self.exit_tools(); self.figure.clear(); self.figure.set_facecolor(p['chart']); self.axes=[]; self.groups=[]; self.lines={'A':[],'B':[]}; self.points={'A':[],'B':[]}; self.shades=[]; self.drag=None; self.hover_t=None; self.hover_lines=[]; self.readouts=[]; self.sample_marks=[]
            self.snap=sample_timeline(self.series); self.packets=packet_timeline(self.series); self.reset_sample_grid()
            if not len(self.snap):
                self.cursors={'A':None,'B':None}; self.placeholder('请选择信号' if not names else '当前信号没有有效样本'); self.update_compare(); self.set_status('没有可绘制的有效样本。'); return
            self.origin=int(self.snap[0]); self.cursors={k:nearest_sample(self.snap,t) if t is not None else None for k,t in self.cursors.items()}
            if self.cursors['A'] is None and self.cursors['B'] is None: self.cursors['A']=int(self.snap[0]); self.active='A'; self.a_btn.setChecked(True)
            numeric=[s for s in self.series if s.categories is None]; self.groups=[[s] for s in self.series] if self.layout.currentIndex()==0 else ([numeric] if numeric else [])+[[s] for s in self.series if s.categories is not None]
            self.canvas.setMinimumHeight(max(190,155*len(self.groups)+45))
            for idx,group in enumerate(self.groups):
                ax=self.figure.add_subplot(len(self.groups),1,idx+1,sharex=self.axes[0] if self.axes else None); self.axes.append(ax); ax.set_facecolor(p['chart']); ax.set_yscale('linear'); ax.set_axisbelow(True)
                for sig in group:
                    color=p['series'][names.index(sig.name)%len(p['series'])]; x,y=plot_arrays(sig,self.origin); ax.plot(x,y,color=color,lw=1.6,label=sig.name,drawstyle='steps-post' if sig.categories is not None else 'default',marker='.' if len(sig.t)<600 else None,markersize=3)
                    if len(sig.t)>=600:
                        mark,=ax.plot([],[],linestyle='none',marker='o',ms=3,mec=color,mfc=color,zorder=4); self.sample_marks.append((mark,sig))
                    if sig.categories is not None:
                        step=max(1,math.ceil(len(sig.categories)/5)); inds=list(range(0,len(sig.categories),step))
                        ax.set_yticks(inds,[compact_text(fmt(sig.categories[i]),14) for i in inds]); ax.set_ylim(-.5,max(.5,len(sig.categories)-.5)); ax.set_autoscaley_on(False)
                if len(group)==1:
                    name_artist=ax.set_title(group[0].name,loc='left',fontsize=10,color=p['series'][names.index(group[0].name)%len(p['series'])],pad=5,weight='medium'); self.readouts.append((group[0],ax.set_title('',loc='right',fontsize=11,color=p['text'],pad=5,weight='bold'),name_artist))
                else:
                    leg=ax.legend(loc='upper right',fontsize=8,ncol=min(4,len(group)),facecolor=p['panel'],edgecolor=p['border'],labelcolor=p['text']); leg.set_draggable(True)
                ax.grid(True,color=p['grid'],lw=.65); ax.grid(True,axis='x',which='minor',color=p['grid'],lw=.4,alpha=.55); ax.spines[['top','right']].set_visible(False)
                for side in ['left','bottom']: ax.spines[side].set_color(p['border'])
                ax.tick_params(colors=p['muted'],labelsize=9,length=3); hover=ax.axvline(0,color=p['muted'],lw=.9,ls=':',alpha=.75,visible=False,zorder=6); self.hover_lines.append(hover)
                if group[0].categories is None: self.apply_y_range(ax,group)
                ax.tick_params(axis='x',labelbottom=True,labelsize=8)
            hi=float((int(self.snap[-1])-self.origin)/NS); margin=.38 if hi<=10 else max(.5,hi*.015); self.full_range=(-margin,hi+margin);
            if limits is not None and limit_origin is not None:
                shift=(limit_origin-self.origin)/NS; limits=(limits[0]+shift,limits[1]+shift)
            if limits and (limits[1]<self.full_range[0] or limits[0]>self.full_range[1]): limits=None
            self.axes[0].set_xlim(limits or self.full_range); self.axes[-1].xaxis.set_major_locator(SecondsLocator(self.origin)); self.axes[-1].xaxis.set_minor_locator(SecondsLocator(self.origin,minor=True)); self.axes[-1].xaxis.set_major_formatter(FuncFormatter(self.format_axis)); self.adjust_plot_margins()
            for ax in self.axes: ax.callbacks.connect('xlim_changed',self.on_x_range_changed)
            self.update_sample_marks(self.axes[0])
            if self.y_btn.isChecked() and limits is not None:
                for ax,group in zip(self.axes,self.groups): self.apply_y_range(ax,group,True)
                self.adjust_plot_margins()
            self.nav.update(); self.nav.push_current(); self.update_cursors(); self.update_compare(); self.follow_sample_cursor(); self.canvas.draw_idle()
            bad=sum(t is None for t in times); odd=sum(s.odd for s in self.series); dup=sum(s.duplicates for s in self.series); mixed=sum(s.text_count for s in self.series); self.set_status(f'{len(rows):,} 数据包  ·  {len(self.snap):,} 采样时间点  ·  {len(self.packets):,} 展开包  ·  {len(self.series)} 信号  |  无效时间 {bad}  ·  非10项数组 {odd}  ·  重叠样本 {dup}  ·  数值信号中文本点 {mixed}（断线，表格保留）  |  本地分析')
        except Exception as e: self.error('绘图失败',e)
        finally: self._drawing=False
    def apply_y_range(self,ax,group,visible=False):
        if not group or group[0].categories is not None: return
        arrays=[]
        for sig in group:
            y=sig.y
            if visible:
                lo,hi=ax.get_xlim()
                left=int(np.searchsorted(sig.t,self.origin+int(lo*NS),side='left'))
                right=int(np.searchsorted(sig.t,self.origin+int(hi*NS),side='right'))
                y=y[left:right]
            if len(y): arrays.append(y)
        if visible and not arrays: return
        limits,ticks,labels=numeric_axis(np.concatenate(arrays) if arrays else [])
        ax.set_yticks(ticks,labels); ax.set_ylim(*limits); ax.set_autoscaley_on(False)
    def adjust_plot_margins(self):
        if not self.axes: return
        # Reserve real room for absolute-value tick labels and status names.
        width=max(160,self.figure.bbox.width); dpi=self.figure.dpi
        tick_width=max((sum(.64 if ord(c)<128 else 1.05 for c in tick.get_text())*9*dpi/72 for ax in self.axes for tick in ax.get_yticklabels()),default=0)
        left=min(.38,max(.10,(tick_width+20*dpi/100)/width))
        height=max(190,self.canvas.minimumHeight())
        self.figure.subplots_adjust(left=left,right=.98,top=.94,bottom=min(.18,43/height),hspace=.72)
    def on_x_range_changed(self,ax):
        self.update_sample_marks(ax)
        if self.y_btn.isChecked() and not self._drawing: self.y_timer.start()
    def toggle_y_follow(self,*_):
        if self.y_btn.isChecked(): self.autoscale_visible()
        else: self.y_timer.stop(); self.set_status('Y轴跟随已关闭，当前纵轴范围保持不变')
    def refresh_visible_y(self):
        if self._drawing or not self.axes or not self.y_btn.isChecked(): return
        for ax,group in zip(self.axes,self.groups):
            if ax not in self.y_locked: self.apply_y_range(ax,group,True)
        self.adjust_plot_margins(); self.update_readouts(); self.canvas.draw_idle()
    def autoscale_visible(self,*_):
        self.y_locked.clear()
        for ax,group in zip(self.axes,self.groups): self.apply_y_range(ax,group,True)
        self.adjust_plot_margins(); self.update_readouts(); self.canvas.draw_idle()
        if self.axes: self.set_status('纵轴已按当前可见时间范围自适应')
    def y_context(self,e):
        if e.inaxes not in self.axes: return
        ax=e.inaxes; group=self.groups[self.axes.index(ax)]
        if group[0].categories is not None: return
        menu=QMenu(self); visible=menu.addAction('Y轴：适应当前时间范围'); full=menu.addAction('Y轴：适应全部数据'); manual=menu.addAction('Y轴：手动输入范围…')
        from PySide6.QtGui import QCursor
        chosen=menu.exec(QCursor.pos())
        if chosen==visible: self.y_locked.discard(ax); self.apply_y_range(ax,group,True)
        elif chosen==full: self.y_locked.add(ax); self.apply_y_range(ax,group)
        elif chosen==manual:
            lo,hi=ax.get_ylim()
            value,ok=QInputDialog.getText(self,'设置纵轴','输入最小值, 最大值',text=f'{lo:.10g}, {hi:.10g}')
            if not ok: return
            try:
                vals=re.split(r'[,，\s]+',value.strip()); low,high=map(float,vals)
                if not (math.isfinite(low) and math.isfinite(high) and low<high): raise ValueError()
                limits,ticks,labels=manual_axis(low,high)
                ax.set_yticks(ticks,labels); ax.set_ylim(*limits); ax.set_autoscaley_on(False); self.y_locked.add(ax)
            except ValueError:
                self.error('纵轴范围无效',ValueError('请输入两个有限数值，最小值必须小于最大值。')); return
        else: return
        self.adjust_plot_margins(); self.update_readouts(); self.canvas.draw_idle()
    def update_sample_marks(self,ax):
        lo,hi=ax.get_xlim()
        for mark,sig in self.sample_marks:
            if hi-lo>60: mark.set_data([],[]); continue
            left=int(np.searchsorted(sig.t,self.origin+int(lo*NS),side='left')); right=int(np.searchsorted(sig.t,self.origin+int(hi*NS),side='right'))
            if right-left>500: mark.set_data([],[]); continue
            mark.set_data((sig.t[left:right]-self.origin)/NS,sig.y[left:right])
    def format_axis(self,x,pos):
        try:
            t=pd.Timestamp(self.origin+int(round(x*NS)),unit='ns')
            lo,hi=self.axes[0].get_xlim()
            return t.strftime('%H:%M:%S' if hi-lo<=120 else '%m-%d\n%H:%M:%S')
        except (ValueError,OverflowError): return ''
    def nearest(self,x):
        if x is None or not math.isfinite(x): return None
        return nearest_sample(self.snap,self.origin+int(round(x*NS)))
    def set_active(self,k):
        self.exit_tools(); self.active=k; (self.a_btn if k=='A' else self.b_btn).setChecked(True)
    def arm_b(self): self.set_active('B')
    def press(self,e):
        if e.button==3 and not self.nav.mode: self.y_context(e); return
        if e.inaxes not in self.axes or e.button!=1 or self.nav.mode or e.xdata is None: return
        hits=[]
        for k,t in self.cursors.items():
            if t is not None:
                d=abs(e.inaxes.transData.transform(((t-self.origin)/NS,0))[0]-e.x)
                if d<=7: hits.append((d,k))
        k=min(hits,key=lambda a:(a[0],a[1]!=self.active))[1] if hits and self.cursors[self.active] is not None else self.active
        self.canvas.setFocus(); self.set_active(k); self.drag=k; self.set_hover(None); self.set_cursor(k,e.xdata)
    def motion(self,e):
        if self.drag and e.inaxes in self.axes and e.xdata is not None: self.set_cursor(self.drag,e.xdata); return
        if not self.nav.mode and e.inaxes in self.axes and e.xdata is not None: self.set_hover(self.nearest(e.xdata))
        else: self.set_hover(None)
    def leave_plot(self,e): self.set_hover(None)
    def on_canvas_resize(self,e):
        if self.axes and not self._drawing: self.adjust_plot_margins(); self.update_readouts()
    def set_hover(self,t):
        if self.hover_t==t: return
        self.hover_t=t
        for line in self.hover_lines:
            line.set_visible(t is not None)
            if t is not None:
                x=(t-self.origin)/NS; line.set_xdata([x,x])
        self.update_readouts()
        if not self.comp.isHidden() and self.table.rowCount()==len(self.series):
            for i,sig in enumerate(self.series):
                val=fmt(sig.value_at(t)); item=self.table.item(i,4)
                if item is not None: item.setText(val); item.setToolTip(val)
        self.canvas.draw_idle()
    def release(self,e): self.drag=None
    def zoom(self,e):
        if e.inaxes not in self.axes or e.xdata is None or self.nav.mode: return
        lo,hi=e.inaxes.get_xlim(); factor=.8 if e.step>0 else 1.25; c=e.xdata
        if (hi-lo)*factor>=1.: e.inaxes.set_xlim(c+(lo-c)*factor,c+(hi-c)*factor); self.canvas.draw_idle()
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
        if self.axes and self.full_range:
            self.nav.home(); self.axes[0].set_xlim(self.full_range); self.y_timer.stop(); self.y_locked.clear()
            for ax,group in zip(self.axes,self.groups): self.apply_y_range(ax,group)
            self.adjust_plot_margins(); self.canvas.draw_idle()
    def set_cursor(self,k,x): self.set_cursor_ns(k,self.nearest(x))
    def set_cursor_ns(self,k,t):
        if t is None or self.cursors[k]==t: return
        self.cursors[k]=int(t); self.update_cursors(); self.update_compare(); self.follow_sample_cursor(); self.canvas.draw_idle()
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
                i=int(np.searchsorted(sig.t,t)); pt.set_data([x],[sig.y[i]]) if i<len(sig.t) and sig.t[i]==t and np.isfinite(sig.y[i]) else pt.set_data([],[])
        for shade in self.shades: shade.remove()
        self.shades=[]; a,b=self.cursors['A'],self.cursors['B']
        if a is not None and b is not None:
            for ax in self.axes: self.shades.append(ax.axvspan((min(a,b)-self.origin)/NS,(max(a,b)-self.origin)/NS,color=self.p['b'],alpha=.07,zorder=0))
    def update_readouts(self):
        a,b,h=self.cursors['A'],self.cursors['B'],self.hover_t
        def v(sig,t): return compact_text(fmt(sig.value_at(t)),13)
        for sig,artist,name_artist in self.readouts:
            if a is not None and b is not None: label=f'A {v(sig,a)}   B {v(sig,b)}   Δ {compact_text(sig.delta(a,b),15)}'
            elif a is not None: label=f'A {v(sig,a)}'+(f'   预览 {v(sig,h)}' if h is not None else '')
            elif b is not None: label=f'B {v(sig,b)}'+(f'   预览 {v(sig,h)}' if h is not None else '')
            elif h is not None: label=f'预览 {v(sig,h)}'
            else: label='悬停查看数值'
            artist.set_text(label)
            # Reserve enough horizontal space for the actual readout; long names
            # remain available in the signal list and the full comparison table.
            def approx(text,fontsize):
                return sum(.64 if ord(c)<128 else 1.05 for c in text)*fontsize*self.figure.dpi/72
            available=max(80,artist.axes.bbox.width)
            size=11
            if approx(label,size)>available*.85: size=9
            artist.set_fontsize(size)
            remaining=max(0,available-approx(label,size)-12)
            name=sig.name
            while len(name)>1 and approx(name,10)>remaining: name=name[:-1]
            name_artist.set_text(name if name==sig.name else (name+'…' if remaining>18 else ''))
        def tm(t): return '—' if t is None else pd.Timestamp(t,unit='ns').strftime('%H:%M:%S')
        delta=fmt((b-a)/NS)+' s' if a is not None and b is not None else '—'
        self.timebar.setText(f'A {tm(a)}    B {tm(b)}    Δt {delta}'+(f'    预览 {tm(h)}' if h is not None else ''))
        self.timebar.setToolTip(f'A: {fmt_time(a)}\nB: {fmt_time(b)}\n预览: {fmt_time(h)}')
    def compare_rows(self):
        a,b=self.cursors['A'],self.cursors['B']; return [[s.name,fmt(s.value_at(a)),fmt(s.value_at(b)),s.delta(a,b)] for s in self.series]
    def update_compare(self):
        a,b=self.cursors['A'],self.cursors['B']; self.metric_labels['A'].setText(fmt_time(a)); self.metric_labels['B'].setText(fmt_time(b)); self.metric_labels['D'].setText(fmt((b-a)/NS)+' s' if a is not None and b is not None else '—'); self.update_readouts(); self.sample_model.set_cursors(self.cursors)
        rows=self.compare_rows(); self.table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,v in enumerate(row+[fmt(self.series[i].value_at(self.hover_t))]):
                item=QTableWidgetItem(v); item.setToolTip(v)
                if j: item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if j in (1,2):
                    item.setForeground(QColor(self.p['a' if j==1 else 'b'])); font=item.font(); font.setBold(True); item.setFont(font)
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
        assert len(window.snap)==60 and len(window.series)==4 and not window._busy
        assert [x.get_text() for x in window.axes[1].get_yticklabels()]==['OFF','ON']
        assert all(not ax.get_autoscaley_on() for ax in window.axes)
        assert not window.comp.isHidden() and window.sample_model.rowCount()==60
        assert window.cursors['A']==window.origin
        for ax,group in zip(window.axes,window.groups):
            if group[0].categories is None and not np.all(np.isin(group[0].y,[0,1])):
                ticks=ax.get_yticks(); assert np.allclose(np.diff(ticks),np.diff(ticks)[0]); assert np.allclose(ax.get_ylim(),[ticks[0],ticks[-1]])
        assert window.run_task('测试进度',lambda progress: (progress('处理样本',1,1),42)[1])==42
        assert not window._busy
        window.autoscale_visible()
        window.set_cursor('A',0); window.set_cursor('B',5)
        assert window.metric_labels['D'].text()=='5 s'
        assert window.compare_rows()[0][1:]==['30','35','5']
        assert window.sample_model.rowCount()==60
        assert window.sample_model.data(window.sample_model.index(5,2))=='35'
        assert window.sample_model.data(window.sample_model.index(5,0))=='B'
        assert window.sample_model.data(window.sample_model.index(5,1))=='2026-12-01 10:00:05'
        assert window.series[0].y[5]==35 and window.series[0].value_at(window.origin+5*NS)==35
        assert isinstance(window.df.iloc[0]['鼓风机PWM'],str) and not window.df.iloc[0]['鼓风机PWM'].startswith('[')
        assert window.series[0].categories is None and window.series[0].values[:10]==list(range(30,40))
        assert window.series[1].values[:10]==['ON']*10 and window.series[2].categories is None
        assert window.table.item(0,2).text()=='35'
        for sec in range(10):
            window.set_cursor_ns('A',window.origin+sec*NS)
            assert window.table.item(0,1).text()==str(30+sec)
            assert window.sample_model.data(window.sample_model.index(sec,2))==str(30+sec)
            assert window.points['A'][0][0].get_ydata()[0]==30+sec
        window.set_cursor('A',0)
        assert all('[' not in tick.get_text() for ax in window.axes for tick in ax.get_yticklabels())
        window.set_active('A'); window.step_cursor(1,True)
        assert window.cursors['A']==window.origin+NS and window.compare_rows()[0][1]=='31'
        window.step_cursor(-1,True); window.detail_packet()
        assert list(window.axes[-1].xaxis.get_majorticklocs())==list(range(10))
        assert window.axes[-1].get_xticklabels()[5].get_text()=='10:00:05'
        window.reset_view()
        window.resize(1024,600); window.show(); app.processEvents(); window.canvas.draw()
        assert window.width()<=1024 and window.height()<=600
        assert 'A 30' in window.readouts[0][1].get_text() and 'B 35' in window.readouts[0][1].get_text()
        window.set_hover(window.origin+3*NS); assert '预览 10:00:03' in window.timebar.text()
        window.search.setText('鼓风 pwm'); assert window.lst.count()==1
        window.search.setText('车外'); assert window.lst.count()==1
        window.toggle_search_result(); assert '车外温度' in window.selected
        window.redraw_selection(); assert len(window.series)==5
        window.search.clear(); window.only_selected.setChecked(True); window.refresh_list(); assert window.lst.count()==5
        window.set_values_visible(True); assert not window.comp.isHidden() and window.table.rowCount()==5
        window.show_data_tab(0); window.set_active('A'); window.sample_clicked(window.sample_model.index(3,2))
        assert window.cursors['A']==window.origin+3*NS and window.compare_rows()[0][1]=='33'
        window.show_data_tab(1)
        window.set_hover(window.origin+3*NS); assert window.table.item(0,4).text()=='33'
        window.toggle_sidebar(); assert window.sidebar.isHidden()
        window.toggle_sidebar(); window.toggle_theme(); window.canvas.draw()
        return
    screen=app.primaryScreen()
    if screen and (screen.availableGeometry().width()<=1600 or screen.availableGeometry().height()<=950): window.showMaximized()
    else: window.show()
    if len(sys.argv)>1: QTimer.singleShot(100,lambda:window.open_path(sys.argv[1]))
    sys.exit(app.exec())
if __name__=='__main__': main()
