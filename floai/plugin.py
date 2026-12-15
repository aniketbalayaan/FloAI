from qgis.PyQt.QtCore import Qt

try:
    from qgis.PyQt.QtGui import QAction  # Qt 6 (QGIS 4)
except ImportError:
    from qgis.PyQt.QtWidgets import QAction  # Qt 5 (QGIS 3)


class FloAIPlugin:
    MENU = "FloAI"

    def __init__(self, iface):
        self.iface = iface
        self.dock = None
        self.action = None
        self.keys = []

    def initGui(self):
        from .dock import ChatDock
        from .widgets import icon

        picture = icon("chat")
        self.dock = ChatDock(self.iface)
        self.dock.setWindowIcon(picture)
        self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)

        self.action = QAction(picture, "FloAI", self.iface.mainWindow())
        self.action.setObjectName("floAiAction")
        self.action.setCheckable(True)
        self.action.setToolTip("Show or hide the FloAI chat panel")
        self.dock.setToggleVisibilityAction(self.action)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(self.MENU, self.action)

        # These work from anywhere in QGIS, and can be changed under Settings > Keyboard Shortcuts.
        self.keys = []
        for text, keys, run in (("FloAI: move between the map and the message box", "Ctrl+Alt+F", self.dock.toggle_focus),
                                ("FloAI: mention the selected layers", "Alt+K", self.dock.mention_selected)):
            action = QAction(text, self.iface.mainWindow())
            action.triggered.connect(lambda _=False, r=run: r())
            self.iface.registerMainWindowAction(action, keys)
            self.keys.append(action)

    def unload(self):
        for action in self.keys:
            self.iface.unregisterMainWindowAction(action)
            action.deleteLater()
        self.keys = []
        if self.action is not None:
            self.iface.removePluginMenu(self.MENU, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None
        if self.dock is not None:
            self.dock.shutdown()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
