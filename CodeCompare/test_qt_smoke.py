"""Optional real Qt tests. Run after installing requirements.txt."""
import os, time, unittest, tempfile
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from PySide6 import QtCore as C, QtWidgets as W
    from main import Main, ROLE
    QT=True
except ModuleNotFoundError as e:
    if e.name!='PySide6':raise
    QT=False

@unittest.skipUnless(QT,'PySide6 unavailable; install requirements.txt')
class QtSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.temp=tempfile.TemporaryDirectory()
        C.QSettings.setDefaultFormat(C.QSettings.Format.IniFormat)
        C.QSettings.setPath(C.QSettings.Format.IniFormat,C.QSettings.Scope.UserScope,cls.temp.name)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def wait(self,condition):
        until=time.monotonic()+12
        while time.monotonic()<until:
            self.app.processEvents()
            if condition():return
            time.sleep(.015)
        self.fail('Qt task did not complete')
    def test_workbench(self):
        w=Main(); w.show()
        try:
            with tempfile.TemporaryDirectory() as root:
                a,b=Path(root)/'a',Path(root)/'b';a.mkdir();b.mkdir();(a/'src').mkdir();(b/'src').mkdir()
                text='int x = 1;\n'+''.join(f'int v{i} = {i};\n' for i in range(20))
                (a/'src'/'main.c').write_text(text,encoding='utf-8'); (b/'src'/'main.c').write_text(text.replace('x = 1','x = 2'),encoding='utf-8'); (b/'new.txt').write_text('new\n',encoding='utf-8')
                w.mode.setCurrentIndex(0);w.paths[0].setText(str(a));w.paths[1].setText(str(b));w.compare();self.wait(lambda:bool(w.docs) and not w.loading)
                self.assertEqual(len([r for r in w.rows if r.status=='modified']),1)
                it=W.QTreeWidgetItemIterator(w.tree)
                while it.value() and it.value().data(0,ROLE)!='src/main.c':it+=1
                self.assertIsNotNone(it.value());w.tree.setCurrentItem(it.value());self.wait(lambda:bool(w.docs) and w.current_rel=='src/main.c' and not w.loading)
                self.assertEqual(len(w.result.hunks),1);self.assertTrue(any(v.fold for v in w.visible))
                self.assertEqual(w.editors[0].blockCount(),len(w.visible));self.assertEqual(w.editors[1].blockCount(),len(w.visible))
                w.open_find();w.find.setText('int x');self.assertEqual(len(w.search_hits),2);w.close_find()
                w.merge(1,0);self.wait(lambda:not w.loading);self.assertFalse(w.result.hunks);self.assertTrue(w.docs[1].dirty);self.assertIn('x = 2',(b/'src'/'main.c').read_text())
                w.undo();self.wait(lambda:not w.loading);self.assertEqual(len(w.result.hunks),1);self.assertFalse(w.docs[1].dirty)
                w.toggle_theme();self.app.processEvents();self.assertEqual(w.editors[0].blockCount(),len(w.visible))
        finally:
            w.docs=None;w.close();self.app.processEvents()

    def test_compact_smart_view(self):
        from unittest.mock import patch
        w=Main();w.resize(853,480);w.show();self.app.processEvents()
        try:
            with tempfile.TemporaryDirectory() as root:
                a,b=Path(root)/'a',Path(root)/'b';a.mkdir();b.mkdir()
                first='int first(void) {\n    return 1;\n}\n';second='int second(void) {\n    return 2;\n}\n'
                (a/'test.c').write_text(first+'\n'+second,encoding='utf-8');(b/'test.c').write_text(second+'\n'+first.replace('return 1','return 10')+'// extra comment\n',encoding='utf-8')
                w.opts[3].setChecked(True);w.opts[4].setChecked(True);w.mode.setCurrentIndex(0);w.paths[0].setText(str(a));w.paths[1].setText(str(b));w.compare();self.wait(lambda:bool(w.docs) and not w.loading)
                self.assertEqual(w.rows[0].status,'moved_modified');self.assertEqual(w.views.currentIndex(),1);self.assertEqual(w.result.smart.changes[0].kind,'move_change');self.assertTrue(w.path_panel.isHidden());self.assertLessEqual(w.width(),900)
                self.assertTrue(w.smart_panel.apply_buttons[1].isEnabled())
                with patch.object(W.QMessageBox,'question',return_value=W.QMessageBox.StandardButton.Yes):w.smart_panel.apply_buttons[1].click()
                self.wait(lambda:not w.loading);self.assertEqual(w.result.smart.status,'moved');self.assertTrue(w.docs[1].dirty);self.assertIn('return 10',(b/'test.c').read_text());self.assertTrue(w.docs[1].lines[0].body.startswith('int second'))
                w.undo();self.wait(lambda:not w.loading);self.assertEqual(w.result.smart.status,'modified');self.assertFalse(w.docs[1].dirty)
                w.toggle_sidebar();self.assertTrue(w.side_panel.isHidden());w.toggle_sidebar();self.assertFalse(w.side_panel.isHidden());w.toggle_paths();self.assertFalse(w.path_panel.isHidden());w.toggle_paths();self.assertTrue(w.path_panel.isHidden());w.zoom(1);w.zoom(0)
        finally:
            w.docs=None;w.close();self.app.processEvents()

    def test_overload_pair_table(self):
        w=Main();w.resize(853,480);w.show();self.app.processEvents()
        try:
            with tempfile.TemporaryDirectory() as root:
                a,b=Path(root)/'a',Path(root)/'b';a.mkdir();b.mkdir()
                first='int run(int x) {\n    return x+1;\n}\n';second='int run(double x) {\n    return int(x);\n}\n'
                (a/'test.cpp').write_text(first+second,encoding='utf-8');(b/'test.cpp').write_text(second+first.replace('x+1','x+9'),encoding='utf-8')
                w.opts[3].setChecked(True);w.opts[4].setChecked(True);w.mode.setCurrentIndex(0);w.paths[0].setText(str(a));w.paths[1].setText(str(b));w.compare();self.wait(lambda:bool(w.docs) and not w.loading)
                panel=w.smart_panel;self.assertEqual(w.result.smart.matched,2)
                self.assertEqual(panel.table.rowCount(),1);panel.filter.setCurrentIndex(3);self.assertEqual(panel.table.rowCount(),2)
                panel.search.setText('double');self.assertEqual(panel.table.rowCount(),1)
                self.assertEqual(panel.current_change.kind,'equal');self.assertFalse(panel.apply_buttons[1].isEnabled())
                self.assertIn('    4 │ int run(double x)',panel.previews[0].toPlainText())
                self.assertIn('    1 │ int run(double x)',panel.previews[1].toPlainText())
                panel.search.clear();panel.filter.setCurrentIndex(4);self.assertEqual(panel.table.rowCount(),0)
        finally:
            w.docs=None;w.close();self.app.processEvents()

    def test_powersource_call_alignment(self):
        from test_rte import photo_fixture, POWER, WIPER
        w=Main();w.resize(853,480);w.show();self.app.processEvents()
        try:
            with tempfile.TemporaryDirectory() as root:
                a,b=Path(root)/'a',Path(root)/'b';a.mkdir();b.mkdir();x,y=photo_fixture()
                (a/'AppSwcTMS.c').write_text(x,encoding='utf-8');(b/'AppSwcTMS.c').write_text(y,encoding='utf-8')
                w.opts[3].setChecked(True);w.opts[4].setChecked(True);w.mode.setCurrentIndex(0);w.paths[0].setText(str(a));w.paths[1].setText(str(b));w.compare();self.wait(lambda:bool(w.docs) and not w.loading)
                panel=w.smart_panel;self.assertEqual(w.views.currentIndex(),1);self.assertEqual(panel.filter.currentIndex(),5)
                self.assertEqual(panel.table.rowCount(),3)
                panel.search.setText('PowerSource');self.assertEqual(panel.table.rowCount(),1)
                self.assertEqual(panel.current_change.name,POWER);self.assertEqual(panel.current_change.kind,'equal');self.assertFalse(panel.apply_buttons[1].isEnabled())
                for ed in panel.previews:self.assertIn(POWER,ed.toPlainText());self.assertIn('&SIN_VeICCAN_ZCUL_SystemPowerSource',ed.toPlainText())
                panel.jump_b.click();self.assertEqual(w.views.currentIndex(),0)
        finally:
            w.docs=None;w.close();self.app.processEvents()

    def test_workbench_polish_and_preview(self):
        w=Main();w.resize(853,480);w.show();self.app.processEvents()
        try:
            if w.dark:w.toggle_theme()
            w.demo();self.wait(lambda:bool(w.docs) and not w.loading)
            panel=w.smart_panel
            self.assertTrue(w.menuBar().isHidden())
            self.assertTrue(w.path_panel.isHidden())
            self.assertEqual(w.views.currentIndex(),1)
            self.assertTrue(w.hunks.isHidden())
            self.assertEqual(panel.filter.currentIndex(),5)
            self.assertLessEqual(w.width(),900)
            self.assertFalse(w.scan_button.icon().isNull())
            self.assertFalse(panel.table.showGrid())
            self.assertTrue(hasattr(panel.previews[0],'preview_highlighter'))
            row=next(i for i,c in enumerate(panel.entries) if 'SystemPowerSource' in c.name)
            panel.table.setCurrentCell(row,0);self.app.processEvents()
            output=os.environ.get('CODECOMPARE_PREVIEW_DIR')
            def capture(name):
                self.app.processEvents()
                if output:
                    dest=Path(output);dest.mkdir(parents=True,exist_ok=True)
                    self.assertTrue(w.grab().save(str(dest/(name+'.png'))))
            capture('CodeCompare-compact-light')
            height=panel.previews[0].height();panel.toggle_list.click();self.app.processEvents()
            self.assertTrue(panel.table.isHidden())
            self.assertGreater(panel.previews[0].height(),height)
            capture('CodeCompare-reading-light')
            panel.toggle_list.click();self.app.processEvents();self.assertFalse(panel.table.isHidden())
            w.toggle_focus();self.app.processEvents()
            self.assertTrue(w.side_panel.isHidden());self.assertTrue(panel.table.isHidden())
            w.toggle_focus();self.app.processEvents()
            self.assertFalse(w.side_panel.isHidden());self.assertFalse(panel.table.isHidden())
            w.resize(1280,720);w.toggle_theme();self.app.processEvents()
            capture('CodeCompare-workbench-dark')
            w.views.setCurrentIndex(0);self.app.processEvents()
            self.assertFalse(w.hunks.isHidden())
            capture('CodeCompare-position-dark')
        finally:
            w.docs=None;w.close();self.app.processEvents()

if __name__=='__main__':unittest.main()
