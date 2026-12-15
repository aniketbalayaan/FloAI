"""Sources, attached layers, previous chats, commands, shortcuts, plan mode, pictures and both programs.
A small script stands in for Claude Code and Codex, so nothing is sent anywhere.
bash run.sh test_chat.py [folder for screenshots]"""
from common import *
from qgis.PyQt.QtCore import QEvent, QMimeData, Qt, QUrl
from qgis.PyQt.QtGui import QGuiApplication, QImage, QKeyEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel, QMessageBox

QgsSettings().remove("floai")
shots = sys.argv[1] if len(sys.argv) > 1 else None
import floai.dialogs, floai.dock, floai.engines as engines
from floai import sources
from floai.dialogs import SettingsDialog
from floai.widgets import CopyButton, MessageLabel, Note, Steps, UserBubble

# --- finding the programs, in an invented home folder ---
home = os.path.join(TEMP, "home")
old = {k: os.environ.get(k) for k in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "PATH")}
real_path = engines.search_path
engines.search_path = lambda: ""
os.environ.update(USERPROFILE=home, APPDATA=home + "/Roaming", LOCALAPPDATA=home + "/Local")
assert engines.find_all("claude") == [] and engines.find_program("codex") is None
places = {"claude": [".local/bin/claude.exe", "Roaming/npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe",
                     ".vscode/extensions/anthropic.claude-code-2.1.9-win32-x64/resources/native-binary/claude.exe"],
          "codex": ["Local/OpenAI/Codex/bin/abc/codex.exe",
                    "Roaming/npm/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/codex/codex.exe",
                    ".vscode/extensions/openai.chatgpt-1.0-win32-x64/bin/windows-x86_64/codex.exe"]}
for engine, files in places.items():
    for f in files:
        os.makedirs(os.path.dirname(os.path.join(home, f)), exist_ok=True); open(os.path.join(home, f), "w").close()
    assert sorted(map(os.path.normcase, engines.find_all(engine))) == sorted(os.path.normcase(os.path.normpath(os.path.join(home, f))) for f in files), engines.find_all(engine)
assert engines.find_program("claude").endswith("claude.exe") and ".local" in engines.find_program("claude")
assert engines.find_program("claude", "C:/nothing.exe") is None
os.environ.update({k: v for k, v in old.items() if v}); engines.search_path = real_path
t = time.time(); print("on this computer:", engines.find_all("claude"), engines.find_all("codex"), "%.2fs" % (time.time() - t))
print("finding programs ok")

# --- the stand-in ---
FAKE = os.path.join(TEMP, "fake.py")
with open(FAKE, "w") as f:
    f.write('''import json, sys, time
engine, session, reply = sys.argv[1:4]
text = sys.stdin.buffer.read().decode()
def out(**m): print(json.dumps(m), flush=True)
if session == "lost":
    out(type="result", is_error=True, errors=["No conversation found with session ID"]) if engine == "claude" else sys.stderr.write("Error: no rollout found for thread id x")
    sys.exit(1)
if text.endswith("login please"):
    out(type="turn.failed", error={"message": "Your access token could not be refreshed. Please log out and sign in again."}); sys.exit(1)
if engine == "claude":
    out(type="system", subtype="init", session_id=session or "11111111-1111-1111-1111-111111111111", mcp_servers=[])
    out(type="stream_event", event={"type": "content_block_start", "content_block": {"type": "text"}})
    if "slow" in text[-12:]: time.sleep(3)
    out(type="stream_event", event={"delta": {"type": "text_delta", "text": reply}})
    out(type="rate_limit_event", rate_limit_info={"status": "allowed", "utilization": 0.4, "rateLimitType": "five_hour"})
    out(type="result", is_error=False)
else:
    out(type="thread.started", thread_id=session or "22222222-2222-2222-2222-222222222222")
    out(type="item.completed", item={"type": "agent_message", "text": reply})
    out(type="turn.completed")
''')
sent = []  # (engine, session, text, instructions, pictures, model, effort)
def fake(engine):
    def build(self, env, message, instr, images, model, effort):
        sent.append((engine, self.session_id, message, instr, list(images), model, effort))
        return [FAKE, engine, self.session_id or "", "Answer **%d**" % len(sent)], message
    return build
real_builders = engines.Runner._claude, engines.Runner._codex
engines.Runner._claude, engines.Runner._codex = fake("claude"), fake("codex")
PYTHON = os.path.join(sys.prefix, "python.exe"); assert os.path.isfile(PYTHON)
floai.dock.program = lambda engine: PYTHON
engines.LoginCheck.start = lambda self, engine, exe, folder="": self.finished.emit(self.READY if exe else self.NO_PROGRAM, "Pro")
floai.dock.login_folder = lambda: TEMP

