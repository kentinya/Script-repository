"""Smart content view with paired previews and position-preserving content merges."""
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
import difflib
import bisect
import engine as E
from appearance import attach_syntax, PreviewEditor

LABELS={'move':'仅位置变化','move_change':'位置 + 内容','change':'内容修改','insert':'新增','delete':'删除','other':'其他差异','ambiguous':'待确认','equal':'内容相同'}

class SmartPanel(W.QWidget):
    def __init__(self,owner):
        super().__init__();self.owner=owner;self.report=None;self._sync=False;self.entries=[];self.current_change=None;self.current_result=None
        root=W.QVBoxLayout(self);root.setContentsMargins(8,5,8,5);root.setSpacing(5)
        top=W.QHBoxLayout();top.setSpacing(5)
        self.filter=W.QComboBox();self.filter.addItems(['全部差异','仅位置变化','实际内容差异','全部函数（含相同）','待确认','全部调用（含相同）']);self.filter.currentIndexChanged.connect(self.populate);top.addWidget(self.filter)
        self.search=W.QLineEdit();self.search.setPlaceholderText('搜索函数名、调用名…');self.search.setClearButtonEnabled(True);self.search.setMinimumWidth(75);self.search.textChanged.connect(self.populate);top.addWidget(self.search,1)
        self.toggle_list=W.QPushButton('隐藏列表');self.toggle_list.setToolTip('收起配对表，扩大下方代码阅读空间');self.toggle_list.clicked.connect(self.toggle_pair_list);top.addWidget(self.toggle_list)
        root.addLayout(top)
        self.summary=W.QLabel('智能内容比较');self.summary.setWordWrap(False);self.summary.setMinimumWidth(0);self.summary.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Preferred);root.addWidget(self.summary)
        split=W.QSplitter(C.Qt.Orientation.Vertical);self.pair_split=split;root.addWidget(split,1)
        self.table=W.QTableWidget(0,4);self.table.setHorizontalHeaderLabels(['函数 / 调用 / 区域','差异类型','A 行','B 行']);self.table.verticalHeader().hide();self.table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection);self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);self.table.horizontalHeader().setSectionResizeMode(0,W.QHeaderView.ResizeMode.Stretch)
        for i in (1,2,3):self.table.horizontalHeader().setSectionResizeMode(i,W.QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(55);self.table.currentCellChanged.connect(self.selected);split.addWidget(self.table)
        bottom=W.QWidget();bl=W.QVBoxLayout(bottom);bl.setContentsMargins(0,0,0,0);bl.setSpacing(4)
        bar=W.QHBoxLayout();bar.setSpacing(3);self.detail=W.QLabel('选择函数或调用查看两侧内容');self.detail.setWordWrap(False);self.detail.setMinimumWidth(0);self.detail.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Preferred);bar.addWidget(self.detail,1)
        self.jump=W.QPushButton('定位 A');self.jump.setToolTip('在位置比较中查看 A 原始位置');self.jump.clicked.connect(lambda:self.owner.jump_smart(self.current_change,0) if self.current_change else None);bar.addWidget(self.jump);self.jump_b=W.QPushButton('定位 B');self.jump_b.setToolTip('在位置比较中查看 B 原始位置');self.jump_b.clicked.connect(lambda:self.owner.jump_smart(self.current_change,1) if self.current_change else None);bar.addWidget(self.jump_b)
        self.apply_buttons=[]
        for side in range(2):
            btn=W.QPushButton('← A' if side==0 else 'B →');btn.setToolTip('应用配对代码的内容差异，不移动位置；保存前只修改内存');btn.clicked.connect(lambda checked=False,s=side:self.owner.apply_smart(self.current_change,s,self.current_result) if self.current_change and self.current_result else None);bar.addWidget(btn);self.apply_buttons.append(btn)
        bl.addLayout(bar)
        cols=W.QHBoxLayout();cols.setSpacing(5);self.previews=[]
        for side in range(2):
            column=W.QVBoxLayout();column.setSpacing(3);label=W.QLabel('A  基准代码' if side==0 else 'B  目标代码');label.setObjectName('previewCaption');column.addWidget(label);ed=PreviewEditor(owner);font=G.QFont('Cascadia Mono',10);font.setStyleHint(G.QFont.StyleHint.Monospace);ed.setFont(font);ed.setReadOnly(True);ed.setLineWrapMode(W.QPlainTextEdit.LineWrapMode.NoWrap);column.addWidget(ed,1);cols.addLayout(column,1);self.previews.append(ed)
            ed.verticalScrollBar().valueChanged.connect(lambda value,s=side:self.sync(s,value))
            ed.horizontalScrollBar().valueChanged.connect(lambda value,s=side:self.sync_horizontal(s,value))
        bl.addLayout(cols,1);split.addWidget(bottom);split.setSizes([115,380]);split.setStretchFactor(0,0);split.setStretchFactor(1,1);split.setChildrenCollapsible(False)
        self.saved_list_height=115
    def toggle_pair_list(self):
        if self.table.isHidden():
            self.table.show();self.pair_split.setSizes([self.saved_list_height,max(120,self.pair_split.height()-self.saved_list_height)]);self.toggle_list.setText('隐藏列表')
        else:
            self.saved_list_height=max(70,self.table.height());self.table.hide();self.toggle_list.setText('显示列表')
    def sync(self,s,value):
        if self._sync:return
        self._sync=True;self.previews[1-s].verticalScrollBar().setValue(value);self._sync=False
    def sync_horizontal(self,s,value):
        if self._sync:return
        self._sync=True;self.previews[1-s].horizontalScrollBar().setValue(value);self._sync=False
    def refresh(self,report):
        self.report=report
        attach_syntax(self)
        self.current_change=None;self.current_result=None;self.jump.setEnabled(False);self.jump_b.setEnabled(False)
        for b in self.apply_buttons:b.setEnabled(False)
        if report:
            counts={k:sum(c.kind==k for c in report.changes) for k in LABELS}
            self.summary.setText(f'函数 {report.matched} · 调用 {len(report.call_pairs or [])} · 内容 {report.changed-counts["ambiguous"]} · 移动 {counts["move"]+counts["move_change"]} · 待确认 {counts["ambiguous"]}')
            self.summary.setToolTip(report.note)
        else:self.summary.setText('智能内容比较未启用或尚未比较');self.summary.setToolTip('')
        self.populate()
    def populate(self,*_):
        self.current_change=None;self.current_result=None;self.jump.setEnabled(False);self.jump_b.setEnabled(False)
        for b in self.apply_buttons:b.setEnabled(False)
        report=self.report;index=self.filter.currentIndex();query=self.search.text().strip().casefold()
        entries=list(report.changes) if report else []
        if report:
            if index==3:
                entries=list(report.pairs or [])+[c for c in entries if not c.is_call and (c.left is None or c.right is None)]
            elif index==5:
                entries=list(report.call_pairs or [])
            elif query and index==0:
                # Search identical calls too, without requiring the user to know
                # in advance whether a particular RTE call really changed.
                existing=set(entries);entries+= [c for c in (report.call_pairs or []) if c not in existing]
            elif index==4:
                entries+= [c for c in (report.call_pairs or []) if c.kind=='ambiguous' and c not in entries]
            if index==5:
                # Display A order; insert B-only calls near the next matched B
                # call, rather than dumping all additions at the end.
                anchors=sorted((c.right[0],c.left[0]) for c in entries if c.left and c.right)
                rpos=[r for r,l in anchors]
                def order(c):
                    if c.left:return c.left[0],1,0
                    i=bisect.bisect_right(rpos,c.right[0]);return (anchors[i][1] if i<len(anchors) else 10**9),0,c.right[0]
                entries.sort(key=order)
            else:entries.sort(key=lambda c:(c.left is None,c.left[0] if c.left else c.right[0] if c.right else 10**9))
        self.entries=[c for c in entries if (index in (0,3,5) or (index==1 and c.kind in ('move','move_change')) or (index==2 and c.kind not in ('move','ambiguous','equal')) or (index==4 and c.kind=='ambiguous')) and (not query or query in (c.name+' '+c.detail).casefold())]
        self.table.blockSignals(True);self.table.setRowCount(len(self.entries))
        for row,c in enumerate(self.entries):
            fmt=lambda v: f'{v[0]+1}–{v[1]}' if v and v[1]>v[0] else '—'
            for i,val in enumerate((c.name,LABELS[c.kind],fmt(c.left),fmt(c.right))):
                item=W.QTableWidgetItem(val);item.setToolTip(c.name+"\n"+c.detail if c.detail else val)
                if i==1:item.setForeground(G.QBrush(G.QColor(self.owner.p['accent' if c.kind=='move' else 'amber' if c.kind in ('change','move_change','other','ambiguous') else 'green' if c.kind in ('insert','equal') else 'red'])))
                self.table.setItem(row,i,item)
        if self.entries:self.table.setCurrentCell(0,0)
        self.table.blockSignals(False)
        if self.entries:self.selected(0,0,-1,-1)
        else:
            for e in self.previews:e.clear()
            self.detail.setText('当前筛选没有结果。');self.detail.setToolTip(report.note if report else '')
        self.owner.update_actions() if hasattr(self.owner,'prev_btn') and hasattr(self.owner,'views') and hasattr(self.owner,'edits') else None
    def selected(self,row,*_):
        if not (0<=row<len(self.entries)) or not self.owner.docs:return
        c=self.entries[row];self.current_change=c;self.current_result=None;self.jump.setEnabled(bool(c.left));self.jump_b.setEnabled(bool(c.right));
        for b in self.apply_buttons:b.setEnabled(False)
        self.detail.setText(f'{c.name} · {LABELS[c.kind]}'+(' · 仅供核对' if not c.merge_safe or c.kind=='ambiguous' else ''));self.detail.setToolTip(c.detail)
        if c.left is None and c.right is None:
            for e in self.previews:e.clear()
            self.detail.setText(self.detail.text()+' 请切换到「位置比较」查看完整差异。');return
        docs=self.owner.docs; ranges=[c.left,c.right]; lines=[docs[s].lines[v[0]:v[1]] if v else [] for s,v in enumerate(ranges)]
        result=E.compare_lines(*lines,self.owner.options(),docs[0].path,docs[1].path);self.current_result=result
        for b in self.apply_buttons:b.setEnabled(c.merge_safe and c in self.report.changes and c.kind in ('change','move_change') and bool(c.left and c.right and result.hunks))
        if c.is_call and self.filter.currentIndex()==5:
            self.render_call_window(row);return
        for s,ed in enumerate(self.previews):
            strings=[]
            for r in result.rows:
                i=r.left if s==0 else r.right
                strings.append(f"{ranges[s][0]+i+1:>5} │ {lines[s][i].body.replace(chr(0x2028),'␤').replace(chr(0x2029),'¶')}" if i is not None else '      │')
            ed.setPlainText('\n'.join(strings));marks=[];budget=1_000_000
            for k,r in enumerate(result.rows):
                if r.kind in ('equal','ignored') or (c.is_call and c.kind in ('equal','move')):continue
                block=ed.document().findBlockByNumber(k)
                sel=W.QTextEdit.ExtraSelection();sel.cursor=G.QTextCursor(block);sel.format.setProperty(G.QTextFormat.Property.FullWidthSelection,True);sel.format.setBackground(G.QColor(self.owner.p['delbg' if s==0 else 'insbg']));marks.append(sel)
                if r.kind=='change' and r.left is not None and r.right is not None:
                    x,y=lines[0][r.left].body,lines[1][r.right].body
                    if len(x)*len(y)<=min(100000,budget) and max(len(x),len(y))<=2000:
                        budget-=len(x)*len(y)
                        for tag,a,b,u,v in difflib.SequenceMatcher(None,x,y,autojunk=False).get_opcodes():
                            if tag=='equal':continue
                            start,end=(a,b) if s==0 else (u,v);text=x if s==0 else y
                            if start==end:continue
                            # Prefix: five original line-number columns + space + bar + space.
                            cursor=G.QTextCursor(block);offset=len(strings[k].split('│',1)[0].encode('utf-16-le'))//2+2
                            cursor.setPosition(block.position()+offset+len(text[:start].encode('utf-16-le'))//2);cursor.setPosition(block.position()+offset+len(text[:end].encode('utf-16-le'))//2,G.QTextCursor.MoveMode.KeepAnchor)
                            mark=W.QTextEdit.ExtraSelection();mark.cursor=cursor;mark.format.setBackground(G.QColor(self.owner.p['delhi' if s==0 else 'inshi']));marks.append(mark)
            ed.setExtraSelections(marks);ed.verticalScrollBar().setValue(0)

    def render_call_window(self,row):
        """Continuous side-by-side statement alignment in a bounded window.
        The source files are never reordered; only the right-hand preview is.
        """
        docs=self.owner.docs;opts=self.owner.options();lo=max(0,row-35);hi=min(len(self.entries),row+36)
        rendered=[[],[]];kinds=[];selected_at=0;inline={};budget=1_000_000
        for k in range(lo,hi):
            c=self.entries[k];ranges=[c.left,c.right]
            lines=[docs[s].lines[v[0]:v[1]] if v else [] for s,v in enumerate(ranges)]
            if k==row:selected_at=len(kinds)
            # Keep full statement pairs independent of order. Blank separator
            # rows make adjacent statements easy to identify on a small screen.
            result=self.current_result if k==row else E.compare_lines(*lines,opts,docs[0].path,docs[1].path)
            for r in result.rows:
                for s in (0,1):
                    i=r.left if s==0 else r.right
                    rendered[s].append(f'{ranges[s][0]+i+1:>5} │ '+lines[s][i].body.replace(chr(0x2028),'␤').replace(chr(0x2029),'¶') if i is not None else '      │')
                if c.kind not in ('equal','move') and r.kind=='change' and r.left is not None and r.right is not None:
                    x,y=lines[0][r.left].body,lines[1][r.right].body
                    cost=len(x)*len(y)
                    if cost<=min(budget,100000) and max(len(x),len(y))<=2000:
                        budget-=cost;inline[len(kinds)]=(x,y,difflib.SequenceMatcher(None,x,y,autojunk=False).get_opcodes())
                kinds.append(('move' if c.kind=='move' else 'equal' if c.kind=='equal' else r.kind, r.left is not None,r.right is not None,k==row))
            rendered[0].append('');rendered[1].append('');kinds.append(('separator',False,False,False))
        self.detail.setToolTip(self.current_change.detail+'；连续调用视图按 A 顺序展示，B 可能重排；原始行号不变。')
        self._sync=True
        for s,ed in enumerate(self.previews):
            ed.setPlainText('\n'.join(rendered[s]));marks=[]
            for k,(kind,a,b,selected) in enumerate(kinds):
                if kind=='separator':continue
                if kind in ('equal','ignored') and not selected:continue
                block=ed.document().findBlockByNumber(k);mark=W.QTextEdit.ExtraSelection();mark.cursor=G.QTextCursor(block);mark.format.setProperty(G.QTextFormat.Property.FullWidthSelection,True)
                color='select' if kind in ('equal','ignored','move') else ('delbg' if s==0 else 'insbg') if (a if s==0 else b) else 'blank'
                mark.format.setBackground(G.QColor(self.owner.p[color]));marks.append(mark)
                if k in inline:
                    x,y,opcodes=inline[k];txt=x if s==0 else y
                    prefix=len(rendered[s][k].split('│',1)[0].encode('utf-16-le'))//2+2
                    for tag,i,j,u,v in opcodes:
                        start,end=(i,j) if s==0 else (u,v)
                        if tag=='equal' or start==end:continue
                        cur=G.QTextCursor(block);cur.setPosition(block.position()+prefix+len(txt[:start].encode('utf-16-le'))//2);cur.setPosition(block.position()+prefix+len(txt[:end].encode('utf-16-le'))//2,G.QTextCursor.MoveMode.KeepAnchor)
                        charmark=W.QTextEdit.ExtraSelection();charmark.cursor=cur;charmark.format.setBackground(G.QColor(self.owner.p['delhi' if s==0 else 'inshi']));marks.append(charmark)
            ed.setExtraSelections(marks);ed.verticalScrollBar().setValue(max(0,selected_at-2))
        self._sync=False
