"""The QGIS tools that the assistant can call.

Each tool runs on the main thread and returns a result, or a Background/OnMain
step (see mcp_server). APPROVALS says when the person must agree first.
"""

import base64
import contextlib
import io
import math
import os
import traceback
from datetime import date, datetime, time

from qgis.core import (
    Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsClassificationEqualInterval,
    QgsClassificationJenks, QgsClassificationQuantile, QgsCoordinateReferenceSystem,
    QgsCoordinateTransform, QgsDistanceArea, QgsExpression, QgsExpressionContext,
    QgsExpressionContextUtils, QgsFeatureRequest, QgsField, QgsGraduatedSymbolRenderer,
    QgsMapLayer, QgsPalLayerSettings, QgsProcessingAlgRunnerTask,
    QgsProcessingFeatureSourceDefinition, QgsProcessingFeedback, QgsProcessingUtils, QgsProject,
    QgsProviderRegistry, QgsProviderSublayerDetails, QgsRasterLayer, QgsRendererCategory,
    QgsSingleSymbolRenderer, QgsStyle, QgsSymbol, QgsVectorFileWriter, QgsVectorLayer,
    QgsVectorLayerFeatureSource, QgsVectorLayerSimpleLabeling, QgsWkbTypes,
)
from qgis.PyQt.QtCore import NULL, QBuffer, QDate, QDateTime, QIODevice, QMetaType, Qt, QTime
from qgis.PyQt.QtGui import QColor

from . import sources
from .mcp_server import PENDING, Background, OnMain, ToolError

DATA_EXTENSIONS = (".geojson", ".gpkg", ".shp", ".kml", ".kmz", ".gml", ".csv", ".tif", ".tiff",
                   ".vrt", ".dxf", ".tab", ".fgb", ".parquet", ".sqlite", ".img", ".jp2", ".ecw")
EXPORT_DRIVERS = {".gpkg": "GPKG", ".geojson": "GeoJSON", ".shp": "ESRI Shapefile",
                  ".csv": "CSV", ".kml": "KML", ".fgb": "FlatGeobuf"}

# Only selects or reads, so it may run without asking although it has no output.
AUTO_RUN = {"native:selectbylocation", "native:selectwithindistance", "native:rasterlayerproperties"}
# Reaches the network or runs arbitrary code.
ASK_WORDS = ("download", "http", "geocod", "sql", "python", "url", "package")


# --- helpers --------------------------------------------------------------

def is_null(v):
    return v is None or v == NULL


def plain(v):
    """A value that can go into JSON."""
    if is_null(v):
        return None
    if isinstance(v, (bool, int)):
        return v
    if isinstance(v, float):
        return round(v, 6) if math.isfinite(v) else None
    if isinstance(v, (QDate, QDateTime, QTime)):
        return v.toString(Qt.DateFormat.ISODate)
    if isinstance(v, (date, datetime, time)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v[:50]]
    if isinstance(v, dict):
        return {str(k): plain(x) for k, x in list(v.items())[:50]}
    text = str(v)
    return text if len(text) <= 300 else text[:300] + "..."


def find_layer(ref, vector=False):
    layers = QgsProject.instance().mapLayers()
    layer = layers.get(ref)
    if layer is None:
        same = [x for x in layers.values() if x.name().strip().casefold() == str(ref).strip().casefold()]
        if len(same) > 1:
            raise ToolError("Several layers are called '%s'. Use an id instead: %s" % (
                ref, ", ".join(x.id() for x in same)))
        if not same:  # a group with this name that holds one layer
            group = QgsProject.instance().layerTreeRoot().findGroup(str(ref))
            same = [n.layer() for n in group.findLayers() if n.layer() is not None] if group is not None else []
            if len(same) > 1:
                raise ToolError("'%s' is a group. Its layers: %s" % (ref, ", ".join(x.name() for x in same)))
        if not same:
            raise ToolError("There is no layer '%s'. Layers: %s" % (
                ref, ", ".join(x.name() for x in layers.values()) or "none"))
        layer = same[0]
    if not layer.isValid():
        raise ToolError("Layer '%s' is broken (its data source cannot be opened)." % layer.name())
    if vector and not isinstance(layer, QgsVectorLayer):
        raise ToolError("Layer '%s' is not a vector layer." % layer.name())
    return layer


def local_path(path):
    if not isinstance(path, str) or not path.strip():
        raise ToolError("Give a full file path.")
    path = os.path.expanduser(path.strip())
    if is_remote(path) or not os.path.isabs(path):
        raise ToolError("Give a full path on this computer, such as C:/data/file.gpkg.")
    return os.path.normpath(path)


def is_remote(value):
    """True if any text in value points to the network or a GDAL virtual source."""
    if isinstance(value, dict):
        return any(is_remote(x) for x in value.values())
    if isinstance(value, (list, tuple)):
        return any(is_remote(x) for x in value)
    if not isinstance(value, str):
        return False
    v = value.strip().lower()
    return "://" in v or "/vsi" in v or v.startswith(("\\\\", "//")) or "url=" in v or "host=" in v


def crs_info(crs):
    return "%s (%s)" % (crs.authid() or "custom", crs.description()) if crs.isValid() else "not set"


def layer_summary(layer):
    info = {"id": layer.id(), "name": layer.name(), "crs": crs_info(layer.crs())}
    if isinstance(layer, QgsVectorLayer):
        info.update(type="vector", geometry=QgsWkbTypes.displayString(layer.wkbType()),
                    features=layer.featureCount())
        if layer.selectedFeatureCount():
            info["selected"] = layer.selectedFeatureCount()
        if layer.subsetString():
            info["filter"] = layer.subsetString()
        if layer.isEditable():
            info["in_edit_mode"] = True
        if layer.isTemporary():
            info["temporary"] = True
    elif isinstance(layer, QgsRasterLayer):
        info.update(type="raster", size=[layer.width(), layer.height()], bands=layer.bandCount())
    else:
        info["type"] = str(layer.type())
    if not layer.isValid():
        info["broken"] = True
    return info