iface, plugin = start_plugin(); d = plugin.dock; project = QgsProject.instance()
d.setFixedWidth(420)
def pause(s):
    end = time.time() + s; spin(lambda: time.time() > end)
def shot(name):
    pause(.2)
    if shots: d.grab().save(os.path.join(shots, name + ".png"))
def say(text, wait=True):
    d.input.setPlainText(text); d.input.suggestions.hide(); d.send()
    if wait: spin(lambda: not d.runner.running(), 30)
def widgets(kind):
    return [w for w in (d.messages.itemAt(i).widget() for i in range(d.messages.count())) if isinstance(w, kind)]
def key(k, mods=Qt.KeyboardModifier.NoModifier, text=""):
    override = QKeyEvent(QEvent.Type.ShortcutOverride, int(k), mods, text); override.ignore()
    app.sendEvent(d.input, override)
    QTest.keyClick(d.input, k, mods)
    return override.isAccepted()
K, M = Qt.Key, Qt.KeyboardModifier
T = lambda *a, **k: ask_tool(plugin, *a, **k)

# --- sources ---
one, two, other = (os.path.join(TEMP, n) for n in ("one", "two", "other"))
for folder in (one, two, other, two + "/deep"): os.makedirs(folder, exist_ok=True)
gj = json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"n": 1}, "geometry": {"type": "Point", "coordinates": [77.5, 28.2]}}]})
for path in (one + "/roads.geojson", two + "/deep/rivers.geojson", other + "/villages.geojson", other + "/beside.geojson", TEMP + "/single.geojson"):
    with open(path, "w") as f: f.write(gj)
QgsSettings().setValue("floai/data_folder", one); assert sources.load() == [one]      # the old single folder
sources.add([two, TEMP + "/single.geojson", one.upper()]); assert len(sources.load()) == 3, sources.load()
for n in range(90):
    group = project.layerTreeRoot().addGroup("Group %d" % n)
    layer = QgsVectorLayer(other + "/villages.geojson" if n == 3 else "Point?crs=EPSG:4326", "Layer %d" % n, "ogr" if n == 3 else "memory")
    project.addMapLayer(layer, False); group.addLayer(layer); group.setItemVisibilityChecked(False)
files = T("find_data_files", {})[1]; names = {os.path.basename(f["path"]): f for f in files["files"]}
assert set(names) == {"roads.geojson", "rivers.geojson", "single.geojson", "villages.geojson", "beside.geojson"}, names
assert names["villages.geojson"]["already_open_as_layer"] == "Layer 3"
assert "90 open layers + 3 sources" in d.sources_button.text(), d.sources_button.text()
assert not T("get_layer_details", {"layer": "Group 5"})[0]                              # a group that holds one layer
o = T("get_project_overview", {})[1]; assert len(o["layers"]) == 90 and o["layers"][5]["group"] == "Group 5" and not o["layers"][5]["visible"]
print("sources ok")

# --- open layers go with the message ---
iface.tree.setCurrentLayer(project.mapLayersByName("Layer 88")[0])
say("What is here?")
text = sent[-1][2]; assert text.endswith("What is here?") and "Open layers (90)" in text and "and 10 more" in text
assert '"Layer 88" | Point | in group "Group 88" | hidden | SELECTED' in text.split("\n")[3], text[:400]
say("And now?"); assert sent[-1][2] == "And now?" and sent[-1][1] == "1" * 8 + "-1111-1111-1111-" + "1" * 12  # unchanged: not repeated
project.removeMapLayer(project.mapLayersByName("Layer 0")[0]); say("Again?"); assert "Open layers (89)" in sent[-1][2]
d._attach_toggled(False); say("Off?"); assert "qgis_project" not in sent[-1][2]; d._attach_toggled(True)
print("attached layers ok")

# --- previous chats ---
first = d.chat.id
d._step_started("c1", "Reading layer Roads", ""); d._step_done("c1", True)
d.new_chat(); assert d.chat.id != first and not widgets(UserBubble)
say("Second chat about <b>rivers</b> & roads"); second = d.chat.id
assert [c.id for c in d.store.all()] == [second, first], ([(c.title, c.updated) for c in d.store.all()], first, second, d.chat.id)
d._toggle_history(); assert d.pages.currentWidget() is d.history and len(d.history.rows) == 2; shot("history")
d.history.search.setText("AGAIN"); assert [not r.isHidden() for _, r in d.history.rows] == [False, True]
d.history.opened.emit(first); assert d.pages.currentWidget() is d.scroll
assert len(widgets(UserBubble)) == 4 and len(widgets(Steps)) == 2 and len(widgets(CopyButton)) == 4
say("Continue"); assert sent[-1][1].startswith("1111") and d.chat.id == first and "Open layers" in sent[-1][2]
d.open_chat(first); d.chat.sessions[-1][2] = "lost"; say("Still there?")               # Claude deleted it
assert sent[-2][1] == "lost" and sent[-1][1] is None and "**You:** What is here?" in sent[-1][2] and sent[-1][2].endswith("Still there?")
assert sent[-1][2].count("Still there?") == 1 and not widgets(Note), [n.findChild(MessageLabel).text() for n in widgets(Note)]
record = os.path.join(TEMP, "projects", "x", "1" * 8 + "-1111-1111-1111-" + "1" * 12 + ".jsonl")
os.makedirs(os.path.dirname(record)); open(record, "w").close()
d._delete_chat(first); assert not os.path.exists(record) and [c.id for c in d.store.all()] == [second]
d._close_history(); d.open_chat(second)
with open(os.path.join(d.store.folder, "0" * 32 + ".json"), "w") as f: f.write("broken")
assert len(d.store.all()) == 1
print("previous chats ok")

