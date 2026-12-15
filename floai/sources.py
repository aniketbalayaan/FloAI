"""What FloAI can draw on: the layers open in QGIS, and the folders and files the person added."""

import json
import os

from qgis.core import QgsProject, QgsProviderRegistry, QgsRasterLayer, QgsVectorLayer, QgsWkbTypes
from qgis.PyQt.QtWidgets import QFileDialog, QHBoxLayout, QListWidget, QPushButton, QVBoxLayout, QWidget

from .settings import save_setting, setting

MOST_LAYERS = 80  # listed with a message; the overview tool gives them all


# --- folders and files ------------------------------------------------------

def load():
    """The added folders and files, as a list of paths."""
    text = setting("sources")
    if text:
        try:
            return [p for p in json.loads(text) if isinstance(p, str) and p]
        except ValueError:
            return []
    old = setting("data_folder")  # versions before 0.4 had a single folder
    return [old] if old else []


def save(paths):
    unique = {}
    for path in paths:
        path = os.path.normpath(path.strip())
        unique.setdefault(os.path.normcase(path), path)
    save_setting("sources", json.dumps(list(unique.values()), ensure_ascii=False))


def add(paths):
    save(load() + [p for p in paths if p])


def choose_folder(parent):
    folder = QFileDialog.getExistingDirectory(parent, "Add a folder")
    return [folder] if folder else []


def choose_files(parent):
    from .tools import DATA_EXTENSIONS

    patterns = " ".join("*" + e for e in DATA_EXTENSIONS)
    files, _ = QFileDialog.getOpenFileNames(parent, "Add files", "", "GIS files (%s);;All files (*)" % patterns)
    return files


class SourceList(QWidget):
    """Edits the list in the settings window."""

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.setFixedHeight(110)
        self._add(load())
        box.addWidget(self.list)
        row = QHBoxLayout()
        for text, action in (("Add folder…", lambda: self._add(choose_folder(self))),
                             ("Add files…", lambda: self._add(choose_files(self))),
                             ("Remove", self._remove)):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, a=action: a())
            row.addWidget(button)
        row.addStretch()
        box.addLayout(row)

    def _add(self, paths):
        self.list.addItems([os.path.normpath(p) for p in paths])

    def _remove(self):
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))

    def paths(self):
        return [self.list.item(i).text() for i in range(self.list.count())]


# --- open layers ------------------------------------------------------------

def attach_layers():
    return setting("attach_layers", "yes") == "yes"


def layer_file(layer):
    """The file that a layer is read from, or "" if it is not a local file."""
    path = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source()).get("path") or ""
    return os.path.normpath(path) if path and os.path.isfile(path) else ""


def group_path(node):
    """The groups around a layer in the Layers panel, as "Outer / Inner"."""
    names = []
    parent = node.parent()
    while parent is not None and parent.parent() is not None:  # the root has no name
        names.insert(0, parent.name())
        parent = parent.parent()
    return " / ".join(names)


def selected_layers(iface):
    """The layers selected in the Layers panel, including those in selected groups."""
    return iface.layerTreeView().selectedLayersRecursive()


def project_context(iface):
    """Describes the open layers; it goes with the person's message."""
    def clean(text):  # names are data: keep them on one line and inside the block
        return " ".join(str(text).replace("<", "(").replace(">", ")").split())[:150]

    project = QgsProject.instance()
    selected = {layer.id() for layer in selected_layers(iface)}
    rows = []
    for node in project.layerTreeRoot().findLayers():
        layer = node.layer()
        if layer is None:
            continue
        parts = ['"%s"' % clean(layer.name())]
        if isinstance(layer, QgsVectorLayer):
            parts.append(QgsWkbTypes.displayString(layer.wkbType()))
        else:
            parts.append("raster" if isinstance(layer, QgsRasterLayer) else "other type")
        group = group_path(node)
        if group:
            parts.append('in group "%s"' % clean(group))
        parts.append("visible" if node.isVisible() else "hidden")
        if not layer.isValid():
            parts.append("broken source")
        if isinstance(layer, QgsVectorLayer) and layer.selectedFeatureCount():
            parts.append("%d features selected on the map" % layer.selectedFeatureCount())
        if layer.id() in selected:
            parts.append("SELECTED in the Layers panel")
        # Those the person is most likely working on come first if not all fit.
        rows.append((layer.id() not in selected, not node.isVisible(), " | ".join(parts)))
    if len(rows) > MOST_LAYERS:
        rows.sort(key=lambda row: row[:2])
    lines = ["<qgis_project>", "Project CRS: %s" % (project.crs().authid() or "not set"),
             "Open layers (%d):" % len(rows)] + ["- " + row[2] for row in rows[:MOST_LAYERS]]
    if len(rows) > MOST_LAYERS:
        lines.append("- and %d more; get_project_overview lists them all" % (len(rows) - MOST_LAYERS))
    added = load()
    if added:
        lines.append("Added folders and files, which find_data_files searches:")
        lines += ["- " + clean(path) for path in added]
    return "\n".join(lines + ["</qgis_project>"])
