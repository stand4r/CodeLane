"""Capture real IDE feature scenes using an isolated temporary demo workspace."""
import os,sys,json,tempfile,subprocess
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='windows'
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from PyQt6 import QtWidgets,QtCore,QtGui,QtTest
from app.application import ApplicationManager
from app.main_window import ModernMainWindow
from app.styling import setup_application_style
import imageio_ffmpeg
import time
OUT=ROOT/'media'/'interactive-overview'/'scenes';OUT.mkdir(parents=True,exist_ok=True)
DEMO=Path(tempfile.mkdtemp(prefix='Kvelyra-showcase-'))
CODE='''"""A small service, built in Kvelyra."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable


@dataclass(frozen=True)
class Product:
    name: str
    price: Decimal
    quantity: int = 1

    @property
    def subtotal(self) -> Decimal:
        return self.price * self.quantity


def checkout(products: Iterable[Product], discount: Decimal) -> Decimal:
    """Calculate an order total with a validated discount."""
    if not Decimal("0") <= discount <= Decimal("1"):
        raise ValueError("Discount must be between 0 and 1")

    subtotal = sum(item.subtotal for item in products)
    total = subtotal * (Decimal("1") - discount)
    return total.quantize(Decimal("0.01"))


if __name__ == "__main__":
    basket = [Product("Kvelyra notebook", Decimal("24.90"), 2)]
    print(f"Order total: {checkout(basket, Decimal('0.10'))}")
'''
TEST='''from decimal import Decimal
from checkout import Product, checkout


def test_discount():
    basket = [Product("Notebook", Decimal("10"), 2)]
    assert checkout(basket, Decimal("0.10")) == Decimal("18.00")


def test_empty_basket():
    assert checkout([], Decimal("0")) == Decimal("0.00")


def test_no_discount():
    basket = [Product("Notebook", Decimal("12.50"))]
    assert checkout(basket, Decimal("0")) == Decimal("12.50")
'''
(DEMO/'checkout.py').write_text(CODE,'utf-8');(DEMO/'test_checkout.py').write_text(TEST,'utf-8')
(DEMO/'README.md').write_text('# Launchpad\n\nНебольшой проект. Полный цикл разработки.\n\n## Возможности\n\n- Типизированная модель заказа\n- Проверка скидки\n- Автоматические тесты\n\n```python\npython checkout.py\npython -m pytest -q\n```\n','utf-8')
(DEMO/'config.json').write_text('{"project": "Launchpad", "theme": "dark", "tests": true}','utf-8')
(DEMO/'pytest.ini').write_text('[pytest]\ntestpaths = .\npython_files = test_*.py\n','utf-8')
subprocess.run(['git','init','-q',str(DEMO)],check=True)
subprocess.run(['git','-C',str(DEMO),'add','.'],check=True)
subprocess.run(['git','-C',str(DEMO),'-c','user.name=Demo','-c','user.email=demo@example.invalid','commit','-qm','Initial project'],check=True)
settings=DEMO/'settings.json';settings.write_text(json.dumps({'project_restore_last':False,'restore_session':False,'check_updates':False,'fontsize':16,'show_welcome':False,'animations_enabled':False}),'utf-8')
class CaptureWindow(ModernMainWindow):
 def _initialize_application(self):self.setWindowTitle('Kvelyra')
 def _maybe_check_updates(self):pass
 def _setup_tray_icon(self):pass
 def save_current_session(self,*a,**k):pass
app=QtWidgets.QApplication([]);app.setApplicationName('Kvelyra')
manager=ApplicationManager(str(ROOT),config_path=settings)
secret=os.environ.pop('KVELYRA_DEMO_DEEPSEEK_KEY','')
if secret:
 from utils.settings_manager import get_settings_manager
 sm=get_settings_manager()
 sm.settings.update(ai_api_key=secret,ai_provider_keys={'deepseek':secret},ai_model='deepseek-flash',ai_reasoning_effort='none',ai_show_reasoning=False,ai_temperature=0.3,ai_context_scope='project')
 # This isolated capture process keeps the supplied credential in memory only.
 sm.save_settings=lambda:True
 manager.settings=sm.get_all_settings()
