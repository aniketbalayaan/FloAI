"""One short real conversation with Claude. Uses a little of the plan's limit.
bash run.sh test_live.py [model, default claude:haiku]"""
from common import *
from qgis.PyQt.QtGui import QColor, QImage, QPainter
QgsSettings().remove("floai")
QgsSettings().setValue("floai/model", sys.argv[1] if len(sys.argv) > 1 else "claude:haiku")
iface, plugin = start_plugin(); d = plugin.dock
from floai.dialogs import login_folder
print("login folder:", login_folder(), "model:", d.model.value)
for name, file in (("Sector_Boundary", "YEIDA/AdminBoundaries/01_Sector_Boundary.geojson"), ("Scheme_Boundary", "YEIDA/AdminBoundaries/02_Scheme_Boundary.geojson")):
    path = os.path.join(DATA, file)
    if not os.path.isfile(path): path = next(os.path.join(b, f) for b, _, fs in os.walk(DATA) for f in fs if name.lower() in f.lower() and f.endswith(".geojson"))
    layer = QgsVectorLayer(path, name, "ogr"); QgsProject.instance().addMapLayer(layer, False)
    QgsProject.instance().layerTreeRoot().addGroup("Group of " + name).addLayer(layer)

def turn(text):
    t = time.time(); d.input.setPlainText(text); d.input.suggestions.hide(); d.send()
    spin(lambda: d.cards or not d.runner.running(), 300); assert not d.cards, "asked for approval"
    print("\n>>> %s (%.0f s)" % (text, time.time() - t))
    for item in d.chat.items[d.turn_start + 1:]: print("  ", item)
    assert d.chat.items[-1]["type"] == "reply", d.chat.items[-1]
    return d.chat.items[-1]["text"]

turn('How many features does @"Scheme_Boundary" have? Answer with the number and remember the code word TULIP.')
picture = QImage(300, 120, QImage.Format.Format_RGB32); picture.fill(QColor("yellow"))
p = QPainter(picture); f = p.font(); f.setPixelSize(60); p.setFont(f); p.drawText(20, 80, "4827"); p.end()
first = d.chat.id; d.new_chat(); d.open_chat(first); d._attach_picture(picture)
a = turn("What was the code word, and what number and background colour are in this picture?")
assert "TULIP" in a.upper() and "4827" in a and "yellow" in a.lower()
d.host.set_mode("plan")
a = turn("Hide the sector layer."); assert d.plan_card is not None
assert QgsProject.instance().layerTreeRoot().findLayer(QgsProject.instance().mapLayersByName("Sector_Boundary")[0].id()).isVisible()
d.plan_card.buttons[0].click(); spin(lambda: not d.runner.running(), 200); print("  ", d.chat.items[-1])
assert not QgsProject.instance().layerTreeRoot().findLayer(QgsProject.instance().mapLayersByName("Sector_Boundary")[0].id()).isVisible()
print("limits:", d.runner.limits); d._delete_chat(first)   # leaves nothing behind
plugin.unload(); print("LIVE PASSED"); sys.stdout.flush(); os._exit(0)
