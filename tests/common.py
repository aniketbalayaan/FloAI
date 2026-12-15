"""Starts the plugin in a QGIS session without the main window."""
import json, os, sys, tempfile, threading, time, urllib.request
from types import SimpleNamespace

from qgis.core import *
from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsLayerTreeView, QgsMapCanvas
from qgis.PyQt.QtCore import QCoreApplication, QEventLoop
from qgis.PyQt.QtWidgets import QMainWindow

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(os.path.dirname(ROOT), "yeida_data")
TEMP = tempfile.mkdtemp(prefix="floai_test_")

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = TEMP
app = QgsApplication([], True, TEMP)   # its own settings folder
QCoreApplication.setOrganizationName("FloAiTest")
QCoreApplication.setApplicationName("FloAiTest")
app.initQgis()
assert os.path.normpath(QgsApplication.qgisSettingsDirPath()).startswith(os.path.normpath(TEMP)), QgsApplication.qgisSettingsDirPath()
sys.path[:0] = [ROOT, QgsApplication.pkgDataPath() + "/python/plugins"]
from processing.core.Processing import Processing
Processing.initialize()


class Iface:
    def __init__(self):
        self.window = QMainWindow()
        self.canvas = QgsMapCanvas()
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
        self.window.setCentralWidget(self.canvas)
        self.window.resize(1100, 700)
        self.tree = QgsLayerTreeView()
        self.model = QgsLayerTreeModel(QgsProject.instance().layerTreeRoot())
        self.tree.setModel(self.model)
        self.bridge = QgsLayerTreeMapCanvasBridge(QgsProject.instance().layerTreeRoot(), self.canvas)
        self.bridge.setAutoSetupOnFirstLayer(False)
    def mainWindow(self): return self.window
    def mapCanvas(self): return self.canvas
    def activeLayer(self): return None
    def layerTreeView(self): return self.tree
    def addDockWidget(self, area, dock): self.window.addDockWidget(area, dock)
    def removeDockWidget(self, dock): self.window.removeDockWidget(dock)
    def addToolBarIcon(self, a): pass
    def removeToolBarIcon(self, a): pass
    def addPluginToMenu(self, m, a): pass
    def removePluginMenu(self, m, a): pass
    def registerMainWindowAction(self, a, keys): pass
    def unregisterMainWindowAction(self, a): pass


def spin(until, timeout=60):
    end = time.time() + timeout
    while not until():
        if time.time() > end:
            raise TimeoutError
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        time.sleep(0.005)


def start_plugin():
    import floai
    iface = Iface()
    plugin = floai.classFactory(iface)
    plugin.initGui()
    iface.window.show()
    return iface, plugin


def post(server, body, token=None, **headers):
    r = urllib.request.Request(server.url, json.dumps(body).encode(), {
        "Authorization": "Bearer " + (server.token if token is None else token),
        "Content-Type": "application/json", **headers})
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=120).read().decode()


def ask_tool(plugin, name, args, approve=None):
    """Calls a tool as Claude Code would. approve: None = must not ask."""
    out = {}
    def work():
        raw = post(plugin.dock.server, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": name, "arguments": args}})
        out["r"] = json.loads(raw.split("data: ", 1)[1])["result"]
    before = len(plugin.dock.cards)
    threading.Thread(target=work, daemon=True).start()
    spin(lambda: "r" in out or len(plugin.dock.cards) > before)
    if len(plugin.dock.cards) > before:
        if approve is None:
            raise AssertionError("asked for approval: " + name)
        card = list(plugin.dock.cards.values())[-1]
        out["card"] = card
        (card.allow if approve else card.deny).click()
        spin(lambda: "r" in out)
    elif approve is not None and not out["r"]["isError"]:
        raise AssertionError("did not ask for approval: " + name)
    c = out["r"]["content"][0]
    value = c.get("text", c)
    if isinstance(value, str) and value[:1] in "{[":
        try: value = json.loads(value)
        except ValueError: pass
    return out["r"]["isError"], value
