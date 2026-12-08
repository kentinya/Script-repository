"""Compact, native Qt workbench presentation. No comparison-engine dependencies."""
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
import re

LIGHT = dict(bg='#f6f7f9', panel='#ffffff', surface='#f0f2f5', line='#e0e4ea', text='#252b35', muted='#697483', accent='#245ec4', select='#dceaff', red='#b23c47', green='#23734a', amber='#8b601d', delbg='#fff0f1', insbg='#e9f6ec', delhi='#f6bec4', inshi='#b4e3bf', blank='#f3f4f6', keyword='#7551a6', string='#267047', comment='#76808a', number='#145ba9', hover='#edf2fa', primary='#245ec4', thumb='#b7bfca')
DARK = dict(bg='#1c2026', panel='#20252c', surface='#292f38', line='#353d47', text='#e2e7ee', muted='#9ba6b3', accent='#91b6ff', select='#304663', red='#f49ba1', green='#92d7a1', amber='#e7c084', delbg='#392a30', insbg='#263a31', delhi='#74424b', inshi='#386649', blank='#262b32', keyword='#c8a9f2', string='#a4d5a5', comment='#909ba7', number='#9cc7ff', hover='#303946', primary='#356bc4', thumb='#556171')

# Consistent line icons, rendered at device-independent dimensions by Qt.
PATHS = {
    'folder': [('M',2,5),('L',8,5),('L',10,7),('L',18,7),('L',18,16),('L',2,16),('Z',)],
    'sidebar': [('M',2,3),('L',18,3),('L',18,17),('L',2,17),('Z',),('M',7,3),('L',7,17)],
    'compare': [('M',5,4),('L',5,16),('M',15,4),('L',15,16),('M',2,7),('L',8,7),('M',12,13),('L',18,13)],
    'swap': [('M',2,6),('L',17,6),('L',14,3),('M',17,6),('L',14,9),('M',18,14),('L',3,14),('L',6,11),('M',3,14),('L',6,17)],
    'menu': [('M',4,5),('L',16,5),('M',4,10),('L',16,10),('M',4,15),('L',16,15)],
    'up': [('M',5,12),('L',10,7),('L',15,12)],
    'down': [('M',5,8),('L',10,13),('L',15,8)],
    'undo': [('M',7,5),('L',3,9),('L',7,13),('M',3,9),('L',12,9),('Q',17,9,17,14)],
    'save': [('M',3,3),('L',14,3),('L',17,6),('L',17,17),('L',3,17),('Z',),('M',6,3),('L',6,8),('L',13,8),('L',13,3),('M',6,17),('L',6,12),('L',14,12),('L',14,17)],
    'edit': [('M',4,16),('L',5,11),('L',14,2),('L',18,6),('L',9,15),('L',4,16),('M',12,4),('L',16,8)],
    'expand': [('M',8,3),('L',3,3),('L',3,8),('M',12,3),('L',17,3),('L',17,8),('M',3,12),('L',3,17),('L',8,17),('M',17,12),('L',17,17),('L',12,17)],
    'file': [('M',5,2),('L',12,2),('L',16,6),('L',16,18),('L',5,18),('Z',),('M',12,2),('L',12,6),('L',16,6)],
}

def icon(name,color):
    pix=G.QPixmap(40,40);pix.fill(C.Qt.GlobalColor.transparent);pix.setDevicePixelRatio(2)
    q=G.QPainter(pix);q.setRenderHint(G.QPainter.RenderHint.Antialiasing);q.setPen(G.QPen(G.QColor(color),1.45,C.Qt.PenStyle.SolidLine,C.Qt.PenCapStyle.RoundCap,C.Qt.PenJoinStyle.RoundJoin));q.setBrush(C.Qt.BrushStyle.NoBrush)
    path=G.QPainterPath()
    for op,*v in PATHS[name]:
        if op=='M':path.moveTo(*v)
        elif op=='L':path.lineTo(*v)
        elif op=='Q':path.quadTo(*v)
        elif op=='Z':path.closeSubpath()
    q.drawPath(path);q.end();return G.QIcon(pix)