class Evaluator:
    """Filters a vector layer and evaluates columns. Build it on the main
    thread; rows() may then run on a worker thread."""

    def __init__(self, layer, filter_text="", columns=()):
        project = QgsProject.instance()
        self.source = QgsVectorLayerFeatureSource(layer)
        self.context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
        self.context.setFields(layer.fields())
        self.measure = QgsDistanceArea()
        self.measure.setSourceCrs(layer.crs(), project.transformContext())
        ellipsoid = project.ellipsoid()
        self.measure.setEllipsoid(ellipsoid if ellipsoid and ellipsoid != "NONE" else "EPSG:7030")
        self.filter = self._expression(filter_text) if filter_text else None
        self.columns = [self._expression(c) for c in columns]

    def _expression(self, text):
        exp = QgsExpression(str(text))
        if exp.hasParserError():
            raise ToolError("The expression %s is not valid: %s" % (text, exp.parserErrorString().strip()))
        exp.setGeomCalculator(self.measure)
        exp.setAreaUnits(Qgis.AreaUnit.SquareMeters)
        exp.setDistanceUnits(Qgis.DistanceUnit.Meters)
        fields = self.context.fields()
        unknown = [c for c in exp.referencedColumns()
                   if c != QgsFeatureRequest.ALL_ATTRIBUTES and fields.lookupField(c) < 0]
        if unknown:
            raise ToolError("Unknown field(s) %s in %s. Text values need 'single quotes'. Fields: %s" % (
                ", ".join(unknown), text, ", ".join(f.name() for f in fields)))
        if not exp.prepare(self.context):
            raise ToolError("The expression %s failed: %s" % (text, exp.evalErrorString()))
        return exp

    def _value(self, exp):
        value = exp.evaluate(self.context)
        if exp.hasEvalError():
            raise ToolError("The expression %s failed: %s" % (exp.expression(), exp.evalErrorString()))
        return value

    def rows(self, call=None):
        """Yields (feature, column values) for each matching feature."""
        for i, feature in enumerate(self.source.getFeatures(QgsFeatureRequest())):
            if call is not None and i % 500 == 0:
                call.check()
            self.context.setFeature(feature)
            if self.filter is not None:
                keep = self._value(self.filter)
                if is_null(keep) or not keep:
                    continue
            yield feature, [self._value(c) for c in self.columns]


def count_arg(args, key, default, most):
    return max(1, min(int(args.get(key) or default), most))


# --- looking --------------------------------------------------------------

def get_project_overview(host, args):
    project = QgsProject.instance()
    names = [layer.name().casefold() for layer in project.mapLayers().values()]
    layers = []
    for node in project.layerTreeRoot().findLayers():
        layer = node.layer()
        if layer is None:
            continue
        info = layer_summary(layer)
        info["crs"] = layer.crs().authid()
        if names.count(layer.name().casefold()) == 1:
            del info["id"]  # the name is enough; projects can have many layers
        group = sources.group_path(node)
        if group:
            info["group"] = group
        info["visible"] = node.isVisible()
        layers.append(info)
    active = host.iface.activeLayer()
    canvas = host.iface.mapCanvas()
    return {"project_file": project.fileName() or "not saved", "project_crs": crs_info(project.crs()),
            "active_layer": active.name() if active is not None else None,
            "map_extent": canvas.extent().toString(2), "map_scale": round(canvas.scale()),
            "added_sources": sources.load(), "layers": layers}


def get_layer_details(host, args):
    layer = find_layer(args["layer"])
    info = layer_summary(layer)
    info["source"] = layer.publicSource()
    info["extent"] = layer.extent().toString(4)
    if isinstance(layer, QgsRasterLayer):
        info["pixel_size"] = [layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()]
        info["band_names"] = [layer.bandName(i) for i in range(1, layer.bandCount() + 1)]
        return info
    if not isinstance(layer, QgsVectorLayer):
        return info
    renderer = layer.renderer()
    info["style"] = renderer.type() if renderer is not None else None
    samples = []
    for feature in layer.getFeatures(QgsFeatureRequest().setLimit(count_arg(args, "sample_rows", 3, 20))):
        samples.append([plain(v) for v in feature.attributes()])
    info["fields"] = [{"name": f.name(), "type": f.typeName(), "samples": [row[i] for row in samples]}
                      for i, f in enumerate(layer.fields())]
    return info


def query_features(host, args):
    layer = find_layer(args["layer"], vector=True)
    columns = args.get("columns") or [QgsExpression.quotedColumnRef(f.name()) for f in layer.fields()]
    labels = args.get("columns") or [f.name() for f in layer.fields()]
    limit = count_arg(args, "limit", 20, 200)
    order = args.get("order_by")
    ev = Evaluator(layer, args.get("filter"), columns + ([order] if order else []))

    def sort_key(row):
        v = plain(row[1][-1])
        number = isinstance(v, (int, float))
        return v is not None, number, v if number else 0, "" if number or v is None else str(v)

    def work(call):
        rows, total = [], 0
        for feature, values in ev.rows(call):
            total += 1
            if order or len(rows) < limit:
                rows.append((feature.id(), values))
        if order:
            rows.sort(key=sort_key, reverse=bool(args.get("descending")))
            rows = [(fid, values[:-1]) for fid, values in rows[:limit]]
        return {"matching_features": total, "returned": len(rows), "columns": ["feature_id"] + labels,
                "rows": [[fid] + [plain(v) for v in values] for fid, values in rows]}
    return Background(work)


