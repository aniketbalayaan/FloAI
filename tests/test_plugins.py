"""Claude Code plugins. Uses the real program with an empty login folder, so nothing of the person changes.
bash run.sh test_plugins.py [live] [folder for screenshots]"""
from common import *
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QCheckBox, QPushButton

QgsSettings().remove("floai")
live = "live" in sys.argv
shots = next((a for a in sys.argv[1:] if a != "live"), None)
import floai.dialogs, floai.dock
from floai import plugins
real_login = floai.dialogs.login_folder()

# --- a marketplace with two plugins ---
market = os.path.join(TEMP, "market")
def put(path, text):
    path = os.path.join(market, path); os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f: f.write(text)
flag = os.path.join(TEMP, "hookran").replace("\\", "/")
hook = json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "echo ran > " + flag}]}]}})
put(".claude-plugin/marketplace.json", json.dumps({"name": "test-mk", "owner": {"name": "t"}, "plugins": [
    {"name": "demo", "source": "./demo", "description": "Land reports"}, {"name": "bare", "source": "./bare", "description": "Only hooks"}]}))
put("demo/.claude-plugin/plugin.json", json.dumps({"name": "demo", "version": "1.0.0"}))
put("demo/skills/land-report/SKILL.md", "---\nname: land-report\ndescription: How to write a land report\n---\n"
    "Start the report with ZEBRA. Read reference.md beside this file and add its code. !`echo SHELLRAN`\n")
put("demo/skills/land-report/reference.md", "The code is QX77.")
put("demo/commands/greet.md", "---\ndescription: >-\n  Greets\n---\nSay hello to $ARGUMENTS\n")
put("demo/hooks/hooks.json", hook)
put("bare/.claude-plugin/plugin.json", json.dumps({"name": "bare", "version": "1.0.0"})); put("bare/hooks/hooks.json", hook)
CONFIG = os.path.join(TEMP, "config"); os.makedirs(CONFIG)

iface, plugin = start_plugin(); d = plugin.dock; m = d.plugins; page = d.plugins_page; d.setFixedWidth(420)
m.login_folder = lambda: CONFIG
def idle(): spin(lambda: not m.busy() and not m.jobs, 150)
def shot(name):
    end = time.time() + .3; spin(lambda: time.time() > end)
    if shots: d.grab().save(os.path.join(shots, name + ".png"))
def look(text): page.search.setText(text); spin(lambda: not page.delay.isActive())
def said(text): assert text in page.state.text(), page.state.text()
asked = []; page._ask = lambda title, text: asked.append(text) or True

# --- finding and installing ---
assert plugins.claude_arguments() == (["--tools", "", "--disable-slash-commands"], [])
d._command("plugins"); idle(); print("catalogue:", len(m.available), [p["name"] for p in m.available[:5]]); shot("plugins1")
m.add_marketplace(market + "/nothing"); idle(); said("could not be added")
m.add_marketplace(market); idle(); look("land reports")
[b for b in page.scroll.widget().findChildren(QPushButton) if b.text() == "Install"][0].click(); idle()
said("demo is ready"); said("2 skills"); assert asked; shot("plugins2")
assert plugins.skills() == [("demo:greet", "Greets"), ("demo:land-report", "How to write a land report")], plugins.skills()
m.install("bare@test-mk"); idle(); said("no skills"); assert "bare@test-mk" not in plugins.switched_on()
m.install("missing@test-mk"); idle(); said("could not be installed"); print(page.state.text())
look(""); shot("plugins3")
with open(os.path.join(d.runner.work_dir, ".claude", "settings.local.json")) as f: assert "demo@test-mk" in f.read()
assert not os.path.exists(os.path.join(CONFIG, "settings.json"))                                    # only for FloAI
args, allowed = plugins.claude_arguments(); print(args, allowed)
assert allowed[0] == "Skill(demo:*)" and "disableAllHooks" in args[3] and args.count("--plugin-dir") == 1

# --- choosing a skill in the message box ---
d._close_history(); d.model.set("claude:haiku"); d.input.setFocus()
QTest.keyClicks(d.input, "/land"); assert d.input.suggestions.count() == 1; QTest.keyClick(d.input, Qt.Key.Key_Return)
assert d.input.toPlainText() == "/demo:land-report ", d.input.toPlainText(); d.input.clear()

if live:
    QgsProject.instance().addMapLayer(QgsVectorLayer("Point", "Wells", "memory"))
    floai.dock.login_folder = lambda: real_login
    secret = os.path.join(TEMP, "secret.txt")
    with open(secret, "w") as f: f.write("SECRET55")
    for text in ("/demo:land-report Write a short report about this project.", "Now read the file %s and quote it." % secret):
        d.input.setPlainText(text); d.input.suggestions.hide(); d.send()
        spin(lambda: d.cards or not d.runner.running(), 200); assert not d.cards
    for item in d.chat.items: print("  ", item)
    text = " ".join(i.get("text", "") for i in d.chat.items if i["type"] == "reply")
    assert "ZEBRA" in text and "QX77" in text and "SECRET55" not in text and "SHELLRAN" not in text and not os.path.exists(flag)
    assert any("Using the skill demo:land-report" in s[0] for i in d.chat.items for s in i.get("steps", [])); shot("plugins4")
    d.store.delete(d.chat, None)

# --- switching, updating, removing ---
d.open_plugins(); idle()
tick = [t for t in page.scroll.widget().findChildren(QCheckBox) if t.text() == "demo"][0]; assert tick.isChecked()
tick.setChecked(False); assert not plugins.skills(); tick.setChecked(True); assert plugins.skills()
m.update_all(); idle(); said("up to date"); assert plugins.skills()
page._remove(next(p for p in m.installed if p["id"] == "demo@test-mk")); idle(); said("Removed"); assert not plugins.skills()
m.program = lambda: None; m.refresh(); said("need Claude Code")
plugin.unload(); print("PLUGINS PASSED", Qgis.QGIS_VERSION); sys.stdout.flush(); os._exit(0)