QSS = '''
QMainWindow { background: @bg@; }
QWidget { color: @text@; }
QMenuBar, QMenu, QStatusBar { background: @panel@; }
QMenu { border: 1px solid @line@; padding: 5px; }
QMenu::item { padding: 6px 25px 6px 12px; border-radius: 4px; }
QMenu::item:selected { background: @select@; color: @text@; }
#top { background: @panel@; border-bottom: 1px solid @line@; }
#paths { background: @bg@; border-bottom: 1px solid @line@; }
#sidebar { background: @bg@; }
#workspace, #smartPanel, #workHeader, #codeHeader { background: @panel@; }
#workHeader, #codeHeader { border-bottom: 1px solid @line@; }
#brand { font-size: 15px; font-weight: 700; }
#section, #sideLabel, #codeName { font-weight: 600; }
#muted, #smartSummary, #previewCaption { color: @muted@; }
#smartDetail { font-weight: 600; }
#stats { color: @accent@; font-weight: 600; }
QLabel { background: transparent; }
QPushButton, QToolButton { background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 3px 7px; min-height: 20px; }
QPushButton:hover, QToolButton:hover { background: @hover@; border-color: @line@; }
QToolButton#viewMenu::menu-indicator { image: none; width: 0px; }
QPushButton:pressed, QToolButton:pressed { background: @select@; }
QPushButton:disabled, QToolButton:disabled { color: @muted@; }
QPushButton#primary { background: @primary@; border-color: @primary@; color: #ffffff; font-weight: 600; padding: 3px 13px; }
QPushButton#primary:hover { background: #3475de; }
QPushButton#primary:disabled { background: @surface@; border-color: @line@; color: @muted@; }
QPushButton#secondary { background: @panel@; border: 1px solid @line@; }
QPushButton#secondary:hover { background: @hover@; }
QLineEdit, QComboBox { background: @panel@; border: 1px solid @line@; border-radius: 5px; padding: 4px 7px; min-height: 17px; selection-background-color: @select@; selection-color: @text@; }
QLineEdit:focus, QComboBox:focus { border-color: @accent@; }
QComboBox::drop-down { border: 0; width: 20px; }
QComboBox QAbstractItemView { background: @panel@; border: 1px solid @line@; selection-background-color: @select@; }
QCheckBox { spacing: 5px; background: transparent; }
QTreeWidget, QListWidget { background: @bg@; border: 0; outline: 0; }
QTreeWidget::item, QListWidget::item { min-height: 23px; padding: 0 2px; border: 0; }
QTreeWidget::item:hover, QListWidget::item:hover { background: @hover@; }
QTreeWidget::item:selected, QListWidget::item:selected { background: @select@; color: @text@; }
QTableWidget { background: @panel@; alternate-background-color: @bg@; border: 1px solid @line@; border-radius: 0; gridline-color: @line@; outline: 0; }
QTableWidget::item { padding: 1px 5px; border: 0; }
QTableWidget::item:selected { background: @select@; color: @text@; }
QHeaderView::section { background: @surface@; padding: 4px 6px; border: 0; border-bottom: 1px solid @line@; color: @muted@; font-weight: 500; }
QPlainTextEdit { background: @panel@; border: 0; selection-background-color: @select@; selection-color: @text@; }
QPlainTextEdit#smartPreview { border: 1px solid @line@; }
QSplitter::handle { background: @line@; }
QSplitter::handle:horizontal { width: 4px; }
QSplitter::handle:vertical { height: 5px; }
QSplitter::handle:hover { background: @accent@; }
QTabWidget::pane { border: 0; border-top: 1px solid @line@; background: @panel@; }
QTabBar::tab { background: @panel@; color: @muted@; padding: 6px 15px; border-bottom: 2px solid transparent; min-height: 18px; }
QTabBar::tab:selected { color: @accent@; border-bottom: 2px solid @accent@; font-weight: 600; }
QTabBar::tab:hover { background: @hover@; }
QTabBar::tab:disabled { color: @muted@; }
QScrollBar:vertical { background: @panel@; width: 9px; margin: 0; }
QScrollBar:horizontal { background: @panel@; height: 9px; margin: 0; }
QScrollBar::handle { background: @thumb@; border-radius: 3px; min-height: 24px; min-width: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QStatusBar { border-top: 1px solid @line@; color: @muted@; }
QStatusBar::item { border: 0; }
QProgressBar { border: 0; background: @surface@; border-radius: 3px; max-height: 6px; }
QProgressBar::chunk { background: @primary@; border-radius: 3px; }
QToolTip { background: @panel@; color: @text@; border: 1px solid @line@; padding: 5px; }
'''