def summarize_layer(host, args):
    layer = find_layer(args["layer"], vector=True)
    group = args.get("group_by")
    measures = args.get("measures") or []
    for m in measures:
        if not isinstance(m, dict) or not m.get("expression") \
                or m.get("function") not in ("sum", "min", "max", "mean", "count_distinct"):
            raise ToolError("Each measure needs an expression and a function: sum, min, max, mean or count_distinct.")
    ev = Evaluator(layer, args.get("filter"), [m["expression"] for m in measures] + ([group] if group else []))

    def reduce(m, vs):
        if m["function"] == "count_distinct":
            return len(vs)
        if m["function"] == "sum":
            return plain(math.fsum(vs))
        if not vs:
            return None
        if m["function"] == "mean":
            return plain(math.fsum(vs) / len(vs))
        return plain(min(vs) if m["function"] == "min" else max(vs))

    def work(call):
        groups = {}
        for _, values in ev.rows(call):
            key = plain(values[-1]) if group else None
            key = str(key) if isinstance(key, (list, dict)) else key
            entry = groups.setdefault(
                key, [0] + [set() if m["function"] == "count_distinct" else [] for m in measures])
            entry[0] += 1
            for i, m in enumerate(measures):
                v = values[i]
                if is_null(v):
                    continue
                if m["function"] == "count_distinct":
                    entry[i + 1].add(str(plain(v)))
                elif isinstance(v, (int, float)):
                    if math.isfinite(v):
                        entry[i + 1].append(v)
                elif m["function"] in ("sum", "mean"):
                    raise ToolError("%s gives text, not numbers. Convert it with to_real()." % m["expression"])
                else:
                    entry[i + 1].append(plain(v))

        ranked = sorted(groups.items(), key=lambda g: -g[1][0])
        rows = []
        for key, entry in ranked[:count_arg(args, "limit", 50, 300)]:
            row = {"group": key} if group else {}
            row["count"] = entry[0]
            for i, m in enumerate(measures):
                row["%s(%s)" % (m["function"], m["expression"])] = reduce(m, entry[i + 1])
            rows.append(row)
        answer = {"matching_features": sum(g[0] for g in groups.values()), "results": rows}
        if group:
            answer.update(groups=len(groups), groups_returned=len(rows))
        return answer
    return Background(work)


