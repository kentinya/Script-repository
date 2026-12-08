#!/usr/bin/env python3
"""CodeCompare Qt: native PySide6 desktop comparison workbench."""
from __future__ import annotations
import sys, os, re, difflib, threading, tempfile, copy, collections, fnmatch
from pathlib import Path
from dataclasses import dataclass
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
import engine as E
from smart_panel import SmartPanel
try:
    from pygments import lex
    from pygments.lexers import get_lexer_for_filename
    from pygments.token import Token
except ImportError:
    lex = None

LIGHT = dict(bg='#f5f7fa', panel='#ffffff', surface='#eef2f6', line='#dce2e9', text='#202b3c', muted='#68778b', accent='#2866d7', select='#dce9ff', red='#af3047', green='#14734d', amber='#93621b', delbg='#ffe9ec', insbg='#e1f4e8', delhi='#ffbdc7', inshi='#a8e1bb', blank='#eef1f5', keyword='#8250b4', string='#16704c', comment='#768495', number='#005cc5')
DARK = dict(bg='#151a23', panel='#1e2530', surface='#252e3b', line='#364254', text='#e4e9f2', muted='#97a6ba', accent='#6c9dff', select='#314b78', red='#f28a99', green='#7cd7a2', amber='#e6bb76', delbg='#412a35', insbg='#203d35', delhi='#753d50', inshi='#376b50', blank='#262e39', keyword='#c8a4f5', string='#90d8ac', comment='#8595a9', number='#8cbaff')
SYMBOL = {'same':'=', 'modified':'M', 'left':'−', 'right':'+', 'conflict':'!', 'error':'!', 'skip':'·', 'folder':'~', 'moved':'↔', 'moved_modified':'~', 'ignored':'≈'}
COL = {'same':'muted','modified':'amber','left':'red','right':'green','conflict':'red','error':'red','skip':'muted','folder':'amber', 'moved':'accent', 'moved_modified':'amber', 'ignored':'muted'}
ROLE = C.Qt.ItemDataRole.UserRole

class DropPath(W.QLineEdit):
    dropped = C.Signal()
    def __init__(self):
        super().__init__(); self.setAcceptDrops(True); self.setClearButtonEnabled(True)
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and e.mimeData().urls()[0].isLocalFile(): e.acceptProposedAction()
        else: super().dragEnterEvent(e)
    def dropEvent(self,e):
        if e.mimeData().hasUrls() and e.mimeData().urls()[0].isLocalFile():
            self.setText(e.mimeData().urls()[0].toLocalFile()); self.dropped.emit(); e.acceptProposedAction()
        else: super().dropEvent(e)

class WorkerSignals(C.QObject):
    done=C.Signal(int,object); failed=C.Signal(int,str); progress=C.Signal(int,int,int)
class Worker(C.QRunnable):
    def __init__(self, token, fn):
        super().__init__(); self.token=token; self.fn=fn; self.signals=WorkerSignals()
    def run(self):
        try: self.signals.done.emit(self.token,self.fn(lambda a,b:self.signals.progress.emit(self.token,a,b)))
        except E.Cancelled: self.signals.failed.emit(self.token,'已取消')
        except Exception as e: self.signals.failed.emit(self.token,str(e))

@dataclass
class Visible:
    row: int
    end: int
    fold: bool=False