setup_application_style(app,ROOT)
w=CaptureWindow(manager);w.resize(1280,672);w.show();QtTest.QTest.qWait(900)
record_log=open(OUT/'capture.log','wb')
record_start=time.monotonic()
recording=subprocess.Popen([imageio_ffmpeg.get_ffmpeg_exe(),'-y','-loglevel','error',
 '-f','gdigrab','-framerate','24','-draw_mouse','1','-i',f'hwnd=0x{int(w.winId()):x}',
 '-c:v','libx264','-preset','veryfast','-threads','2','-crf','16','-pix_fmt','yuv420p',
 '-movflags','+faststart',str(ROOT/'assets'/'kvelyra-showcase-live.mp4')],
 stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=record_log,
 creationflags=subprocess.CREATE_NO_WINDOW)
clip_mark=0.0
clips={}

def grab_scene():
 shot=w.grab()
 floating=app.activeModalWidget() or app.activePopupWidget()
 if floating and floating is not w:
  painter=QtGui.QPainter(shot)
  painter.fillRect(shot.rect(),QtGui.QColor(0,0,0,100))
  popup=floating.grab();ratio=shot.devicePixelRatio()
  painter.drawPixmap(int((shot.width()/ratio-popup.width()/popup.devicePixelRatio())/2),
                     int((shot.height()/ratio-popup.height()/popup.devicePixelRatio())/2),popup)
  painter.end()
 return shot

def snap(name):
 global clip_mark
 QtTest.QTest.qWait(650);app.processEvents()
 shot=w.grab()
 floating=app.activeModalWidget() or app.activePopupWidget()
 if floating and floating is not w:
  painter=QtGui.QPainter(shot)
  painter.fillRect(shot.rect(),QtGui.QColor(0,0,0,100))
  popup=floating.grab(); ratio=shot.devicePixelRatio()
  painter.drawPixmap(int((shot.width()/ratio-popup.width()/popup.devicePixelRatio())/2),int((shot.height()/ratio-popup.height()/popup.devicePixelRatio())/2),popup)
  painter.end()
 shot.save(str(OUT/(name+'.png')));print('captured',name,flush=True)
 clip_end=max(0,time.monotonic()-record_start-.15)
 clips[name]={'start':clip_mark,'end':clip_end}
 clip_mark=clip_end
from widgets.ProjectManager import ProjectConfig
w.project_handler.on_project_opened(ProjectConfig('Launchpad',str(DEMO),f'"{sys.executable}" checkout.py'))
QtTest.QTest.qWait(1800);snap('project')
w.file_manager.open_file(str(DEMO/'checkout.py'));QtTest.QTest.qWait(250)
editor=w.get_current_editor();print('editor',type(editor),flush=True)
editor.editor.setFont(QtGui.QFont('Cascadia Code',16))
for _ in range(7):
 editor.editor.verticalScrollBar().setValue(editor.editor.verticalScrollBar().value()+1)
 QtTest.QTest.qWait(100)
QtTest.QTest.qWait(400);editor.editor.verticalScrollBar().setValue(0);snap('editor')
editor.show_find_bar()
for letter in 'Decimal':
 editor.find_bar.find_input.insert(letter);QtTest.QTest.qWait(150)
snap('editor-find')
editor.find_bar.hide_bar()
# Actual multi-cursor selection with the editor's shortcut.
cur=editor.editor.textCursor();cur.setPosition(CODE.index('subtotal ='));cur.movePosition(QtGui.QTextCursor.MoveOperation.Right,QtGui.QTextCursor.MoveMode.KeepAnchor,8);editor.editor.setTextCursor(cur)
QtTest.QTest.keyClick(editor.editor,QtCore.Qt.Key.Key_D,QtCore.Qt.KeyboardModifier.ControlModifier);snap('editor-multicursor')
w.split_editor();w.file_manager.open_file(str(DEMO/'test_checkout.py'))
w._set_active_group(w.tab_widget);w.create_editor_tab(CODE,str(DEMO/'checkout.py'))
for group in w.editor_groups():
 for index in range(group.count()):
  tab=group.widget(index)
  if hasattr(tab,'editor') and hasattr(tab.editor,'document'):
   tab.editor.document().setModified(False)