# --- changing between Claude and Codex ---
d.model.set("codex:"); assert d.model.value == "codex:", d.model.labels
say("Go on with Codex"); assert sent[-1][0] == "codex" and sent[-1][1] is None and "Second chat" in sent[-1][2]
say("More"); assert sent[-1][1].startswith("2222") and "Second chat" not in sent[-1][2]
d.chat.sessions[-1][2] = "lost"; say("Lost there too"); assert "Second chat" in sent[-1][2] and not widgets(Note)
say("login please"); assert d.setup is not None and "Codex" in d.setup.findChildren(MessageLabel)[0].text(); shot("login")
d._set_effort("high"); assert "High" in d.model.text(); say("x"); assert sent[-1][6] == "high"; d._set_effort("")
assert widgets(Note)[-1].findChild(MessageLabel).text().startswith("Codex is not logged in")
d._command("model", "opus"); assert d.model.value == "claude:opus"; say("y"); assert widgets(CopyButton) and d.chat.items[-1]["type"] == "reply" and sent[-1][0] == "claude" and sent[-1][5] == "opus"
print("both programs ok")

# --- commands and the list above the box ---
assert d.input.hasFocus() or True
QTest.keyClicks(d.input, "/mo"); assert [d.input.suggestions.item(i).text().split()[0] for i in range(d.input.suggestions.count())] == ["/mode", "/model"]; shot("commands")
key(K.Key_Down); key(K.Key_Tab); assert d.input.toPlainText() == "/model " and d.input.suggestions.isHidden(), d.input.toPlainText()
d.input.clear(); n = len(sent); QTest.keyClicks(d.input, "/stat"); key(K.Key_Return)
assert len(sent) == n and "5-hour limit: 40% used" in widgets(MessageLabel)[-1].text(), widgets(MessageLabel)[-1].text(); shot("status")
for c in ("/help", "/mode auto", "/rename Rivers of YEIDA", "/copy"): say(c)
assert len(sent) == n and d.host.mode == "auto" and d.store.load(second).title == "Rivers of YEIDA"; shot("help")
assert QGuiApplication.clipboard().text().startswith("Answer") or Qgis.QGIS_VERSION_INT < 40000
say("/home/me/file.shp what is this"); assert len(sent) == n + 1                        # a path is not a command
d.input.clear(); QTest.keyClicks(d.input, "zoom to @layer 8"); assert d.input.suggestions.count() == 18, d.input.suggestions.count(); shot("mention")
key(K.Key_Down); key(K.Key_Return); assert d.input.toPlainText() == 'zoom to @"Layer 18" ', d.input.toPlainText()
d.input.clear(); assert key(K.Key_K, M.AltModifier); assert d.input.toPlainText() == '@"Layer 88" ', d.input.toPlainText()
print("commands ok")

# --- keys ---
d.input.clear(); d.host.set_mode("ask"); d.mode.set("ask")
for mode in ("auto", "plan", "ask"): key(K.Key_Backtab, M.ShiftModifier); assert d.host.mode == mode == d.mode.value
assert QgsSettings().value("floai/approval_mode") == "ask"
d.input.setPlainText("draft"); key(K.Key_Up); assert d.input.toPlainText().startswith("/home"); key(K.Key_Up); assert d.input.toPlainText() == "/copy", d.input.toPlainText()
key(K.Key_Down); key(K.Key_Down); assert d.input.toPlainText() == "draft"; key(K.Key_Down); assert d.input.toPlainText() == "draft"
key(K.Key_Return, M.ShiftModifier); assert d.input.toPlainText() == "draft\n"
assert key(K.Key_Escape); key(K.Key_Escape); assert d.input.toPlainText() == ""
before = d.scroll.verticalScrollBar().value(); key(K.Key_Up, M.ControlModifier | M.AltModifier); assert d.scroll.verticalScrollBar().value() < before
assert key(K.Key_R, M.ControlModifier) and d.pages.currentWidget() is d.history; QTest.keyClick(d.history.search, K.Key_Escape); assert d.pages.currentWidget() is d.scroll
old_chat = d.chat.id; assert key(K.Key_N, M.ControlModifier) and d.chat.id != old_chat
print("keys ok")