class Syntax(G.QSyntaxHighlighter):
    def __init__(self, doc, palette, suffix):
        super().__init__(doc); self.p=palette; self.lexer=None
        if lex:
            try: self.lexer=get_lexer_for_filename('file'+suffix, stripnl=False, ensurenl=False)
            except Exception: pass
    def highlightBlock(self, text):
        if not self.lexer or not text or len(text)>4000: return
        offset=0
        for tok, val in lex(text,self.lexer):
            name=None
            if tok in Token.Comment: name='comment'
            elif tok in Token.Keyword or tok in Token.Name.Builtin: name='keyword'
            elif tok in Token.String: name='string'
            elif tok in Token.Number: name='number'
            if name:
                fmt=G.QTextCharFormat(); fmt.setForeground(G.QColor(self.p[name])); self.setFormat(offset,len(val.encode('utf-16-le'))//2,fmt)
            offset+=len(val.encode('utf-16-le'))//2

class LineArea(W.QWidget):
    def __init__(self, editor): super().__init__(editor); self.editor=editor
    def sizeHint(self): return C.QSize(self.editor.gutter_width,0)
    def paintEvent(self,e):
        ed=self.editor; p=G.QPainter(self); t=ed.owner.p; p.fillRect(self.rect(),G.QColor(t['surface'])); p.setFont(ed.font())
        for n,y,h in ed.blocks():
            if n>=len(ed.owner.visible): break
            v=ed.owner.visible[n]; row=ed.owner.result.rows[v.row]; idx=row.left if ed.side==0 else row.right
            p.setPen(G.QColor(t['muted'])); label='…' if v.fold else str(idx+1) if idx is not None else '·'
            p.drawText(0,int(y),self.width()-6,int(h),C.Qt.AlignmentFlag.AlignRight|C.Qt.AlignmentFlag.AlignVCenter,label)
            if row.kind not in ('equal','ignored') and not v.fold:
                p.fillRect(self.width()-3,int(y),2,max(1,int(h)),G.QColor(t['red' if ed.side==0 else 'green']))
    def mousePressEvent(self,e): self.editor.owner.clicked_row(self.editor.row_at(e.position().y()))

class CodeEditor(W.QPlainTextEdit):
    def __init__(self, owner, side):
        super().__init__(); self.owner=owner; self.side=side; self.setReadOnly(True); self.setLineWrapMode(W.QPlainTextEdit.LineWrapMode.NoWrap); self.setFrameShape(W.QFrame.Shape.NoFrame)
        font=G.QFont('Cascadia Mono',10); font.setStyleHint(G.QFont.StyleHint.Monospace); self.setFont(font); self.setTabStopDistance(G.QFontMetricsF(font).horizontalAdvance(' ')*4)
        self.gutter_width=max(36,G.QFontMetrics(font).horizontalAdvance("00000")+8); self.area=LineArea(self); self.setViewportMargins(self.gutter_width,0,0,0); self.updateRequest.connect(self.on_update); self.highlighter=None
        self.setContextMenuPolicy(C.Qt.ContextMenuPolicy.CustomContextMenu); self.customContextMenuRequested.connect(self.menu)
    def resizeEvent(self,e):
        super().resizeEvent(e); r=self.contentsRect(); self.area.setGeometry(C.QRect(r.left(),r.top(),self.gutter_width,r.height()))
    def update_gutter_width(self):
        self.gutter_width=max(36,G.QFontMetrics(self.font()).horizontalAdvance('00000')+8)
        self.setViewportMargins(self.gutter_width,0,0,0); r=self.contentsRect();self.area.setGeometry(C.QRect(r.left(),r.top(),self.gutter_width,r.height()));self.area.update()
    def wheelEvent(self,e):
        if e.modifiers() & C.Qt.KeyboardModifier.ControlModifier:
            self.owner.zoom(1 if e.angleDelta().y()>0 else -1);e.accept();return
        super().wheelEvent(e)
    def on_update(self,r,dy):
        self.area.update(); self.owner.gutter.update() if hasattr(self.owner,'gutter') else None
    def blocks(self):
        b=self.firstVisibleBlock(); offset=self.contentOffset()
        while b.isValid():
            r=self.blockBoundingGeometry(b).translated(offset); y=r.top(); h=self.blockBoundingRect(b).height()
            if y>self.viewport().height(): break
            yield b.blockNumber(),y,h; b=b.next()
    def row_at(self,y):
        for n,top,h in self.blocks():
            if top<=y<top+h: return n
        return -1
    def mouseDoubleClickEvent(self,e):
        n=self.row_at(e.position().y())
        if 0<=n<len(self.owner.visible) and self.owner.visible[n].fold: self.owner.clicked_row(n); return
        super().mouseDoubleClickEvent(e)
    def mousePressEvent(self,e):
        super().mousePressEvent(e)
        n=self.row_at(e.position().y())
        if 0<=n<len(self.owner.visible) and not self.owner.visible[n].fold: self.owner.clicked_row(n)
    def menu(self,pos):
        m=self.createStandardContextMenu(); m.addSeparator(); m.addAction('复制完整原始文本',lambda:self.owner.copy_full(self.side)); m.addAction('编辑此侧',lambda:self.owner.edit(self.side)); m.addAction('另存为…',lambda:self.owner.save(self.side,True)); m.exec(self.mapToGlobal(pos))

class MergeGutter(W.QWidget):
    def __init__(self,owner): super().__init__(); self.owner=owner; self.setFixedWidth(38); self.setCursor(C.Qt.CursorShape.PointingHandCursor); self.hits=[]; self.setToolTip('点击箭头，将对应差异块应用到目标侧（仅修改内存）')
    def paintEvent(self,e):
        o=self.owner; t=o.p; p=G.QPainter(self); p.fillRect(self.rect(),G.QColor(t['surface'])); self.hits=[]; p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        for n,y,h in o.editors[0].blocks():
            if n>=len(o.visible): break
            v=o.visible[n]; hi=o.hunk_starts.get(v.row)
            if hi is None or v.fold: continue
            for side,x,arrow in [(0,1,'‹'),(1,19,'›')]:
                r=C.QRectF(x,y+1,17,max(14,h-2)); p.setPen(G.QColor(t['line'])); p.setBrush(G.QColor(t['select'] if hi==o.current else t['panel'])); p.drawRoundedRect(r,4,4); p.setPen(G.QColor(t['accent'])); p.drawText(r,C.Qt.AlignmentFlag.AlignCenter,arrow); self.hits.append((r,hi,side))
    def mousePressEvent(self,e):
        for r,i,s in self.hits:
            if r.contains(e.position()): self.owner.merge(s,i); return

class Map(W.QWidget):
    def __init__(self,o): super().__init__(); self.o=o; self.setFixedWidth(14); self.setCursor(C.Qt.CursorShape.PointingHandCursor); self.setToolTip('差异总览：点击跳转')
    def paintEvent(self,e):
        o=self.o; p=G.QPainter(self); t=o.p; p.fillRect(self.rect(),G.QColor(t['surface'])); n=max(1,len(o.result.rows))
        for i,h in enumerate(o.result.hunks):
            y=h.start/n*self.height(); height=max(3,(h.end-h.start)/n*self.height()); col=t['amber'] if h.l1>h.l0 and h.r1>h.r0 else t['red'] if h.l1>h.l0 else t['green']; p.fillRect(C.QRectF(2,y,10,height),G.QColor(col))
            if i==o.current: p.setPen(G.QColor(t['accent'])); p.drawRect(C.QRectF(0,max(0,y-1),13,height+2))
    def mousePressEvent(self,e):
        o=self.o
        if o.result.hunks:
            target=e.position().y()/max(1,self.height())*len(o.result.rows); o.select_hunk(min(range(len(o.result.hunks)),key=lambda i:abs(o.result.hunks[i].start-target)))

class Main(W.QMainWindow):
    def __init__(self):
        super().__init__(); self.settings=C.QSettings('CodeCompare','Qt'); self.dark=self.settings.value('dark',False,type=bool); self.p=DARK if self.dark else LIGHT
        self.docs=None; self.roots=None; self.rows=[]; self.visible=[]; self.result=E.DiffResult([],[],False); self.hunk_starts={}; self.current=-1; self.expanded=set(); self.undo_stack=[]; self.current_rel=None; self.syncing=False; self.loading=False; self.cancellable=False; self.token=0; self.cancel=threading.Event(); self.pool=C.QThreadPool(self); self.pool.setMaxThreadCount(2); self.workers={}; self.callbacks={}; self.demo_temp=None; self.pending_scan=False; self.search_hits=[]; self.search_index=-1
        self.setWindowTitle('CodeCompare Qt · Compact'); self.resize(1100,690); self.setMinimumSize(760,450); self.build(); self.apply_theme(); self.zoom(0); self.restoreGeometry(self.settings.value('compact_geometry',C.QByteArray())); self.fit_screen(); self.update_actions()
    def button(self,text,fn,primary=False,tip=None):
        b=W.QPushButton(text); b.clicked.connect(fn); b.setCursor(C.Qt.CursorShape.PointingHandCursor)
        if primary: b.setObjectName('primary')
        if tip: b.setToolTip(tip)
        return b
    def label(self,text='',name=None):
        l=W.QLabel(text); l.setTextFormat(C.Qt.TextFormat.PlainText)
        if name: l.setObjectName(name)
        return l
    def box(self,parent=None,vertical=False,margins=(0,0,0,0),spacing=8):
        w=W.QWidget(parent); l=W.QVBoxLayout(w) if vertical else W.QHBoxLayout(w); l.setContentsMargins(*margins); l.setSpacing(spacing); return w,l
    def build(self):
        center,root=self.box(vertical=True,spacing=0); self.setCentralWidget(center)
        top,t=self.box(margins=(7,3,7,3),spacing=4); top.setObjectName('top'); title=self.label('CodeCompare','brand'); t.addWidget(title); t.addStretch(); self.mode=W.QComboBox(); self.mode.addItems(['目录比较','文件比较']); self.mode.setCurrentIndex(self.settings.value('mode',0,type=int)); t.addWidget(self.mode); t.addWidget(self.button('示例',self.demo)); t.addWidget(self.button('目录树',self.toggle_sidebar,tip='Ctrl+B')); t.addWidget(self.button('路径栏',self.toggle_paths,tip='Ctrl+L')); t.addWidget(self.button('专注',self.toggle_focus,tip='F11')); self.theme=self.button('深色' if not self.dark else '浅色',self.toggle_theme); t.addWidget(self.theme); root.addWidget(top)
        paths,pl=self.box(vertical=True,margins=(7,3,7,3),spacing=3); self.path_panel=paths; paths.setObjectName('paths'); self.paths=[]
        for side in range(2):
            row,l=self.box(spacing=4); label=self.label('A  基准' if side==0 else 'B  目标','sideLabel'); label.setFixedWidth(42); l.addWidget(label); e=DropPath(); e.setPlaceholderText('粘贴路径、拖入文件/目录，或浏览…'); e.setText(self.settings.value('path'+str(side),'',type=str)); e.returnPressed.connect(self.compare); l.addWidget(e,1); self.paths.append(e); e.dropped.connect(self.detect_mode); l.addWidget(self.button('浏览…',lambda checked=False,s=side:self.browse(s))); pl.addWidget(row)
        row,l=self.box(spacing=5); self.opts=[]
        # Compact: frequently used switches stay visible; less common rules in a menu.
        for txt,checked in [('忽略空白',False),('忽略大小写',False),('忽略换行格式',True),('忽略注释',True),('智能内容',True)]:
            b=W.QCheckBox(txt); b.setChecked(self.settings.value('opt_'+str(len(self.opts)),checked,type=bool)); b.toggled.connect(self.recompare_options); self.opts.append(b)
            if len(self.opts)>3:l.addWidget(b)
            else:b.hide()
        self.fold=W.QCheckBox('折叠相同'); self.fold.setChecked(True); self.fold.toggled.connect(self.refold); l.addWidget(self.fold)
        self.rule_button=W.QToolButton();self.rule_button.setText('更多规则 ▾');self.rule_button.setPopupMode(W.QToolButton.ToolButtonPopupMode.InstantPopup);rules=W.QMenu(self.rule_button)
        for opt in self.opts[:3]:
            a=rules.addAction(opt.text());a.setCheckable(True);a.setChecked(opt.isChecked());a.toggled.connect(opt.setChecked);opt.toggled.connect(a.setChecked)
        rules.addSeparator();rules.addAction('排除规则',self.edit_excludes);self.rule_button.setMenu(rules);l.addWidget(self.rule_button);l.addStretch();self.exclude=self.button('交换',self.swap);l.addWidget(self.exclude);self.scan_button=self.button('比较',self.compare,True,'Ctrl+Enter');l.addWidget(self.scan_button);self.cancel_button=self.button('取消',self.cancel_work);self.cancel_button.hide();l.addWidget(self.cancel_button);root.addWidget(paths); row.setObjectName('paths');root.addWidget(row)
        self.split=W.QSplitter(C.Qt.Orientation.Horizontal); self.split.setChildrenCollapsible(False); root.addWidget(self.split,1)
        side,sl=self.box(vertical=True,margins=(5,4,5,4),spacing=4); self.side_panel=side; side.setObjectName('sidebar'); side.setMinimumWidth(152); head,h=self.box(); h.addWidget(self.label('文件浏览器','section')); h.addStretch(); self.count=self.label('0 文件','muted'); h.addWidget(self.count); sl.addWidget(head)
        self.file_query=W.QLineEdit(); self.file_query.setPlaceholderText('搜索文件、*.c  /  Ctrl+P'); self.file_query.setClearButtonEnabled(True); self.tree_timer=C.QTimer(self); self.tree_timer.setSingleShot(True); self.tree_timer.setInterval(140); self.tree_timer.timeout.connect(self.render_tree); self.file_query.textChanged.connect(lambda _:self.tree_timer.start()); sl.addWidget(self.file_query)
        self.filter=W.QComboBox(); self.filter.addItems(['所有差异','全部文件','内容修改','仅左侧','仅右侧','相同','异常','仅位置变化','规则忽略']); self.filter.currentIndexChanged.connect(self.render_tree); sl.addWidget(self.filter)
        self.tree=W.QTreeWidget(); self.tree.setHeaderLabels(['文件 / 目录','状态']); self.tree.setUniformRowHeights(True); self.tree.setRootIsDecorated(True); self.tree.setIndentation(16); self.tree.setAlternatingRowColors(False); self.tree.header().setSectionResizeMode(0,W.QHeaderView.ResizeMode.Stretch); self.tree.header().resizeSection(1,77); self.tree.currentItemChanged.connect(self.tree_selected); sl.addWidget(self.tree,3)
        sh,l=self.box(); l.addWidget(self.label('位置差异块','section')); l.addStretch(); self.hunk_count=self.label('0','muted'); l.addWidget(self.hunk_count); sl.addWidget(sh); self.hunks=W.QListWidget(); self.hunks.currentRowChanged.connect(lambda i:self.select_hunk(i) if i>=0 else None); sl.addWidget(self.hunks,2); self.split.addWidget(side)
        work,wl=self.box(vertical=True,spacing=0); work.setObjectName('workspace'); self.split.addWidget(work); self.split.setSizes([206,894]); self.split.setStretchFactor(1,1)
        header,hl=self.box(margins=(6,3,6,3),spacing=4); header.setObjectName('workHeader'); self.filename=self.label('未打开比较','section'); self.filename.setMinimumWidth(0); self.filename.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Preferred); hl.addWidget(self.filename,1); self.stats=self.label('','muted'); hl.addWidget(self.stats); self.prev_btn=self.button('↑',lambda:self.navigate(-1),tip='上一差异 Alt+↑'); self.next_btn=self.button('↓',lambda:self.navigate(1),tip='下一差异 Alt+↓'); hl.addWidget(self.prev_btn); hl.addWidget(self.next_btn); self.undo_btn=self.button('撤销',self.undo); hl.addWidget(self.undo_btn); wl.addWidget(header)
        self.findbar,fl=self.box(margins=(5,2,5,2),spacing=3); self.findbar.setObjectName('workHeader'); self.find=W.QLineEdit(); self.find.setPlaceholderText('查找当前文件（双栏）'); self.find.textChanged.connect(self.update_search); self.find.returnPressed.connect(lambda:self.search_next(1)); fl.addWidget(self.find,1); self.find_count=self.label('0','muted'); fl.addWidget(self.find_count); fl.addWidget(self.button('↑',lambda:self.search_next(-1))); fl.addWidget(self.button('↓',lambda:self.search_next(1))); fl.addWidget(self.button('关闭',self.close_find)); wl.addWidget(self.findbar); self.findbar.hide()
        self.views=W.QTabWidget(); wl.addWidget(self.views,1); pos,pvl=self.box(vertical=True,spacing=0); self.views.addTab(pos,'位置比较'); self.smart_panel=SmartPanel(self); self.views.addTab(self.smart_panel,'智能内容');
        self.codehead,self.chl=self.box(spacing=0); self.headers=[]; self.saves=[]; self.edits=[]
        for s in range(2):
            h,l=self.box(margins=(4,2,4,2),spacing=3); h.setObjectName('codeHeader'); name=self.label('A  ·  未选择' if s==0 else 'B  ·  未选择','codeName'); name.setTextInteractionFlags(C.Qt.TextInteractionFlag.TextSelectableByMouse); name.setMinimumWidth(0);name.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Preferred); l.addWidget(name,1); self.headers.append(name); e=self.button('编辑',lambda checked=False,k=s:self.edit(k)); b=self.button('保存',lambda checked=False,k=s:self.save(k)); self.edits.append(e); self.saves.append(b); l.addWidget(e); l.addWidget(b); self.chl.addWidget(h,1)
            if s==0: gap=W.QWidget(); gap.setFixedWidth(38); self.chl.addWidget(gap)
        gap=W.QWidget(); gap.setFixedWidth(14); self.chl.addWidget(gap); pvl.addWidget(self.codehead)
        body,bl=self.box(spacing=0); self.editors=[CodeEditor(self,0),CodeEditor(self,1)]; self.gutter=MergeGutter(self); self.map=Map(self); bl.addWidget(self.editors[0],1); bl.addWidget(self.gutter); bl.addWidget(self.editors[1],1); bl.addWidget(self.map); pvl.addWidget(body,1)
        for s,ed in enumerate(self.editors): ed.verticalScrollBar().valueChanged.connect(lambda v,k=s:self.scroll(k,v)); ed.horizontalScrollBar().valueChanged.connect(lambda v,k=s:self.scroll_h(k,v))
        self.footer=self.label('选择两个目录或文件，点击开始比较。','muted'); self.footer.setContentsMargins(5,2,5,2); self.footer.setMinimumWidth(0); self.footer.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Preferred); wl.addWidget(self.footer)
        self.progress=W.QProgressBar(); self.progress.setFixedWidth(90); self.progress.setTextVisible(False); self.progress.hide(); self.statusBar().addPermanentWidget(self.progress); self.statusBar().showMessage('就绪  ·  文件保存前检查磁盘版本')
        for key,fn in [('F5',self.compare),('Ctrl+Return',self.compare),('Ctrl+P',self.focus_files),('Ctrl+B',self.toggle_sidebar),('Ctrl+L',self.toggle_paths),('F11',self.toggle_focus),('Ctrl++',lambda:self.zoom(1)),('Ctrl+=',lambda:self.zoom(1)),('Ctrl+-',lambda:self.zoom(-1)),('Ctrl+0',lambda:self.zoom(0)),('Ctrl+F',self.open_find),('Alt+Up',lambda:self.navigate(-1)),('Alt+Down',lambda:self.navigate(1)),('F7',lambda:self.next_file(1)),('Shift+F7',lambda:self.next_file(-1)),('Ctrl+Z',self.undo),('Ctrl+S',lambda:self.save(0 if self.editors[0].hasFocus() else 1)),('Esc',self.cancel_work)]:
            a=G.QShortcut(G.QKeySequence(key),self); a.activated.connect(fn)
        self.excludes=self.settings.value('excludes',E.DEFAULT_EXCLUDES,type=str)
        menu=self.menuBar().addMenu('文件'); menu.addAction('开始 / 刷新比较',self.compare); menu.addAction('体验示例',self.demo); menu.addAction('导出当前文件差异…',self.export_diff); menu.addSeparator(); menu.addAction('退出',self.close); view=self.menuBar().addMenu('视图');view.addAction('目录树 Ctrl+B',self.toggle_sidebar);view.addAction('路径栏 Ctrl+L',self.toggle_paths);view.addAction('专注模式 F11',self.toggle_focus);view.addAction('放大代码 Ctrl++',lambda:self.zoom(1));view.addAction('缩小代码 Ctrl+-',lambda:self.zoom(-1));view.addAction('重置字号 Ctrl+0',lambda:self.zoom(0)); edit=self.menuBar().addMenu('比较'); edit.addAction('应用当前块到 A',lambda:self.merge(0)); edit.addAction('应用当前块到 B',lambda:self.merge(1)); edit.addAction('撤销',self.undo); edit.addAction('排除规则',self.edit_excludes)
    def fit_screen(self):
        screen=self.screen() or W.QApplication.primaryScreen()
        if not screen:return
        g=screen.availableGeometry();self.resize(min(self.width(),g.width()),min(self.height(),g.height()))
        if not g.contains(self.frameGeometry().center()):self.move(g.topLeft())
    def toggle_sidebar(self):
        self.side_panel.setVisible(self.side_panel.isHidden())
        if not self.side_panel.isHidden():self.split.setSizes([max(165,min(230,self.width()//5)),self.width()])
    def toggle_paths(self):
        self.path_panel.setVisible(self.path_panel.isHidden())
        if not self.path_panel.isHidden():self.paths[0].setFocus();self.paths[0].selectAll()
    def focus_files(self):
        if self.side_panel.isHidden():self.toggle_sidebar()
        self.file_query.setFocus();self.file_query.selectAll()
    def toggle_focus(self):
        if getattr(self,'focused',False):
            self.focused=False;self.showMaximized() if self.focus_maximized else self.showNormal();self.path_panel.setVisible(self.focus_paths);self.side_panel.setVisible(self.focus_side);self.menuBar().show()
        else:
            self.focused=True;self.focus_maximized=self.isMaximized();self.focus_paths=not self.path_panel.isHidden();self.focus_side=not self.side_panel.isHidden();self.path_panel.hide();self.side_panel.hide();self.menuBar().hide();self.showFullScreen()
    def zoom(self,d):
        eds=self.editors+self.smart_panel.previews
        for ed in eds:
            f=ed.font();size=f.pointSizeF();f.setPointSizeF(10 if d==0 else max(7,min(22,(size if size>0 else 10)+d)));ed.setFont(f)
            ed.setTabStopDistance(G.QFontMetricsF(f).horizontalAdvance(' ')*4)
            if isinstance(ed,CodeEditor):ed.update_gutter_width()
        self.gutter.update()
    def apply_theme(self):
        p=self.p; self.setStyleSheet(re.sub(r'@([a-z]+)@',lambda m:p[m.group(1)],'''QMainWindow,QWidget{background:@bg@;color:@text@} QMenuBar,QMenu,QStatusBar{background:@panel@;color:@text@} #top,#paths,#sidebar,#workHeader,#codeHeader{background:@panel@;border-bottom:1px solid @line@} #brand{font-size:17px;font-weight:700;color:@text@;background:transparent} #eyebrow{font-size:10px;font-weight:600;color:@muted@;background:transparent} #section{font-size:12px;font-weight:600;background:transparent} #sideLabel,#codeName{font-weight:600;background:transparent} #muted{color:@muted@;background:transparent} QToolButton,QPushButton{background:@panel@;border:1px solid @line@;border-radius:5px;padding:3px 6px;min-height:16px} QPushButton:hover{background:@select@;border-color:@accent@} QPushButton:disabled{color:@muted@;background:@surface@;border-color:@line@} QPushButton#primary{background:@accent@;color:white;border-color:@accent@;font-weight:600} QLineEdit,QComboBox{background:@panel@;border:1px solid @line@;border-radius:5px;padding:3px 4px;selection-background-color:@select@} QLineEdit:focus,QComboBox:focus{border:1px solid @accent@} QCheckBox{background:transparent;spacing:5px} QPlainTextEdit{font-family:'Cascadia Mono','Consolas','DejaVu Sans Mono';} QTreeWidget,QListWidget,QPlainTextEdit{background:@panel@;border:1px solid @line@;selection-background-color:@select@;selection-color:@text@} QTreeWidget::item,QListWidget::item{padding:2px 1px;min-height:15px} QTreeWidget::item:selected,QListWidget::item:selected{background:@select@;color:@text@} QHeaderView::section{background:@surface@;padding:3px;border:0;border-bottom:1px solid @line@;color:@muted@} QSplitter::handle{background:@line@;width:3px} QScrollBar:vertical{background:@surface@;width:11px;margin:0} QScrollBar:horizontal{background:@surface@;height:11px;margin:0} QScrollBar::handle{background:@muted@;border-radius:4px;min-height:24px;min-width:24px} QScrollBar::add-line,QScrollBar::sub-line{width:0;height:0} QProgressBar{border:0;background:@surface@;border-radius:3px} QProgressBar::chunk{background:@accent@;border-radius:3px}'''))
        self.render_tree(); self.render_diff()
    def toggle_theme(self): self.dark=not self.dark; self.p=DARK if self.dark else LIGHT; self.theme.setText('浅色' if self.dark else '深色'); self.settings.setValue('dark',self.dark); self.apply_theme()
    def detect_mode(self):
        paths=[Path(p.text().strip()).expanduser() for p in self.paths if p.text().strip()]
        if paths and all(p.is_file() for p in paths):self.mode.setCurrentIndex(1)
        elif paths and all(p.is_dir() for p in paths):self.mode.setCurrentIndex(0)
    def browse(self,s):
        init=self.paths[s].text(); name=W.QFileDialog.getExistingDirectory(self,'选择目录',init) if self.mode.currentIndex()==0 else W.QFileDialog.getOpenFileName(self,'选择文件',init)[0]
        if name: self.paths[s].setText(name)
    def edit_excludes(self):
        x,ok=W.QInputDialog.getText(self,'排除规则','使用分号分隔 glob 模式（文件名或相对路径）',text=self.excludes)
        if ok: self.excludes=x; self.settings.setValue('excludes',x)
    def options(self): return E.Options(*(x.isChecked() for x in self.opts))
    def discard(self):
        if self.docs and any(d.dirty for d in self.docs): return W.QMessageBox.question(self,'未保存修改','当前比较存在未保存修改，确定放弃并继续？')==W.QMessageBox.StandardButton.Yes
        return True
    def invalidate(self): self.cancel.set(); self.token+=1; self.cancel=threading.Event(); return self.token
    def run(self,fn,callback,status,cancellable=False):
        token=self.invalidate(); self.loading=True; self.cancellable=cancellable; self.scan_button.setEnabled(False); self.cancel_button.setVisible(cancellable); self.rule_button.setEnabled(False); self.smart_panel.setEnabled(False);
        for opt in self.opts:opt.setEnabled(False)
        self.progress.show(); self.progress.setRange(0,0); self.statusBar().showMessage(status); self.update_actions(); cancel=self.cancel; worker=Worker(token,lambda progress:fn(progress,cancel)); self.workers[token]=worker
        self.callbacks[token]=callback; worker.signals.done.connect(self.completed,C.Qt.ConnectionType.QueuedConnection); worker.signals.failed.connect(self.failed,C.Qt.ConnectionType.QueuedConnection); worker.signals.progress.connect(self.on_progress,C.Qt.ConnectionType.QueuedConnection); self.pool.start(worker)
    def completed(self,t,r):
        self.workers.pop(t,None); fn=self.callbacks.pop(t,None)
        if t!=self.token:return
        self.finish(); fn(r) if fn else None
    def failed(self,t,msg):
        self.workers.pop(t,None); self.callbacks.pop(t,None)
        if t!=self.token:return
        self.finish(); self.statusBar().showMessage(msg); self.footer.setText(msg); self.current_rel=None if not self.docs else self.current_rel
        if msg!='已取消': W.QMessageBox.warning(self,'比较失败',msg)
    def finish(self):
        self.loading=False; self.cancellable=False; self.scan_button.setEnabled(True); self.cancel_button.hide(); self.rule_button.setEnabled(True); self.smart_panel.setEnabled(True); self.progress.hide()
        for opt in self.opts:opt.setEnabled(True)
        self.update_actions()
    def on_progress(self,t,a,b):
        if t==self.token: self.progress.setRange(0,max(1,b)); self.progress.setValue(a); self.statusBar().showMessage(f'正在比较 {a:,} / {b:,}')
    def cancel_work(self):
        if self.loading and self.cancellable: self.invalidate(); self.finish(); self.statusBar().showMessage('已取消'); self.current_rel=None if not self.docs else self.current_rel
        elif self.findbar.isVisible(): self.close_find()
    def compare(self):
        if self.loading:return
        if not self.discard(): return
        a,b=[Path(p.text().strip()).expanduser() for p in self.paths]
        if not all(p.text().strip() for p in self.paths): W.QMessageBox.information(self,'选择路径','请填写 A 和 B 的路径。'); return
        isdir=self.mode.currentIndex()==0
        if not all(p.is_dir() if isdir else p.is_file() for p in (a,b)): W.QMessageBox.warning(self,'路径无效','请选择两个有效的目录或文件。'); return
        a,b=a.absolute(),b.absolute(); self.roots=(a,b) if isdir else None;
        if not getattr(self,'focused',False):self.side_panel.setVisible(isdir or self.width()>1200)
        self.current_rel=None; self.rows=[]; self.docs=None; self.undo_stack=[]; self.clear_diff(); self.filename.setText('正在比较…'); self.render_tree();
        if not self.demo_temp or not str(a).startswith(self.demo_temp.name):
            self.settings.setValue('path0',str(a)); self.settings.setValue('path1',str(b)); self.settings.setValue('mode',self.mode.currentIndex())
        if isdir:
            patterns=[x.strip() for x in self.excludes.split(';') if x.strip()]; cancel=threading.Event()
            # Capture a dedicated event in run().
            opts=self.options(); self.run(lambda progress,cancel:E.compare_dirs(a,b,patterns,cancel,progress,opts),self.scan_done,'正在扫描目录…',True)
        else: self.load_paths((a,b),a.name+'  ↔  '+b.name)
    def swap(self):
        if self.loading:return
        a,b=[x.text() for x in self.paths]; self.paths[0].setText(b); self.paths[1].setText(a); self.compare()
    def scan_done(self,rows):
        self.rows=rows; self.render_tree(); counts=collections.Counter(r.status for r in rows if not r.folder); self.statusBar().showMessage(f'扫描完成 · 修改 {counts["modified"]+counts["moved_modified"]} · 仅 A {counts["left"]} · 仅 B {counts["right"]} · 位置 {counts["moved"]} · 忽略 {counts["ignored"]} · 相同 {counts["same"]}'); self.footer.setText('选择左侧文件查看代码差异。')
        if self.demo_temp and self.roots and str(self.roots[0]).startswith(self.demo_temp.name):
            it=W.QTreeWidgetItemIterator(self.tree)
            while it.value():
                if it.value().data(0,ROLE)=='src/moved_and_changed.c':self.tree.setCurrentItem(it.value());self.tree.scrollToItem(it.value());return
                it+=1
        self.next_file(1,first=True)
    def render_tree(self,*args):
        if not hasattr(self,'tree'):return
        q=self.file_query.text().strip().casefold(); f=self.filter.currentIndex(); allowed={0:{'modified','left','right','conflict','error','skip','moved','moved_modified','ignored'},1:set(E.STATUS),2:{'modified','moved_modified'},3:{'left'},4:{'right'},5:{'same'},6:{'conflict','error','skip'},7:{'moved'},8:{'ignored'}}[f]; mapping={r.rel:r for r in self.rows}; visible={r.rel for r in self.rows if r.status in allowed and (fnmatch.fnmatchcase(r.rel.casefold(),q) or fnmatch.fnmatchcase(r.rel.rsplit('/',1)[-1].casefold(),q) if any(c in q for c in '*?[') else q in r.rel.casefold()) and (not r.folder or r.status!='same' or f==1)}
        for rel in list(visible):
            parent=rel.rpartition('/')[0]
            while parent: visible.add(parent); parent=parent.rpartition('/')[0]
        # Aggregate folder differences independently from file filters.
        changed=set()
        for r in self.rows:
            if r.status!='same':
                parent=r.rel.rpartition('/')[0]
                while parent: changed.add(parent); parent=parent.rpartition('/')[0]
        self.tree.blockSignals(True); self.tree.clear(); items={}; icon_provider=W.QFileIconProvider(); selected=None
        for rel in sorted(visible,key=lambda x:(x.count('/'),x.casefold(),x)):
            r=mapping.get(rel); parent=rel.rpartition('/')[0]; status=r.status if r else 'folder'; status='folder' if status=='same' and rel in changed and r.folder else status
            it=W.QTreeWidgetItem([rel.rsplit('/',1)[-1],SYMBOL.get(status,'')+' '+E.STATUS.get(status,'')]); it.setData(0,ROLE,rel); it.setToolTip(0,rel+('\n'+r.detail if r and r.detail else '')); it.setForeground(1,G.QBrush(G.QColor(self.p[COL.get(status,'muted')]))); it.setIcon(0,icon_provider.icon(W.QFileIconProvider.IconType.Folder if r and r.folder else W.QFileIconProvider.IconType.File)); (items[parent].addChild(it) if parent in items else self.tree.addTopLevelItem(it)); items[rel]=it
            if rel==self.current_rel:selected=it
        self.tree.expandToDepth(1 if len(items)>1500 else 8)
        if selected:self.tree.setCurrentItem(selected)
        self.tree.blockSignals(False); self.count.setText(f'{sum(not mapping[x].folder for x in visible if x in mapping):,} 文件')
    def tree_selected(self,it,old):
        if not it:return
        if self.loading and self.docs:
            self.tree.blockSignals(True); self.tree.setCurrentItem(old); self.tree.blockSignals(False); return
        rel=it.data(0,ROLE); row=next((x for x in self.rows if x.rel==rel),None)
        if not row or not row.openable or self.current_rel==rel:return
        if not self.discard():
            self.tree.blockSignals(True); self.tree.setCurrentItem(old); self.tree.blockSignals(False); return
        self.current_rel=rel; self.load_paths(tuple(root/rel for root in self.roots),rel)
    def next_file(self,delta,first=False):
        if not self.roots or (self.loading and self.docs):return
        items=[]; it=W.QTreeWidgetItemIterator(self.tree)
        mapping={x.rel:x for x in self.rows}
        while it.value():
            node=it.value(); r=mapping.get(node.data(0,ROLE));
            if r and r.openable and r.status!='same':items.append(node)
            it+=1
        if not items:return
        current=next((i for i,x in enumerate(items) if x.data(0,ROLE)==self.current_rel),-1 if delta>0 else 0); i=0 if first else (current+delta)%len(items); self.tree.setCurrentItem(items[i]); self.tree.scrollToItem(items[i])
    def load_paths(self,paths,label):
        self.docs=None; self.undo_stack=[]; self.expanded=set(); self.clear_diff(); self.filename.setText(label); opts=self.options(); self.run(lambda _,cancel:self.load_pair(paths,opts),self.pair_done,'正在读取并对齐文本…')
    @staticmethod
    def load_pair(paths,opts):
        docs=[E.read_document(p) for p in paths]; return docs,E.compare_documents(docs[0],docs[1],opts)
    def pair_done(self,pair):
        self.docs,self.result=pair; self.current=0 if self.result.hunks else -1; self.render_diff(); self.statusBar().showMessage('比较完成'); self.update_actions(); self.select_hunk(0,activate=False) if self.result.hunks else None; self.views.setCurrentIndex(1 if self.result.smart and self.result.smart.supported else 0); self.filename.setToolTip(self.filename.text());
        if self.result.smart and any(c.name.startswith('Rte_') for c in (self.result.smart.call_pairs or [])):self.smart_panel.filter.setCurrentIndex(5)
        elif self.smart_panel.filter.currentIndex()==5 and not (self.result.smart and self.result.smart.call_pairs):self.smart_panel.filter.setCurrentIndex(0)
        if self.width()<=1200 or self.height()<=800:self.path_panel.hide()
    def clear_diff(self): self.result=E.DiffResult([],[],False); self.current=-1; self.visible=[]; self.render_diff(); self.update_actions()
    def recompare_options(self,*args):
        if not hasattr(self,'opts') or len(self.opts)<5 or not hasattr(self,'views'):return
        for i,o in enumerate(self.opts):self.settings.setValue('opt_'+str(i),o.isChecked())
        if self.loading:return
        if self.roots:
            # Refresh directory classifications with current rules; preserves current file if possible.
            roots=self.roots;opts=self.options();patterns=[x.strip() for x in self.excludes.split(';') if x.strip()]
            def done(rows):
                self.rows=rows;self.render_tree();self.recompare() if self.docs else self.next_file(1,first=True)
            self.run(lambda progress,cancel:E.compare_dirs(*roots,patterns,cancel,progress,opts),done,'正在更新目录比较规则…',True)
        elif self.docs:self.recompare()
    def recompare(self,target=0,view=None):
        if not self.docs:return
        if view is None:view=self.views.currentIndex()
        self.expanded.clear(); docs=copy.deepcopy(self.docs); opts=self.options(); self.result=E.DiffResult([],[],False); self.current=-1; self.render_diff()
        def done(r):
            self.result=r; self.current=min(target,len(r.hunks)-1); self.render_diff(); self.views.setCurrentIndex(1 if view==1 and r.smart else 0); self.update_actions()
        self.run(lambda _,cancel:E.compare_documents(*docs,opts),done,'正在重新对齐…')
    def refold(self,*args): self.expanded.clear(); self.render_diff()
    def visible_rows(self):
        out=[]; rows=self.result.rows; i=0
        while i<len(rows):
            if self.fold.isChecked() and rows[i].kind in ('equal','ignored'):
                j=i+1
                while j<len(rows) and rows[j].kind in ('equal','ignored'):j+=1
                if j-i>9 and (i,j) not in self.expanded:
                    out.extend(Visible(k,k+1) for k in range(i,i+3)); out.append(Visible(i+3,j-3,True)); out.extend(Visible(k,k+1) for k in range(j-3,j)); i=j; continue
            out.append(Visible(i,i+1)); i+=1
        return out
    def render_diff(self):
        if not hasattr(self,'editors'):return
        self.visible=self.visible_rows(); self.hunk_starts={h.start:i for i,h in enumerate(self.result.hunks)}; self.syncing=True
        for s,ed in enumerate(self.editors):
            old=ed.verticalScrollBar().value(); ed.setUpdatesEnabled(False); text=[]
            for v in self.visible:
                r=self.result.rows[v.row]; ix=r.left if s==0 else r.right
                text.append(f'··· {v.end-v.row:,} 行相同 / 已忽略 ···' if v.fold else self.docs[s].lines[ix].body.replace('\u2028','␤').replace('\u2029','¶') if self.docs and ix is not None else '')
            if ed.highlighter:ed.highlighter.setDocument(None); ed.highlighter=None
            ed.setPlainText('\n'.join(text)); suffix=self.docs[s].path.suffix if self.docs and self.docs[s].path else ''; ed.highlighter=Syntax(ed.document(),self.p,suffix); ed.verticalScrollBar().setValue(old); ed.setUpdatesEnabled(True); ed.area.update()
            d=self.docs[s] if self.docs else None; self.headers[s].setText(('A' if s==0 else 'B')+'  ·  '+(d.path.name+(' *' if d.dirty else '') if d and d.path else '未选择')); self.headers[s].setToolTip(str(d.path) if d else '')
        self.syncing=False; self.hunks.blockSignals(True); self.hunks.clear()
        for i,h in enumerate(self.result.hunks):
            typ='修改' if h.l1>h.l0 and h.r1>h.r0 else '删除' if h.l1>h.l0 else '新增'; self.hunks.addItem(f'{i+1:02d}   {typ}    A:{h.l0+1 if h.l1>h.l0 else "—"}  /  B:{h.r0+1 if h.r1>h.r0 else "—"}')
        self.hunks.setCurrentRow(self.current); self.hunks.blockSignals(False); counts=collections.Counter(r.kind for r in self.result.rows); self.hunk_count.setText(str(len(self.result.hunks))); self.stats.setText(self.smart_stats() if self.result.smart else f'+{counts["insert"]} −{counts["delete"]} ~{counts["change"]}'); self.footer.setText(('  |  '.join(f'{"A" if s==0 else "B"}: {d.encoding} · {len(d.lines):,} 行'+(' · 未保存' if d.dirty else '') for s,d in enumerate(self.docs)) if self.docs else '选择两个目录或文件，点击开始比较。')+('  ·  大范围重复内容：保守对齐' if self.result.approximate else '')); self.build_marks(); self.update_search(); self.gutter.update(); self.map.update(); self.smart_panel.refresh(self.result.smart); self.views.setTabEnabled(1,bool(self.result.smart)); self.update_actions()
    def scroll(self,s,v):
        if self.syncing:return
        self.syncing=True; self.editors[1-s].verticalScrollBar().setValue(v); self.syncing=False; self.gutter.update()
    def scroll_h(self,s,v):
        if self.syncing:return
        self.syncing=True; self.editors[1-s].horizontalScrollBar().setValue(v); self.syncing=False
    def clicked_row(self,i):
        if not 0<=i<len(self.visible):return
        v=self.visible[i]
        if v.fold:
            self.expanded.add((v.row-3,v.end+3)); self.render_diff(); return
        k=next((k for k,h in enumerate(self.result.hunks) if h.start<=v.row<h.end),-1)
        if k>=0:self.select_hunk(k,False)
    def select_hunk(self,i,jump=True,activate=True):
        if not 0<=i<len(self.result.hunks):return
        self.current=i; self.hunks.blockSignals(True); self.hunks.setCurrentRow(i); self.hunks.scrollToItem(self.hunks.item(i)); self.hunks.blockSignals(False)
        if activate and jump:self.views.setCurrentIndex(0)
        if jump:
            h=self.result.hunks[i]; n=next((k for k,v in enumerate(self.visible) if v.row==h.start),0)
            self.jump_row(n)
        self.apply_marks(); self.gutter.update(); self.map.update(); self.update_actions()
    def jump_row(self,n):
        for ed in self.editors: ed.verticalScrollBar().setValue(max(0,n-3))
    def navigate(self,d):
        if self.views.currentIndex()==1 and self.smart_panel.entries:
            panel=self.smart_panel;n=len(panel.entries);current=panel.table.currentRow()
            for offset in range(1,n+1):
                k=(current+d*offset)%n
                if panel.entries[k].kind!='equal':panel.table.setCurrentCell(k,0);break
            return
        if self.result.hunks:self.select_hunk((self.current+d)%len(self.result.hunks))
    def make_selection(self,ed,block,start=None,end=None,bg=None,fg=None,full=False,underline=False):
        s=W.QTextEdit.ExtraSelection(); cur=G.QTextCursor(block)
        if start is not None:
            cur.setPosition(block.position()+start); cur.setPosition(block.position()+end,G.QTextCursor.MoveMode.KeepAnchor)
        s.cursor=cur; fmt=G.QTextCharFormat()
        if bg:fmt.setBackground(G.QColor(bg))
        if fg:fmt.setForeground(G.QColor(fg))
        if full:fmt.setProperty(G.QTextFormat.Property.FullWidthSelection,True)
        if underline:fmt.setUnderlineStyle(G.QTextCharFormat.UnderlineStyle.SingleUnderline); fmt.setUnderlineColor(G.QColor(self.p['accent']))
        s.format=fmt; return s
    @staticmethod
    def utf16(s): return len(s.encode('utf-16-le','surrogatepass'))//2
    def build_marks(self):
        self.base_marks=[[],[]]; p=self.p
        if not self.docs:return
        char_budget=3_000_000
        for k,v in enumerate(self.visible):
            row=self.result.rows[v.row]; a,b=[self.editors[s].document().findBlockByNumber(k) for s in range(2)]
            for s,block in enumerate((a,b)):
                ed=self.editors[s]; ix=row.left if s==0 else row.right; col=None
                if v.fold:col='surface'
                elif row.kind not in ('equal','ignored'):col='blank' if ix is None else 'delbg' if s==0 else 'insbg'
                if col:self.base_marks[s].append(self.make_selection(ed,block,bg=p[col],full=True,fg=p['muted'] if v.fold else None))
            if row.kind=='change' and not v.fold and row.left is not None and row.right is not None:
                x=self.docs[0].lines[row.left].body; y=self.docs[1].lines[row.right].body
                if x!=y and len(x)*len(y)<=min(250_000,char_budget) and max(len(x),len(y))<=4000:
                    char_budget-=len(x)*len(y)
                    for tag,i,j,u,w in difflib.SequenceMatcher(None,x,y,autojunk=False).get_opcodes():
                        if tag=='equal':continue
                        for s,block,text,start,end in [(0,a,x,i,j),(1,b,y,u,w)]:
                            if start!=end:self.base_marks[s].append(self.make_selection(self.editors[s],block,self.utf16(text[:start]),self.utf16(text[:end]),bg=p['delhi' if s==0 else 'inshi']))
    def apply_marks(self):
        if not hasattr(self,'base_marks'):return
        marks=[list(x) for x in self.base_marks]
        if 0<=self.current<len(self.result.hunks):
            h=self.result.hunks[self.current]
            for k,v in enumerate(self.visible):
                if h.start<=v.row<h.end and not v.fold:
                    for s,ed in enumerate(self.editors):
                        block=ed.document().findBlockByNumber(k); length=max(0,block.length()-1)
                        if length:marks[s].append(self.make_selection(ed,block,0,length,underline=True))
        for i,(s,k,start,end) in enumerate(self.search_hits):
            ed=self.editors[s]; block=ed.document().findBlockByNumber(k)
            if block.isValid():marks[s].append(self.make_selection(ed,block,start,end,bg='#e5b651' if i==self.search_index else '#ffe59a',fg='#212121'))
        for s,ed in enumerate(self.editors): ed.setExtraSelections(marks[s])
    def open_find(self):
        if self.views.currentIndex()==1 and self.result.smart and self.result.smart.call_pairs:
            self.smart_panel.search.setFocus();self.smart_panel.search.selectAll();return
        self.views.setCurrentIndex(0); self.findbar.show(); self.fold.setChecked(False); self.find.setFocus(); self.find.selectAll()
    def close_find(self): self.find.clear(); self.findbar.hide(); self.editors[0].setFocus()
    def update_search(self,*args):
        if not hasattr(self,'editors'):return
        self.search_hits=[]; self.search_index=-1; q=self.find.text()
        if q:
            pat=re.compile(re.escape(q),re.IGNORECASE)
            for k,v in enumerate(self.visible):
                if v.fold:continue
                for s,ed in enumerate(self.editors):
                    block=ed.document().findBlockByNumber(k); text=block.text()
                    for m in pat.finditer(text):
                        self.search_hits.append((s,k,self.utf16(text[:m.start()]),self.utf16(text[:m.end()])))
                        if len(self.search_hits)>=5000:break
                    if len(self.search_hits)>=5000:break
                if len(self.search_hits)>=5000:break
        self.find_count.setText(f'{len(self.search_hits)}'+('+' if len(self.search_hits)>=5000 else '')+' 处'); self.apply_marks()
    def search_next(self,d):
        if not self.search_hits:return
        self.search_index=(self.search_index+d)%len(self.search_hits) if self.search_index>=0 else (0 if d>0 else len(self.search_hits)-1); s,k,_,_=self.search_hits[self.search_index]; self.jump_row(k); self.apply_marks(); self.find_count.setText(f'{self.search_index+1} / {len(self.search_hits)}')
    def update_actions(self):
        enabled=bool(self.docs) and not self.loading; h=enabled and bool(self.result.hunks)
        self.prev_btn.setEnabled(h); self.next_btn.setEnabled(h); self.undo_btn.setEnabled(enabled and bool(self.undo_stack))
        for s in range(2):self.edits[s].setEnabled(enabled); self.saves[s].setEnabled(enabled and self.docs[s].dirty)
    def snapshot(self):
        self.undo_stack.append(copy.deepcopy(self.docs)); self.undo_stack=self.undo_stack[-30:]
    def merge(self,s,i=None):
        if self.loading or not self.docs:return
        self.views.setCurrentIndex(0); i=self.current if i is None else i
        if not 0<=i<len(self.result.hunks):return
        h=self.result.hunks[i]; ranges=[(h.l0,h.l1),(h.r0,h.r1)]; dest,src=self.docs[s],self.docs[1-s]; self.snapshot(); dest.lines=E.merged_lines(dest.lines,src.lines,ranges[s],ranges[1-s],dest.eol,preserve_source=not self.options().eol); dest.dirty=True; self.recompare(i)
    def smart_stats(self):
        report=self.result.smart
        pending=sum(c.kind=='ambiguous' for c in report.changes)
        return f'内容 {report.changed-pending} · 移动 {report.moved+report.moved_changed}'+(f' · 待确认 {pending}' if pending else '')
    def apply_smart(self,change,s,result):
        if self.loading or not self.docs or not self.result.smart or change not in self.result.smart.changes or change.kind not in ('change','move_change') or not change.merge_safe or not change.left or not change.right or not result.hunks:return
        if W.QMessageBox.question(self,'应用内容差异',f'将 {change.name} 的内容差异应用到 {"A" if s==0 else "B"}？配对代码保留在目标文件原位置，仅修改内存。')!=W.QMessageBox.StandardButton.Yes:return
        self.snapshot(); ranges=[change.left,change.right];dest,src=self.docs[s],self.docs[1-s];out=dest.lines
        for h in reversed(result.hunks):
            hs=[(h.l0,h.l1),(h.r0,h.r1)];d0,d1=hs[s];x0,x1=hs[1-s];offset=ranges[s][0];source_offset=ranges[1-s][0]
            out=E.merged_lines(out,src.lines,(offset+d0,offset+d1),(source_offset+x0,source_offset+x1),dest.eol,preserve_source=not self.options().eol)
        dest.lines=out;dest.dirty=True;self.recompare(view=1)
    def jump_smart(self,change,side=0):
        self.views.setCurrentIndex(0)
        target=next((i for i,r in enumerate(self.result.rows) if (side==0 and change.left and r.left==change.left[0]) or (side==1 and change.right and r.right==change.right[0])),None)
        if target is not None:
            vis=next((i for i,v in enumerate(self.visible) if v.row<=target<v.end),0)
            if self.visible[vis].fold:self.clicked_row(vis);vis=next((i for i,v in enumerate(self.visible) if v.row==target),0)
            self.jump_row(vis)
    def undo(self):
        if self.loading or not self.undo_stack:return
        restored=self.undo_stack.pop()
        # Preserve digest and existence after a save, so undo cannot accidentally bypass external modification checks.
        for d,cur in zip(restored,self.docs):
            d.path=cur.path; d.original_digest=cur.original_digest; d.exists=cur.exists; d.dirty=True
            try:d.dirty=E.digest(d.bytes())!=d.original_digest
            except UnicodeError:pass
        self.docs=restored; self.recompare(max(0,self.current))
    def copy_full(self,s):
        if self.docs:W.QApplication.clipboard().setText(''.join(x.body+x.end for x in self.docs[s].lines))
    def edit(self,s):
        if self.loading or not self.docs:return
        doc=self.docs[s]; d=W.QDialog(self); d.setWindowTitle('编辑 '+str(doc.path.name if doc.path else '文本')); d.resize(min(900,self.width()-30),min(600,self.height()-40)); l=W.QVBoxLayout(d); label=W.QLabel('此处编辑原始文本（不含对齐空行）。应用后重新比较；保存前不会修改磁盘。'); label.setWordWrap(True); l.addWidget(label); e=W.QPlainTextEdit(); e.setFont(self.editors[s].font()); e.setLineWrapMode(W.QPlainTextEdit.LineWrapMode.NoWrap); original=''.join(x.body+ ('\n' if x.end else '') for x in doc.lines); e.setPlainText(original); l.addWidget(e); bb=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel); bb.button(W.QDialogButtonBox.StandardButton.Ok).setText('应用修改'); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject); l.addWidget(bb)
        if d.exec()==W.QDialog.DialogCode.Accepted and e.toPlainText()!=original:
            self.snapshot(); doc.lines=[E.Line(x.body,doc.eol if x.end else '') for x in E.split_lines(e.toPlainText())]; doc.dirty=True; self.recompare(max(0,self.current))
    def save(self,s,save_as=False):
        if self.loading or not self.docs:return
        d=self.docs[s]; target=d.path
        if not save_as and not d.dirty:return
        if save_as or not target:
            path,_=W.QFileDialog.getSaveFileName(self,'另存为',str(target or 'untitled.txt'))
            if not path:return
            target=Path(path).absolute()
        try:
            expected=d.original_digest if target==d.path else E.digest_file(target) if target.is_file() else None
            if target!=d.path and target.exists() and W.QMessageBox.question(self,'覆盖确认',f'覆盖 {target}？')!=W.QMessageBox.StandardButton.Yes:return
            if not target.parent.exists():
                if W.QMessageBox.question(self,'创建目录',f'创建目标目录 {target.parent}？')!=W.QMessageBox.StandardButton.Yes:return
                target.parent.mkdir(parents=True,exist_ok=True)
            if W.QMessageBox.question(self,'保存确认',f'将此侧文本写入：\n{target}')!=W.QMessageBox.StandardButton.Yes:return
            new_digest=E.safe_save(d,target,expected)
            if save_as and target!=d.path:self.statusBar().showMessage(f'已另存：{target}');return
            d.original_digest=new_digest; d.exists=True; d.dirty=False
            if self.roots and self.current_rel:
                # Update only the current row on disk; full refresh still available.
                paths=[r/self.current_rel for r in self.roots]; entries=[E.Entry('file',p.stat().st_size) if p.is_file() else None for p in paths]; status='same' if all(entries) and entries[0].size==entries[1].size and E.equal_files(*paths) else 'modified' if all(entries) else 'left' if entries[0] else 'right'; status,detail=E.classify_paths(*paths,self.options()) if status=='modified' else (status,''); self.rows=[E.DirRow(r.rel,*entries,status,detail) if r.rel==self.current_rel else r for r in self.rows]; self.render_tree()
            self.render_diff(); self.statusBar().showMessage('已保存 '+str(target))
        except Exception as exc:W.QMessageBox.warning(self,'保存失败',str(exc))
    def export_diff(self):
        if not self.docs or self.loading:return
        target,_=W.QFileDialog.getSaveFileName(self,'导出文本差异报告','comparison.diff','Diff (*.diff *.patch);;All files (*)')
        if not target:return
        try:
            a,b=self.docs; text=lambda d:[x.body+'\n' for x in d.lines]; lines=difflib.unified_diff(text(a),text(b),fromfile='A/'+a.path.name,tofile='B/'+b.path.name); Path(target).write_text(''.join(lines),encoding='utf-8'); self.statusBar().showMessage('已导出 '+target)
        except Exception as exc:W.QMessageBox.warning(self,'导出失败',str(exc))
    def demo(self):
        if self.loading:return
        if not self.discard():return
        self.docs=None; self.demo_temp=tempfile.TemporaryDirectory(prefix='codecompare-'); base=Path(self.demo_temp.name); a,b=base/'baseline',base/'candidate'
        for root in (a,b): (root/'src').mkdir(parents=True); (root/'include').mkdir(); (root/'config').mkdir()
        old='''#include "fan.h"
#include <stdint.h>

#define FAN_MIN_RPM  500U
#define FAN_MAX_RPM  3200U
#define TEMP_ON_C    85

static uint16_t limit_rpm(uint16_t rpm)
{
    if (rpm > FAN_MAX_RPM) {
        return FAN_MAX_RPM;
    }
    if (rpm < FAN_MIN_RPM) {
        return FAN_MIN_RPM;
    }
    return rpm;
}

/* Fan speed control, called every 20 ms. */
uint16_t Fan_Update(int16_t coolant, uint8_t fault)
{
    uint16_t rpm = FAN_MIN_RPM;

    if (fault != 0U) {
        return FAN_MAX_RPM;
    }
    if (coolant >= TEMP_ON_C) {
        rpm = 1800U;
    }
    return limit_rpm(rpm);
}
'''; new=old.replace('3200U','3600U').replace('85','88').replace('rpm = 1800U;','rpm = 2100U;\n        Log_FanRequest(rpm);'); (a/'src/fan_control.c').write_text(old,encoding='utf-8'); (b/'src/fan_control.c').write_text(new,encoding='utf-8'); (a/'include/fan.h').write_text('#define FAN_PERIOD_MS 10\n'); (b/'include/fan.h').write_text('#define FAN_PERIOD_MS 20\n'); (a/'src/legacy.c').write_text('void legacy(void) {}\n'); (b/'src/diagnostics.c').write_text('void diagnostics(void) {}\n'); (a/'config/calibration.json').write_text('{"limit": 85}\n'); (b/'config/calibration.json').write_text('{"limit": 88}\n'); (a/'README.md').write_text('# Example project\n'); (b/'README.md').write_text('# Example project\n'); moved_a='int read_sensor(void) {\n    return 85;\n}\n\nint limit_speed(void) {\n    return 3200;\n}\n'; moved_b='int limit_speed(void) {\n    return 3200;\n}\n\nint read_sensor(void) {\n    return 85; // 新注释\n}\n'; (a/'src/moved_only.c').write_text(moved_a,encoding='utf-8'); (b/'src/moved_only.c').write_text(moved_b,encoding='utf-8'); (a/'src/moved_and_changed.c').write_text(moved_a,encoding='utf-8'); (b/'src/moved_and_changed.c').write_text(moved_b.replace('return 85','return 90'),encoding='utf-8'); (a/'include/comments_only.h').write_text('#define FAN_PERIOD 20 // old\n',encoding='utf-8'); (b/'include/comments_only.h').write_text('/* comment added */\n#define FAN_PERIOD 20 // new\n',encoding='utf-8'); overload_a='int Run(int x) {\n    return x + 1;\n}\n\nint Run(double x) {\n    return int(x) * 2;\n}\n'; overload_b='int Run(double x) {\n    return int(x) * 2;\n}\n\nint Run(int value) {\n    return value + 9; // updated\n}\n'; (a/'src/overloads.cpp').write_text(overload_a,encoding='utf-8'); (b/'src/overloads.cpp').write_text(overload_b,encoding='utf-8'); example=Path(__file__).resolve().parent/'examples'; (a/'src/AppSwcTMS_PowerSource.c').write_text((example/'PowerSource_A.c').read_text(encoding='utf-8'),encoding='utf-8'); (b/'src/AppSwcTMS_PowerSource.c').write_text((example/'PowerSource_B.c').read_text(encoding='utf-8'),encoding='utf-8'); self.mode.setCurrentIndex(0); self.paths[0].setText(str(a)); self.paths[1].setText(str(b)); self.filter.setCurrentIndex(0); self.file_query.clear(); self.compare()
    def closeEvent(self,e):
        if not self.discard():e.ignore();return
        self.cancel.set(); self.pool.clear(); self.pool.waitForDone(); self.settings.setValue('compact_geometry',self.saveGeometry()) if not self.isFullScreen() else None; e.accept()

def packaged_smoke(app):
    """Exercise the bundled fixture, parser, lexer and Qt GUI; exit nonzero on failure."""
    with tempfile.TemporaryDirectory(prefix='codecompare-smoke-') as tmp:
        C.QSettings.setDefaultFormat(C.QSettings.Format.IniFormat)
        C.QSettings.setPath(C.QSettings.Format.IniFormat,C.QSettings.Scope.UserScope,tmp)
        win=Main(); win.show()
        timer=C.QTimer(win); timer.setInterval(50)
        def finish(code):
            timer.stop(); win.docs=None; win.close(); app.exit(code)
        def verify():
            if win.loading: return
            if not win.docs: finish(1); return
            try:
                smart=win.result.smart
                power=next(c for c in smart.call_pairs if c.name=='Rte_Read_ZCUL_SystemPowerSource_Value')
                assert power.kind=='equal' and power.left!=power.right
                assert win.smart_panel.filter.currentIndex()==5
                assert win.smart_panel.table.rowCount()==3
                assert win.editors[0].highlighter.lexer is not None
            except Exception:
                finish(1); return
            finish(0)
        def begin():
            try:
                example=Path(__file__).resolve().parent/'examples'
                win.opts[3].setChecked(True); win.opts[4].setChecked(True)
                win.mode.setCurrentIndex(1)
                for field,name in zip(win.paths,('PowerSource_A.c','PowerSource_B.c')):
                    field.setText(str(example/name))
                win.compare(); timer.start()
            except Exception: finish(1)
        timer.timeout.connect(verify)
        C.QTimer.singleShot(0,begin)
        C.QTimer.singleShot(30000,lambda:finish(2))
        return app.exec()

if __name__=='__main__':
    app=W.QApplication(sys.argv); app.setApplicationName('CodeCompare Qt'); app.setStyle('Fusion')
    if '--smoke-test' in sys.argv: sys.exit(packaged_smoke(app))
    win=Main(); win.show()
    if '--demo' in sys.argv:C.QTimer.singleShot(100,win.demo)
    sys.exit(app.exec())