def capture_map(host, args):
    canvas = host.iface.mapCanvas()
    canvas.waitWhileRendering()
    image = canvas.grab().toImage()
    if max(image.width(), image.height()) > 1000:
        image = image.scaled(1000, 1000, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ToolError("The map could not be captured.")
    return {"_image": base64.b64encode(bytes(buffer.data())).decode()}


def find_data_files(host, args):
    words = args.get("search", "").casefold().replace("_", " ").split()
    added = sources.load()
    folders = [f for f in added + [QgsProject.instance().homePath()] if f and os.path.isdir(f)]
    folders = list(dict.fromkeys(os.path.normpath(f) for f in folders))
    files = [f for f in added if os.path.isfile(f)]
    missing = [f for f in added if not os.path.exists(f)]
    open_files = {}  # file -> name of the layer that shows it
    if sources.attach_layers():
        for layer in QgsProject.instance().mapLayers().values():
            path = sources.layer_file(layer)
            if path:
                open_files[os.path.normcase(path)] = layer.name()
                files.append(path)
    # Beside the open layers, only the folder itself: it may be a large one, such as Downloads.
    beside = sorted({os.path.dirname(f) for f in files})
    if not folders and not files:
        raise ToolError("There is nothing to search. Ask the person to add a folder or files with the sources button "
                        "above the message box, or to give the full path of a file.%s" % (
                            " These added sources no longer exist: " + ", ".join(missing) if missing else ""))

    def fits(path, text):
        text = text.casefold().replace("_", " ")
        return path.lower().endswith(DATA_EXTENSIONS) and all(w in text for w in words)

    def work(call):
        found, seen, cut = [f for f in files if fits(f, f)], 0, False
        for folder in beside:
            call.check()
            try:
                found += [e.path for e in os.scandir(folder) if e.is_file() and fits(e.path, e.name)]
            except OSError:
                continue
        for folder in folders:
            for base, dirs, names in os.walk(folder):
                call.check()
                dirs[:] = [x for x in dirs if not x.startswith((".", "__"))]
                for name in names:
                    seen += 1
                    path = os.path.join(base, name)
                    if fits(path, os.path.relpath(path, folder)):
                        found.append(path)
                if seen > 50000:
                    cut = True
                    break
        found = sorted({os.path.normcase(p): p for p in found}.values())
        rows = []
        for path in found[:80]:
            row = {"path": path, "kb": round(os.path.getsize(path) / 1024, 1)}
            if os.path.normcase(path) in open_files:
                row["already_open_as_layer"] = open_files[os.path.normcase(path)]
            rows.append(row)
        answer = {"searched": folders, "also_looked_beside": beside, "matches": len(found),
                  "search_incomplete": cut, "files": rows}
        if missing:
            answer["added_sources_that_no_longer_exist"] = missing
        return answer
    return Background(work)


# --- changing the view ----------------------------------------------------

def add_layer(host, args):
    path = local_path(args["path"])
    if not os.path.exists(path):
        raise ToolError("There is no file %s" % path)
    parts = QgsProviderRegistry.instance().querySublayers(path, Qgis.SublayerQueryFlag.ResolveGeometryType)
    if not parts:
        raise ToolError("QGIS cannot read %s, or the file holds no data." % path)
    names = ", ".join(p.name() for p in parts)
    wanted = args.get("sublayer")
    if wanted:
        parts = [p for p in parts if p.name() == wanted]
    if len(parts) != 1:
        raise ToolError("Choose one sublayer of this file: " + names)
    options = QgsProviderSublayerDetails.LayerOptions(QgsProject.instance().transformContext())
    layer = parts[0].toLayer(options)
    if layer is None or not layer.isValid():
        raise ToolError("QGIS cannot open %s" % path)
    layer.setName(args.get("name") or wanted or os.path.splitext(os.path.basename(path))[0])
    QgsProject.instance().addMapLayer(layer)
    return layer_summary(layer)


def add_basemap(host, args):
    layer = QgsRasterLayer("type=xyz&zmin=0&zmax=19&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                           "OpenStreetMap", "wms")
    if not layer.isValid():
        raise ToolError("The OpenStreetMap basemap could not be loaded.")
    QgsProject.instance().addMapLayer(layer, False)
    QgsProject.instance().layerTreeRoot().insertLayer(-1, layer)
    return layer_summary(layer)


def set_layer(host, args):
    layer = find_layer(args["layer"])
    changed = []
    if "filter" in args:
        if not isinstance(layer, QgsVectorLayer):
            raise ToolError("Only vector layers can be filtered.")
        if layer.isEditable():
            raise ToolError("The layer is in edit mode. Its edits must be saved or cancelled before filtering.")
        if not layer.setSubsetString(args["filter"]):
            raise ToolError("The data source rejected this filter. Filters use the source's SQL, "
                            "for example \"NAME\" = 'abc'.")
        changed.append("filter")
    if args.get("name"):
        layer.setName(args["name"])
        changed.append("name")
    if "visible" in args:
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if node is None:
            raise ToolError("The layer is not in the Layers panel.")
        if args["visible"]:
            node.setItemVisibilityCheckedParentRecursive(True)
        else:
            node.setItemVisibilityChecked(False)
        changed.append("visible")
    if "opacity" in args:
        layer.setOpacity(max(0.0, min(1.0, float(args["opacity"]))))
        layer.triggerRepaint()
        changed.append("opacity")
    if not changed:
        raise ToolError("Nothing to change was given.")
    return {"changed": changed, "layer": layer_summary(layer)}


def select_features(host, args):
    layer = find_layer(args["layer"], vector=True)
    if not args.get("filter"):
        layer.removeSelection()
        return {"selected": 0}
    ev = Evaluator(layer, args["filter"])
    layer_id = layer.id()

    def work(call):
        ids = [f.id() for f, _ in ev.rows(call)]

        def apply(call):
            target = find_layer(layer_id)
            target.selectByIds(ids)
            return {"selected": target.selectedFeatureCount()}
        return OnMain(apply)
    return Background(work)


def zoom_to(host, args):
    layer = find_layer(args["layer"])
    canvas = host.iface.mapCanvas()
    if args.get("selection_only"):
        if not isinstance(layer, QgsVectorLayer) or not layer.selectedFeatureCount():
            raise ToolError("Nothing is selected in '%s'." % layer.name())
        box = layer.boundingBoxOfSelected()
    else:
        box = layer.extent()
    if box.isNull():
        raise ToolError("'%s' has no extent; it may be empty." % layer.name())
    target = canvas.mapSettings().destinationCrs()
    box = QgsCoordinateTransform(layer.crs(), target, QgsProject.instance()).transformBoundingBox(box)
    if box.width() == 0 and box.height() == 0:
        box.grow(0.002 if target.isGeographic() else 200)
    else:
        box.scale(1.1)
    canvas.setExtent(box)
    canvas.refresh()
    return {"map_extent": canvas.extent().toString(2)}


def colour(text):
    c = QColor(str(text))
    if not c.isValid():
        raise ToolError("'%s' is not a colour. Use #rrggbb or a name such as red." % text)
    return c


def style_layer(host, args):
    layer = find_layer(args["layer"], vector=True)
    geometry = layer.geometryType()
    mode = args.get("mode")
    if mode and geometry in (Qgis.GeometryType.Null, Qgis.GeometryType.Unknown):
        raise ToolError("This layer is a table without geometry, so it cannot be styled.")

    def symbol(fill=None):
        s = QgsSymbol.defaultSymbol(geometry)
        if fill is not None:
            s.setColor(fill)
        width = args.get("width")
        if geometry == Qgis.GeometryType.Polygon:
            if args.get("outline_color"):
                s.symbolLayer(0).setStrokeColor(colour(args["outline_color"]))
            if width is not None:
                s.symbolLayer(0).setStrokeWidth(float(width))
        elif geometry == Qgis.GeometryType.Line and width is not None:
            s.setWidth(float(width))
        elif geometry == Qgis.GeometryType.Point and width is not None:
            s.setSize(float(width))
        return s

    def ramp(default):
        name = args.get("color_ramp") or default
        r = QgsStyle.defaultStyle().colorRamp(name)
        if r is None:
            raise ToolError("No colour ramp '%s'. Ramps: %s" % (
                name, ", ".join(QgsStyle.defaultStyle().colorRampNames())))
        return r

    def field_index(name):
        i = layer.fields().lookupField(name or "")
        if i < 0:
            raise ToolError("'%s' is not a field. Fields: %s" % (name, ", ".join(f.name() for f in layer.fields())))
        return i

    if not mode and "label_field" not in args:
        raise ToolError("Give a mode, a label_field, or both.")
    label_index = field_index(args["label_field"]) if args.get("label_field") else None
    result = {"layer": layer.name()}

    if mode == "single":
        layer.setRenderer(QgsSingleSymbolRenderer(symbol(colour(args.get("color", "#3b82c4")))))
    elif mode == "categorized":
        index = field_index(args.get("field"))
        values = layer.uniqueValues(index, 151)
        if len(values) > 150:
            raise ToolError("'%s' has more than 150 different values; choose another field." % args["field"])
        values = sorted(values, key=lambda v: (is_null(v), str(v)))
        given = args.get("category_colors") or {}
        colours = ramp("Spectral") if args.get("color_ramp") else None
        categories = []
        for i, v in enumerate(values):
            if str(v) in given:
                c = colour(given[str(v)])
            elif is_null(v):
                c = QColor("#bbbbbb")
            elif colours is not None:
                c = colours.color(i / max(1, len(values) - 1))
            else:  # spread hues, so that neighbours in the list differ
                c = QColor.fromHsvF((i * 0.618034) % 1.0, 0.45 + 0.2 * (i % 2), 0.85 - 0.12 * (i % 3))
            categories.append(QgsRendererCategory(v, symbol(c), "(no value)" if is_null(v) else str(v)))
        layer.setRenderer(QgsCategorizedSymbolRenderer(layer.fields().at(index).name(), categories))
        result["categories"] = [plain(v) for v in values]
    elif mode == "graduated":
        index = field_index(args.get("field"))
        if not layer.fields().at(index).isNumeric():
            raise ToolError("'%s' is not a number field." % args["field"])
        method = {"quantile": QgsClassificationQuantile, "equal": QgsClassificationEqualInterval,
                  "jenks": QgsClassificationJenks}[args.get("classification") or "jenks"]
        renderer = QgsGraduatedSymbolRenderer(layer.fields().at(index).name())
        renderer.setSourceSymbol(symbol())
        renderer.setClassificationMethod(method())
        renderer.setSourceColorRamp(ramp("Viridis"))
        renderer.updateClasses(layer, count_arg(args, "classes", 5, 20))
        renderer.updateColorRamp(ramp("Viridis"))
        if not renderer.ranges():
            raise ToolError("No classes could be made from '%s'." % args["field"])
        layer.setRenderer(renderer)
        result["classes"] = [r.label() for r in renderer.ranges()]

    if "label_field" in args:
        if label_index is not None:
            settings = QgsPalLayerSettings()
            settings.fieldName = layer.fields().at(label_index).name()
            text = settings.format()
            halo = text.buffer()
            halo.setEnabled(True)
            halo.setSize(0.8)
            text.setBuffer(halo)
            settings.setFormat(text)
            layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(label_index is not None)
        result["labels"] = args["label_field"] or "off"

    layer.triggerRepaint()
    layer.emitStyleChanged()
    host.iface.layerTreeView().refreshLayerSymbology(layer.id())
    return result


def remove_layer(host, args):
    layer = find_layer(args["layer"])
    name = layer.name()
    QgsProject.instance().removeMapLayer(layer.id())
    return {"removed_from_project": name}


# --- processing -----------------------------------------------------------

def find_algorithm(alg_id):
    alg = QgsApplication.processingRegistry().algorithmById(alg_id)
    if alg is None:
        raise ToolError("There is no processing tool '%s'. Use search_processing_tools." % alg_id)
    return alg


def search_processing_tools(host, args):
    words = args["search"].casefold().split()
    scored = []
    for alg in QgsApplication.processingRegistry().algorithms():
        if alg.flags() & Qgis.ProcessingAlgorithmFlag.HideFromToolbox:
            continue
        title = (alg.displayName() + " " + alg.id()).casefold()
        rest = " ".join(alg.tags() + [alg.group(), alg.shortDescription()]).casefold()
        score = sum(3 if w in title else 1 if w in rest else 0 for w in words)
        if score:
            preferred = alg.provider().id() in ("native", "qgis")
            scored.append((-score, not preferred, len(alg.displayName()), alg.id(), alg.displayName()))
    return {"tools": [{"id": s[3], "name": s[4]} for s in sorted(scored)[:25]]}


def get_processing_tool_help(host, args):
    alg = find_algorithm(args["id"])
    params = []
    for p in alg.parameterDefinitions():
        if p.flags() & Qgis.ProcessingParameterFlag.Hidden:
            continue
        info = {"name": p.name(), "type": p.type(), "description": p.description(),
                "optional": bool(p.flags() & Qgis.ProcessingParameterFlag.Optional)}
        if p.defaultValue() is not None:
            info["default"] = plain(p.defaultValue())
        if callable(getattr(p, "options", None)):
            info["options"] = dict(enumerate(map(str, p.options())))
        if p.isDestination():
            info["output"] = True
        params.append(info)
    return {"id": alg.id(), "name": alg.displayName(),
            "help": plain(alg.shortDescription() or alg.shortHelpString()), "parameters": params}


def is_temporary(value):
    return value in (None, "", "TEMPORARY_OUTPUT", "memory:")


LAYER_TYPES = {"source", "vector", "layer", "raster", "maplayer", "mesh"}


def resolve_parameters(alg, given):
    known = {p.name(): p for p in alg.parameterDefinitions()}
    unknown = [k for k in given if k not in known]
    if unknown:
        raise ToolError("%s has no parameter %s. Parameters: %s" % (alg.id(), ", ".join(unknown), ", ".join(known)))

    def one(value, p):
        if isinstance(value, dict) and "layer" in value:
            if p.type() != "source":
                raise ToolError("%s takes a whole layer, not a selection or filter." % p.name())
            layer = find_layer(value["layer"], vector=True)
            return QgsProcessingFeatureSourceDefinition(
                layer.id(), selectedFeaturesOnly=bool(value.get("selected_only")), featureLimit=-1,
                filterExpression=value.get("filter") or "")
        if isinstance(value, str) and not os.path.exists(value.split("|")[0]) and not is_remote(value):
            return find_layer(value).id()
        return value

    params = {}
    for name, value in given.items():
        p = known[name]
        if p.type() in LAYER_TYPES and value is not None:
            value = one(value, p)
        elif p.type() == "multilayer" and isinstance(value, list):
            value = [one(v, p) for v in value]
        params[name] = value
    for p in alg.destinationParameterDefinitions():
        value = params.get(p.name())
        if not is_temporary(value):
            params[p.name()] = local_path(value)
        elif p.name() in given or not p.flags() & Qgis.ProcessingParameterFlag.Optional:
            params[p.name()] = "TEMPORARY_OUTPUT"
    return params


def run_processing(host, args):
    import processing
    from processing.tools import dataobjects

    alg = find_algorithm(args["id"])
    params = resolve_parameters(alg, args.get("parameters") or {})
    title = alg.displayName()
    name = args.get("result_name") or title
    feedback = QgsProcessingFeedback(False)
    context = dataobjects.createContext(feedback)
    ok, message = alg.canExecute()
    if ok:
        ok, message = alg.checkParameterValues(params, context)
    if not ok:
        raise ToolError("%s cannot run: %s" % (title, message))
    layer_outputs = {o.name() for o in alg.outputDefinitions()
                     if o.type() in ("outputVector", "outputRaster", "outputLayer")}

    def collect(results):
        added, values = [], {}
        for key, value in results.items():
            layer = value if isinstance(value, QgsMapLayer) else None
            if layer is None and key in layer_outputs and isinstance(value, str):
                existing = QgsProject.instance().mapLayer(value)
                if existing is not None:
                    values[key] = "layer '%s'" % existing.name()
                    continue
                layer = QgsProcessingUtils.mapLayerFromString(value, context)
                if layer is not None:
                    taken = context.takeResultLayer(layer.id())
                    layer = layer if taken is None else taken
            if layer is None:
                values[key] = plain(value)
                continue
            layer.setName("%s - %s" % (name, key.lower()) if len(layer_outputs) > 1 else name)
            QgsProject.instance().addMapLayer(layer)
            added.append(layer_summary(layer))
        answer = {"layers_added": added, "other_results": values}
        log = feedback.textLog().strip()
        if log:
            answer["log"] = log[-1500:]
        return answer

    if alg.flags() & Qgis.ProcessingAlgorithmFlag.NoThreading:
        try:
            results = processing.run(alg.id(), params, context=context, feedback=feedback)
        except Exception as e:
            raise ToolError("%s failed: %s\n%s" % (title, e, feedback.textLog()[-2000:]))
        return collect(results)

    call = host.current_call
    task = QgsProcessingAlgRunnerTask(alg, params, context, feedback)
    host.keep(task, (alg, context, feedback))
    feedback.progressChanged.connect(lambda percent: host.progress.emit("%s: %d%%" % (title, percent)))

    def executed(success, results):
        try:
            if call.cancelled:
                value = None  # the call has already been answered
            elif success:
                value = collect(results)
            else:
                value = ToolError("%s failed: %s" % (title, feedback.textLog().strip()[-2500:] or "no details"))
        except Exception as e:
            value = e
        host.release(task)
        call.complete(value)

    task.executed.connect(executed)
    call.on_cancel.append(feedback.cancel)
    QgsApplication.taskManager().addTask(task)
    return PENDING


# --- data, files and code (always approved first) ---------------------------

def calculate_field(host, args):
    layer = find_layer(args["layer"], vector=True)
    if layer.readOnly() or not layer.supportsEditing():
        raise ToolError("'%s' is read-only." % layer.name())
    index = layer.fields().lookupField(args["field"])
    new_type = args.get("new_field_type")
    if index < 0 and not new_type:
        raise ToolError("There is no field '%s'. To create it, give new_field_type." % args["field"])
    values = [(f.id(), v[0]) for f, v in Evaluator(layer, args.get("filter"), [args["expression"]]).rows()]
    if not layer.isEditable() and not layer.startEditing():
        raise ToolError("Editing could not be started on '%s'." % layer.name())
    layer.beginEditCommand("FloAI: calculate " + args["field"])
    try:
        if index < 0:
            kind = {"text": QMetaType.Type.QString, "integer": QMetaType.Type.LongLong,
                    "decimal": QMetaType.Type.Double, "date": QMetaType.Type.QDate}[new_type]
            if not layer.addAttribute(QgsField(args["field"], kind)):
                raise ToolError("The field could not be added.")
            index = layer.fields().lookupField(args["field"])
        for fid, value in values:
            if not layer.changeAttributeValue(fid, index, value):
                raise ToolError("Feature %s could not be changed, so no values were changed." % fid)
    except Exception:
        layer.destroyEditCommand()
        raise
    layer.endEditCommand()
    layer.triggerRepaint()
    return {"features_changed": len(values), "saved": False,
            "note": "The changes are not saved yet. The person can check them, then use Save Layer Edits, "
                    "or undo them with Ctrl+Z."}


def save_layer(host, args):
    layer = find_layer(args["layer"], vector=True)
    path = local_path(args["path"])
    driver = EXPORT_DRIVERS.get(os.path.splitext(path)[1].lower())
    if driver is None:
        raise ToolError("Use one of these file types: " + ", ".join(EXPORT_DRIVERS))
    if not os.path.isdir(os.path.dirname(path)):
        raise ToolError("The folder %s does not exist." % os.path.dirname(path))
    if os.path.exists(path):
        for other in QgsProject.instance().mapLayers().values():
            source = other.source().split("|")[0]
            if os.path.exists(source) and os.path.samefile(source, path):
                raise ToolError("That file is in use by the layer '%s'. Choose another file name." % other.name())
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = driver
    options.fileEncoding = "UTF-8"
    options.onlySelectedFeatures = bool(args.get("selected_only"))
    if options.onlySelectedFeatures and not layer.selectedFeatureCount():
        raise ToolError("Nothing is selected in '%s'." % layer.name())
    target = args.get("crs") or ("EPSG:4326" if driver in ("KML", "GeoJSON") else None)
    if target:
        crs = QgsCoordinateReferenceSystem(target)
        if not crs.isValid():
            raise ToolError("'%s' is not a known CRS." % target)
        options.ct = QgsCoordinateTransform(layer.crs(), crs, QgsProject.instance())
    error, message, new_path, _ = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, path, QgsProject.instance().transformContext(), options)
    if error != QgsVectorFileWriter.WriterError.NoError:
        raise ToolError("Saving failed: " + message)
    return {"saved": new_path or path, "crs": target or layer.crs().authid(),
            "features": layer.selectedFeatureCount() if options.onlySelectedFeatures else layer.featureCount()}


def run_python(host, args):
    import processing
    import qgis.core
    import qgis.gui

    scope = {"__name__": "floai_code", "iface": host.iface, "processing": processing,
             "project": QgsProject.instance()}
    for module in (qgis.core, qgis.gui):
        scope.update({k: v for k, v in vars(module).items() if k.startswith("Qg")})
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            exec(compile(args["code"], "<floai>", "exec"), scope)
    except BaseException:  # includes SystemExit, which would close QGIS
        raise ToolError("The code failed.\n%s\n%s" % (out.getvalue()[-3000:], traceback.format_exc(limit=-3)))
    return out.getvalue() or "Done. The code printed nothing."


# --- approvals --------------------------------------------------------------

REPLACES = "\nTHIS FILE EXISTS AND WILL BE REPLACED COMPLETELY"


def ask_processing(args):
    alg = find_algorithm(args["id"])
    params = args.get("parameters") or {}
    outputs = [(p.description(), str(params[p.name()])) for p in alg.destinationParameterDefinitions()
               if not is_temporary(params.get(p.name()))]
    quiet = alg.id() in AUTO_RUN or (
        alg.provider().id() in ("native", "qgis") and alg.destinationParameterDefinitions()
        and not any(w in alg.id() for w in ASK_WORDS))
    if quiet and not outputs and not is_remote(params):
        return None
    provider = alg.provider().id()
    # External tools are started through a command line.
    command_text = provider not in ("native", "qgis") and any(c in str(params) for c in "&|<>^%`$;\n")
    risky = (provider not in ("native", "qgis", "gdal", "grass", "pdal", "3d")
             or not alg.destinationParameterDefinitions() or any(w in alg.id() for w in ASK_WORDS)
             or is_remote(params) or command_text or any(os.path.exists(path) for _, path in outputs))
    lines = ["Tool: %s (%s)" % (alg.displayName(), alg.id())]
    for label, path in outputs:
        lines.append("%s: %s%s" % (label, path, REPLACES if os.path.exists(path) else ""))
    lines.append("Settings:")
    lines += ["  %s = %s" % (k, v) for k, v in params.items()]
    return "Run this processing tool?", "\n".join(lines), risky


def ask_save(args):
    path = local_path(args["path"])
    text = "Layer: %s%s\nFile: %s" % (find_layer(args["layer"]).name(),
                                      " (selected features only)" if args.get("selected_only") else "", path)
    if os.path.exists(path):
        return "Replace an existing file?", text + REPLACES, True
    return "Save a new file?", text, False


def ask_calculate(args):
    layer = find_layer(args["layer"], vector=True)
    return "Change data in '%s'?" % layer.name(), (
        "Field: %s%s\nNew value: %s\nFeatures: %s\nThe edits stay unsaved until you save the layer." % (
            args["field"], " (new, %s)" % args["new_field_type"] if args.get("new_field_type") else "",
            args["expression"], args.get("filter") or "all %d" % layer.featureCount())), False


def ask_remove(args):
    layer = find_layer(args["layer"])
    text = "Layer: %s\nFiles on disk are not deleted." % layer.name()
    temporary = isinstance(layer, QgsVectorLayer) and layer.isTemporary()
    if temporary:
        text = "Layer: %s\nThis is a temporary layer. Its data will be LOST." % layer.name()
    return "Remove this layer from the project?", text, temporary


# Each gives None (no need to ask) or a title, the details, and whether the
# action is risky: those are asked about even when Auto-allow is on.
APPROVALS = {
    "run_processing": ask_processing,
    "save_layer": ask_save,
    "calculate_field": ask_calculate,
    "remove_layer": ask_remove,
    "run_python": lambda args: ("Run this Python code?", "%s\n\n%s" % (args["purpose"], args["code"]), True),
}


# --- definitions ------------------------------------------------------------

S, B, N, I = {"type": "string"}, {"type": "boolean"}, {"type": "number"}, {"type": "integer"}


def d(text, schema=S):
    return dict(schema, description=text)


LAYER = d("Layer name or id")
FILTER = d("QGIS expression; only features where it is true, e.g. \"VILLAGE\" = 'Dankaur'")


def tool(fn, description, required=(), **properties):
    return fn, {"name": fn.__name__, "description": description, "inputSchema": {
        "type": "object", "properties": properties, "required": list(required), "additionalProperties": False}}


_ALL = [
    tool(get_project_overview,
         "List the open project's layers (name, id, type, CRS, feature count, visibility), project CRS, "
         "map extent and the data folder."),
    tool(get_layer_details, "Fields with sample values, source, extent and style of one layer.", ["layer"],
         layer=LAYER, sample_rows=d("1-20, default 3", I)),
    tool(query_features, "Read feature rows from a vector layer, and count all matches.", ["layer"],
         layer=LAYER, filter=FILTER,
         columns=d("Field names in double quotes, or any QGIS expressions, e.g. \"NAME\" or $area/10000. "
                   "Default: all fields.", {"type": "array", "items": S}),
         order_by=d("QGIS expression to sort by"), descending=B, limit=d("1-200, default 20", I)),
    tool(summarize_layer,
         "Count features and compute totals over a whole vector layer, optionally per group. Use this, not "
         "query_features, for totals and for listing a field's distinct values.", ["layer"],
         layer=LAYER, filter=FILTER, group_by=d("QGIS expression, e.g. \"SECTOR\""),
         measures={"type": "array", "items": {"type": "object", "required": ["function", "expression"], "properties": {
             "function": {"type": "string", "enum": ["sum", "min", "max", "mean", "count_distinct"]},
             "expression": d("QGIS expression, e.g. $area/10000 for hectares")}}},
         limit=d("Most groups to return, largest count first. 1-300, default 50", I)),
    tool(capture_map, "Take a picture of the current map view, to check how it looks."),
    tool(find_data_files, "Find GIS files in the folders and files that the person added, the project folder, and beside the open layers.",
         search=d("Words that the path must contain; empty for all")),
    tool(add_layer, "Add a vector or raster file from this computer to the project.", ["path"],
         path=S, name=d("Name to show"), sublayer=d("Layer inside a file that holds several")),
    tool(add_basemap, "Add an OpenStreetMap background map under the other layers."),
    tool(set_layer, "Rename, show or hide, set the opacity of, or filter a layer.", ["layer"],
         layer=LAYER, name=S, visible=B, opacity=d("0-1", N),
         filter=d("Provider SQL condition that hides other features; empty text removes it. "
                  "Does not change the data.")),
    tool(select_features, "Select the features that match a filter; without a filter, clear the selection.",
         ["layer"], layer=LAYER, filter=FILTER),
    tool(zoom_to, "Zoom the map to a layer or its selected features.", ["layer"], layer=LAYER, selection_only=B),
    tool(style_layer, "Colour a vector layer and/or turn labels on.", ["layer"], layer=LAYER,
         mode={"type": "string", "enum": ["single", "categorized", "graduated"]},
         field=d("Field for categorized or graduated"), color=d("For single, e.g. #2a7f62"),
         color_ramp=d("QGIS ramp name, e.g. Viridis, Spectral, Reds"),
         category_colors=d("Optional colours per value, {value: colour}",
                           {"type": "object", "additionalProperties": S}),
         classes=d("Number of graduated classes, default 5", I),
         classification={"type": "string", "enum": ["jenks", "quantile", "equal"]},
         outline_color=S, width=d("Outline or line width, or point size, in mm", N),
         label_field=d("Field to label with; empty text turns labels off")),
    tool(remove_layer, "Remove a layer from the project (asks the person first).", ["layer"], layer=LAYER),
    tool(search_processing_tools,
         "Search QGIS Processing algorithms (buffer, clip, intersection, dissolve, join...).", ["search"], search=S),
    tool(get_processing_tool_help, "Parameters of a processing algorithm.", ["id"], id=d("e.g. native:buffer")),
    tool(run_processing,
         "Run a processing algorithm. Layer parameters take a layer name or id; feature sources also take "
         "{\"layer\": name, \"selected_only\": true, \"filter\": expression}. Enums take the option number. "
         "Outputs left out become temporary layers in the project. Asks the person first if it writes a file, "
         "uses the network or changes data.", ["id"],
         id=S, parameters={"type": "object"}, result_name=d("Name for the resulting layer")),
    tool(calculate_field,
         "Set a field's values from an expression, creating the field if new_field_type is given. Asks the "
         "person first; the edits stay unsaved in edit mode.", ["layer", "field", "expression"],
         layer=LAYER, field=S, expression=d("QGIS expression"), filter=FILTER,
         new_field_type={"type": "string", "enum": ["text", "integer", "decimal", "date"]}),
    tool(save_layer,
         "Save a vector layer to a file: .gpkg, .geojson, .shp, .csv, .kml or .fgb. Asks the person first.",
         ["layer", "path"], layer=LAYER, path=d("Full path"), selected_only=B,
         crs=d("e.g. EPSG:32643. Default: the layer's, or EPSG:4326 for GeoJSON and KML")),
    tool(run_python,
         "Run PyQGIS code in QGIS. The person sees the code and must approve it. iface, project, processing and "
         "all Qgs* classes are available. Print results.", ["purpose", "code"],
         purpose=d("One plain sentence on what the code does"), code=S),
]
FUNCTIONS = {definition["name"]: fn for fn, definition in _ALL}
DEFINITIONS = [definition for _, definition in _ALL]
SCHEMAS = {definition["name"]: definition["inputSchema"] for definition in DEFINITIONS}
PYTHON_TYPES = {"string": str, "boolean": bool, "number": (int, float), "integer": int,
                "array": list, "object": dict}


def check_arguments(name, args):
    if name not in FUNCTIONS:
        raise ToolError("Unknown tool '%s'." % name)
    if not isinstance(args, dict):
        raise ToolError("Arguments must be an object.")
    schema = SCHEMAS[name]
    missing = [k for k in schema["required"] if args.get(k) in (None, "")]
    unknown = [k for k in args if k not in schema["properties"]]
    if missing or unknown:
        raise ToolError("Missing arguments: %s. Unknown arguments: %s." % (
            ", ".join(missing) or "none", ", ".join(unknown) or "none"))
    for k, v in args.items():
        expected = schema["properties"][k]
        if not isinstance(v, PYTHON_TYPES[expected["type"]]):
            raise ToolError("%s must be of type %s." % (k, expected["type"]))
        if "enum" in expected and v not in expected["enum"]:
            raise ToolError("%s must be one of: %s." % (k, ", ".join(expected["enum"])))