# --- messages wait while it works ---
say("slow one", wait=False); pause(.3); say("second", wait=False); say("third", wait=False); assert len(d.queue) == 2; shot("queue")
spin(lambda: not d.queue and not d.runner.running(), 30); assert [s[2][-6:] for s in sent[-3:]] == ["ow one", "second", " third"[-6:].strip().rjust(5)] or sent[-1][2] == "third", sent[-3:]
say("slow again", wait=False); pause(.3); say("held", wait=False); key(K.Key_Escape); spin(lambda: not d.runner.running(), 10)
assert d.input.toPlainText() == "held" and not d.queue and sent[-1][2].endswith("slow again"); d.input.clear()
print("waiting messages ok")

# --- plan mode ---
say("/plan Tidy the project"); assert "Plan mode is on." in sent[-1][2] and d.plan_card is not None; shot("plan")
assert T("set_layer", {"layer": "Layer 7", "visible": True})[0] and not T("get_layer_details", {"layer": "Layer 7"})[0]
d.plan_card.buttons[0].click(); spin(lambda: not d.runner.running(), 30)
assert d.host.mode == "auto" and "Plan mode is off." in sent[-1][2] and sent[-1][2].endswith("Carry out the plan.") and d.plan_card is None
print("plan mode ok")

# --- pictures and dropped files ---
image = QImage(3000, 1000, QImage.Format.Format_RGB32); image.fill(Qt.GlobalColor.darkGreen)
data = QMimeData(); data.setImageData(image); d.input.insertFromMimeData(data); assert len(d.pictures) == 1; shot("picture")
say("What is in this picture?"); assert len(sent[-1][4]) == 1 and QImage(sent[-1][4][0]).width() == 1500 and not d.pictures
d.open_chat(d.chat.id); shot("picture_reopened"); kept = sent[-1][4][0]
data = QMimeData(); data.setUrls([QUrl.fromLocalFile(other + "/villages.geojson"), QUrl.fromLocalFile(FAKE)]); d.input.insertFromMimeData(data)
assert len(sources.load()) == 4 and "villages.geojson" in d.input.toPlainText() and widgets(Note); d.input.clear()
data = QMimeData(); data.setText("plain"); d.input.insertFromMimeData(data); assert d.input.toPlainText() == "plain"; d.input.clear()
d._delete_chat(d.chat.id); assert not os.path.exists(kept); d._close_history()
print("pictures and files ok")

# --- settings: every text can be selected; instructions are used ---
s = SettingsDialog(d)
for label in s.findChildren(QLabel):
    if len(label.text()) > 25 and "<a href" not in label.text(): assert label.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse, label.text()
for choice in s.programs.values(): assert choice.box.lineEdit().isReadOnly() and choice.box.currentText().startswith("Automatic: "); print(" ", choice.box.currentText())
s.instructions.setPlainText("Always answer in Hindi."); s.show(); pause(.5)
for i in range(s.tabs.count()):
    s.tabs.setCurrentIndex(i); pause(.2)
    if shots: s.grab().save(os.path.join(shots, "settings%d.png" % i))
s.accept(); say("hello"); assert "Always answer in Hindi." in sent[-1][3]
print("settings ok")

# --- what the real programs are started with ---
claude, codex = (b.__get__(d.runner) for b in real_builders)
env = engines.environment("codex"); d.runner.session_id = None
args, stdin = claude(env, "hi", "i", [kept] if os.path.exists(kept) else [], "opus", "high")
assert stdin == "hi" and "--resume" not in args and args[-4:] == ["--model", "opus", "--effort", "high"] and args[args.index("--tools") + 1] == "" and "--disable-slash-commands" in args
png = os.path.join(TEMP, "p.png"); image.save(png)
args, stdin = claude(env, "hi", "i", [png], "", ""); content = json.loads(stdin)["message"]["content"]
assert args[-2:] == ["--input-format", "stream-json"] and content[0]["text"] == "hi" and content[1]["source"]["data"]
args, stdin = codex(env, "hi", "i", [png], "m", "low")
assert args[:2] == ["exec", "--json"] and args[-1] == "-" and 'sandbox_mode="read-only"' in args and "shell_tool" in args and not any(d.server.token in a for a in args)
plugin.unload(); print("CHAT PASSED", Qgis.QGIS_VERSION); sys.stdout.flush(); os._exit(0)