snap('editor-split')
w.unsplit_editor();w.file_manager.open_file(str(DEMO/'checkout.py'))
w.show_ai_agent();QtTest.QTest.qWait(300)
w.ai_panel.input.setPlainText('Проверь @checkout.py: найди крайние случаи, предложи улучшения и добавь тесты.');snap('agent')
w.ai_panel.input.setPlainText('/');snap('agent-commands')
w.ai_panel.input.setPlainText('')
QtCore.QTimer.singleShot(500,lambda:(snap('agent-mcp'),app.activePopupWidget().close() if app.activePopupWidget() else None))
w.ai_panel._show_mcp()
team=w._find_special_tab('agentTeam')[0].currentWidget()
print('team attributes', [x for x in vars(team) if 'plan' in x],flush=True)
# Capture actual planner UI without creating or scheduling a job.
from widgets.AgentPlanner import AgentPlanner
planner=getattr(team,'planner',None)
if planner:
 QtCore.QTimer.singleShot(500,lambda:(snap('agent-planner'),app.activeModalWidget().reject() if app.activeModalWidget() else None))
 planner.edit()
if secret:
 w.show_ai_agent()
 prompt='Проверь checkout.py. Добавь в test_checkout.py один тест, проверяющий ValueError при скидке Decimal("1.5"). Не меняй checkout.py. Запусти pytest, затем кратко по-русски сообщи результат. Работай только в этом демопроекте.'
 w.ai_panel.input.clear()
 for letter in prompt:
  w.ai_panel.input.insertPlainText(letter);QtTest.QTest.qWait(18)
 snap('agent-request')
 w.ai_panel.input.clear();team.submit(prompt)
 import time
 began=time.monotonic();live=[]
 while team.busy and time.monotonic()-began<180:
  QtTest.QTest.qWait(1200)
  name=f'agent-live-{len(live):03d}'
  snap(name);live.append(name)
 if team.busy:
  team.stop();print('Agent reached capture time limit',flush=True)
 QtTest.QTest.qWait(1200);snap('agent-result')
 (OUT/'agent-run.json').write_text(json.dumps({'frames':live,'seconds':round(time.monotonic()-began,2),'completed':not team.busy,'answer':team._last_result},ensure_ascii=False,indent=2),'utf-8')
 # Verify the edited demo tests independently; no model text is treated as test evidence.
 result=subprocess.run([sys.executable,'-m','pytest','-q'],cwd=DEMO,capture_output=True,text=True)
 (OUT/'agent-test-evidence.txt').write_text(result.stdout+'\n'+result.stderr,'utf-8')
 print('Demo test exit:',result.returncode,flush=True)
 QtCore.QTimer.singleShot(500,lambda:app.activeModalWidget().accept() if app.activeModalWidget() else None)
 team.show_journals();snap('agent-journal')
w.file_manager.open_file(str(DEMO/'checkout.py'));w._handle_activity('git');snap('git')
w._handle_activity('explorer')
w.run_in_terminal_command(f'"{sys.executable}" -m pytest -q',str(DEMO));QtTest.QTest.qWait(2200);snap('terminal')
if w.terminal_visible:w.toggle_terminal();QtTest.QTest.qWait(400)
w.file_manager.open_markdown_file(str(DEMO/'README.md'));snap('markdown')
w.show_project_analysis();QtTest.QTest.qWait(1800);snap('analysis')
if secret:
 sm.settings['ai_api_key']='';sm.settings['ai_provider_keys']={}
w.action_open_settings();snap('settings')
w.action_open_extensions();snap('extensions')
w.file_manager.open_file(str(DEMO/'checkout.py'))
QtCore.QTimer.singleShot(500,lambda:(snap('templates'),app.activeModalWidget().reject() if app.activeModalWidget() else None))
w.action_new_file()
QtCore.QTimer.singleShot(500,lambda:(snap('commands'),app.activeModalWidget().reject() if app.activeModalWidget() else None))
w.show_command_palette()
(OUT/'capture-info.json').write_text(json.dumps({'workspace':str(DEMO),'source':'real PyQt6 widgets','agent':'real DeepSeek run' if secret else 'interface only; no model request'},ensure_ascii=False,indent=2),'utf-8')
print('DONE',flush=True)
recording.communicate(input=b'q',timeout=30);record_log.close()
assert recording.returncode==0, 'Live capture failed; see capture.log'
(OUT/'live-clips.json').write_text(json.dumps(clips,indent=2),'utf-8')
os._exit(0)