def install(w):
    """Recompose existing widgets, retaining all actions and signal connections."""
    if __import__('sys').platform=='win32': w.setFont(G.QFont('Microsoft YaHei UI',9))
    w.setWindowTitle('CodeCompare')
    w.setMinimumSize(760,450)
    top=w.findChild(W.QWidget,'top');tl=top.layout();tl.setContentsMargins(8,3,8,3);tl.setSpacing(5)
    widgets=[tl.itemAt(i).widget() for i in range(tl.count())]
    title=widgets[0]; demo,side,paths,focus,theme=widgets[3:8]
    # The original controls remain connected. Move rarely used ones to a menu.
    for b in (demo,theme): tl.removeWidget(b);b.hide()
    focus.setText('');focus.setFixedWidth(30);focus.setToolTip('全屏专注比较 · F11')
    side.setText('');side.setToolTip('文件侧栏 · Ctrl+B');side.setFixedWidth(30)
    paths.setText('路径');paths.setToolTip('显示或收起比较路径 · Ctrl+L')
    w.mode.setMinimumWidth(94); w.mode.setMaximumWidth(110)
    old=w.scan_button.parentWidget().layout();old.removeWidget(w.scan_button);tl.addWidget(w.scan_button);w.scan_button.setText('比较')
    w.view_menu=W.QToolButton(top);w.view_menu.setObjectName('viewMenu');w.view_menu.setText('');w.view_menu.setToolTip('更多功能与外观设置');w.view_menu.setPopupMode(W.QToolButton.ToolButtonPopupMode.InstantPopup);w.view_menu.setFixedWidth(33)
    menu=W.QMenu(w.view_menu);menu.addAction('打开示例',w.demo);menu.addAction('切换深浅色',w.toggle_theme);menu.addAction('全屏专注 · F11',w.toggle_focus);menu.addSeparator()
    for action in w.menuBar().actions():menu.addAction(action)
    w.view_menu.setMenu(menu);tl.addWidget(w.view_menu);w.menuBar().hide()
    w.path_panel.layout().setContentsMargins(8,5,8,5);w.path_panel.layout().setSpacing(4)
    w.exclude.setText('交换');w.exclude.setToolTip('交换左右比较路径')
    w.side_panel.layout().setContentsMargins(8,7,5,4);w.side_panel.layout().setSpacing(5)
    w.side_panel.setMinimumWidth(150);w.split.setHandleWidth(4);w.split.setSizes([185,915])
    w.tree.setIndentation(13);w.tree.setIconSize(C.QSize(15,15));w.tree.header().resizeSection(1,72)
    w.tree.header().setStretchLastSection(False);w.tree.header().setSectionResizeMode(1,W.QHeaderView.ResizeMode.Fixed)
    w.tree.setHorizontalScrollBarPolicy(C.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    w.stats.setObjectName('stats');w.stats.setToolTip('当前文件内容差异与位置变化统计')
    w.views.tabBar().setExpanding(False);w.views.setDocumentMode(True)
    w.views.setTabText(0,'位置比较');w.views.setTabText(1,'智能内容')
    w.prev_btn.setText('');w.next_btn.setText('');w.undo_btn.setText('')
    for b in (w.prev_btn,w.next_btn,w.undo_btn):b.setFixedWidth(30)
    w.undo_btn.setToolTip('撤销合并 · Ctrl+Z')
    for s in range(2):
        w.edits[s].setText('');w.edits[s].setFixedWidth(29);w.edits[s].setToolTip('编辑此侧代码')
        w.saves[s].setText('');w.saves[s].setFixedWidth(29);w.saves[s].setToolTip('保存此侧文件')
    w.footer.setContentsMargins(8,3,8,3)
    # Retain original hunk navigator but avoid duplicating smart-view navigation.
    hunk_header=w.hunks.parentWidget().layout().itemAt(w.hunks.parentWidget().layout().count()-2).widget()
    def nav_visibility(i):
        w.hunks.setVisible(i==0);hunk_header.setVisible(i==0);w.update_actions()
    w.views.currentChanged.connect(nav_visibility)
    w.polish_icons=[(side,'sidebar'),(paths,'folder'),(w.exclude,'swap'),(w.view_menu,'menu'),(w.scan_button,'compare'),(focus,'expand'),(w.prev_btn,'up'),(w.next_btn,'down'),(w.undo_btn,'undo')]+[(b,'edit') for b in w.edits]+[(b,'save') for b in w.saves]
    panel=w.smart_panel;panel.setObjectName('smartPanel');panel.summary.setObjectName('smartSummary');panel.detail.setObjectName('smartDetail');panel.table.setShowGrid(False);panel.table.setAlternatingRowColors(True);panel.table.verticalHeader().setDefaultSectionSize(24);panel.table.verticalHeader().setMinimumSectionSize(20)
    for ed in panel.previews:ed.setObjectName('smartPreview');ed.document().setDocumentMargin(5)
    for ed in w.editors:ed.document().setDocumentMargin(4)


def apply_theme(w):
    p=w.p
    palette=G.QPalette()
    for role,key in [('Window','bg'),('WindowText','text'),('Base','panel'),('AlternateBase','bg'),('Text','text'),('Button','panel'),('ButtonText','text'),('Highlight','select'),('HighlightedText','text'),('PlaceholderText','muted')]:
        palette.setColor(getattr(G.QPalette.ColorRole,role),G.QColor(p[key]))
    palette.setColor(G.QPalette.ColorGroup.Disabled,G.QPalette.ColorRole.ButtonText,G.QColor(p['muted']))
    w.setPalette(palette);w.setStyleSheet(re.sub(r'@([a-z]+)@',lambda m:p[m.group(1)],QSS))
    for b,name in w.polish_icons:
        b.setIcon(icon(name,'#ffffff' if b is w.scan_button else p['muted']));b.setIconSize(C.QSize(17,17))
    w.render_tree();w.render_diff()

class PreviewSyntax(G.QSyntaxHighlighter):
    """Highlight source text only; the rendered original line number is muted."""
    def __init__(self,doc,palette,suffix):
        super().__init__(doc);self.p=palette;self.lexer=None
        try:
            from pygments.lexers import get_lexer_for_filename
            self.lexer=get_lexer_for_filename('file'+suffix,stripnl=False,ensurenl=False)
        except Exception:pass
    def highlightBlock(self,text):
        prefix,sep,source=text.partition('│ ')
        if not sep:
            if text.endswith('│'):self.setFormat(0,len(text),G.QColor(self.p['muted']))
            return
        offset=len((prefix+sep).encode('utf-16-le','surrogatepass'))//2
        self.setFormat(0,offset,G.QColor(self.p['muted']))
        if not self.lexer or not source or len(source)>4000:return
        from pygments import lex
        from pygments.token import Token
        # Track C-style multiline comments even when Pygments sees a single line.
        is_c=getattr(self.lexer,'name','') in ('C','C++','Objective-C','Objective-C++','Java','C#')
        if is_c and self.previousBlockState()==1:
            end=source.find('*/')
            count=len(source) if end<0 else end+2
            n=len(source[:count].encode('utf-16-le','surrogatepass'))//2
            self.setFormat(offset,n,G.QColor(self.p['comment']));offset+=n
            self.setCurrentBlockState(1 if end<0 else 0)
            if end<0:return
            source=source[count:]
        else:self.setCurrentBlockState(0)
        for tok,val in lex(source,self.lexer):
            n=len(val.encode('utf-16-le','surrogatepass'))//2
            k='comment' if tok in Token.Comment else 'keyword' if tok in Token.Keyword or tok in Token.Name.Builtin else 'string' if tok in Token.String else 'number' if tok in Token.Number else None
            if k:self.setFormat(offset,n,G.QColor(self.p[k]))
            if is_c and tok in Token.Comment and '/*' in val and '*/' not in val:self.setCurrentBlockState(1)
            offset+=n


def attach_syntax(panel):
    docs=panel.owner.docs
    for s,ed in enumerate(panel.previews):
        old=getattr(ed,'preview_highlighter',None)
        if old:old.setDocument(None)
        suffix=docs[s].path.suffix if docs and docs[s].path else ''
        ed.preview_highlighter=PreviewSyntax(ed.document(),panel.owner.p,suffix)


class PreviewEditor(W.QPlainTextEdit):
    """Ctrl+wheel zoom matches the position view and both preview panes."""
    def __init__(self,owner):
        super().__init__();self.owner=owner
    def wheelEvent(self,event):
        if event.modifiers() & C.Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y():self.owner.zoom(1 if event.angleDelta().y()>0 else -1)
            event.accept();return
        super().wheelEvent(event)
