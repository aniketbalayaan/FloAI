"""A long chat must stay scrolled to the newest message, without blank space."""
from common import *
QgsSettings().remove("floai")
iface, plugin = start_plugin(); d = plugin.dock; d._follow = True
from floai.mcp_server import Call
from floai.engines import LoginCheck
from floai.widgets import Speaker, UserBubble
from qgis.PyQt.QtGui import QColor, QPalette
shots = sys.argv[1] if len(sys.argv) > 1 else None
def shot(name):
    if shots: d.grab().save(os.path.join(shots, name + ".png"))
d.check.stop()  # this computer's own login does not matter here
d.setFixedWidth(420)
def pause(s):
    end = time.time() + s; spin(lambda: time.time() > end)
pause(.5); shot("welcome")
d._login_checked(LoginCheck.NO_PROGRAM, ""); pause(.3); assert d.setup is not None; shot("setup")
d._login_checked(LoginCheck.NO_LOGIN, ""); pause(.1)
d._login_checked(LoginCheck.READY, "Pro"); assert d.setup is None
d.welcome.hide()
d._add(UserBubble("Colour the sectors by department and tell me the total area")); d._add(Speaker())
calls = [Call("x", {}) for _ in range(5)]
for c, text in zip(calls, ("Looking at the project", "Reading layer Sectors", "Styling Sectors", "Saving Sectors (allowed automatically)")):
    d._step_started(c, text, "Layer: Sectors\nFile: C:/data/sectors.gpkg" if "Saving" in text else ""); d._step_done(c, "Styling" not in text)
d.steps.button.setChecked(True); d._reply_piece("I coloured **Sectors** by `department`. The total area is **1,234.5 ha**."); d._reply_break()
d._step_started(calls[4], "Running native:buffer", ""); d.input.setPlainText("Now label them with the sector number"); d.mode.set("auto"); pause(.3); shot("steps")
d._step_done(calls[4], True); d.input.clear()
for i in range(12):
    d._add(UserBubble("What is the residential area, and where is it?")); d._add(Speaker())
    a, b = Call("x", {}), Call("y", {})
    d._step_started(a, "Reading layer Sectors", ""); d._step_started(b, "Styling Sectors", "")
    d._step_done(a, True); d._step_done(b, i % 3 != 0)
    d._reply_piece("Reply %d: the total area of the **Residential** zone is 1,234.5 ha, and the longest village name in this list is quite long.\n\n| Zone | ha |\n|---|---|\n| A | 1 |\n\n- one\n- two: C:/a/very/long/path/that/cannot/break/at/all/and/keeps/going/and/going/file.geojson\n" % i)
    d._reply_break()
d._approval(Call("run_python", {}), "Run this Python code?", "Counts\n\nfor x in y:\n    print(x)", True)
d._approval(Call("save_layer", {}), "Save a new file?", "Layer: Sectors\nFile: C:/data/sectors.gpkg", False)
d._note("You have used 91% of your Claude 5-hour limit.")
pause(1)
last = d.messages.itemAt(d.messages.count() - 2).widget(); page = d.scroll.widget(); bar = d.scroll.verticalScrollBar()
print("page", page.height(), "content ends", last.geometry().bottom(), "scroll", bar.value(), bar.maximum())
shot("chat")
assert page.height() - last.geometry().bottom() < 30 and bar.value() == bar.maximum()
p = QPalette()
for role, c in ((QPalette.ColorRole.Window, "#2b2b2b"), (QPalette.ColorRole.Base, "#232323"), (QPalette.ColorRole.Text, "#eeeeee"), (QPalette.ColorRole.WindowText, "#eeeeee")):
    p.setColor(role, QColor(c))
app.setPalette(p); pause(.5); assert d.dark; shot("dark")
assert page.height() - last.geometry().bottom() < 30
print("UI PASSED", Qgis.QGIS_VERSION); plugin.unload(); sys.stdout.flush(); os._exit(0)
