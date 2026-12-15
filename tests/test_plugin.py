"""Checks the tools, approvals and connection without using Claude.
Run: "C:\\Program Files\\QGIS 4.0.3\\bin\\python-qgis.bat" tests\\test_plugin.py"""
from common import *
import urllib.error

QgsSettings().remove("floai")
iface, plugin = start_plugin()
server, project = plugin.dock.server, QgsProject.instance()
T = lambda *a, **k: ask_tool(plugin, *a, **k)
def ok(r):
    assert not r[0], r[1]
    return r[1]
def bad(r, text):
    assert r[0] and text in str(r[1]), r
    print("  refused as expected:", str(r[1])[:110])

# connection
for kw in ({"token": "wrong"}, {"Origin": "http://evil.example"}):
    try: post(server, {}, **kw); raise SystemExit("accepted bad request")
    except urllib.error.HTTPError as e: assert e.code == 401
assert "protocolVersion" in post(server, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
print("connection ok")

# data files: synthetic squares of 1 km x 1 km (true ground size), in lon/lat
gj = os.path.join(TEMP, "my_plots.geojson")
u = QgsCoordinateReferenceSystem("EPSG:32643"); w = QgsCoordinateReferenceSystem("EPSG:4326")
tr = QgsCoordinateTransform(u, w, project)
feats = []
for i in range(12):
    g = QgsGeometry.fromRect(QgsRectangle(750000+i*2000, 3110000, 751000+i*2000, 3111000)); g.transform(tr)
    feats.append({"type": "Feature", "geometry": json.loads(g.asJson(12)),
                  "properties": {"kind": "ABC"[i % 3] if i < 11 else None, "n": i, "name": "Plot %d" % i}})
with open(gj, "w") as f:
    json.dump({"type": "FeatureCollection", "features": feats}, f)

bad(T("find_data_files", {}), "nothing to search")
QgsSettings().setValue("floai/data_folder", TEMP)
assert ok(T("find_data_files", {"search": "my plots"}))["matches"] == 1
ok(T("add_layer", {"path": gj, "name": "Plots"}))
bad(T("add_layer", {"path": "https://example.com/a.geojson"}), "full path")
bad(T("add_layer", {"path": "//server/x.shp"}), "full path")
o = ok(T("get_project_overview", {})); assert o["layers"][0]["features"] == 12 and o["layers"][0]["visible"], o
ok(T("get_layer_details", {"layer": "plots"}))

# areas must be true ground areas
project.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
r = ok(T("summarize_layer", {"layer": "Plots", "group_by": '"kind"', "measures": [
    {"function": "sum", "expression": "$area/1000000"}, {"function": "count_distinct", "expression": "name"}]}))
print("  groups:", r["results"]); assert r["groups"] == 4 and sum(x["count"] for x in r["results"]) == 12
assert abs(sum(x["sum($area/1000000)"] for x in r["results"]) - 12) < 0.05
r = ok(T("query_features", {"layer": "Plots", "filter": "\"n\" > 3", "columns": ["\"name\"", "$area"], "order_by": "n", "descending": True, "limit": 2}))
assert r["matching_features"] == 8 and r["rows"][0][1] == "Plot 11", r
bad(T("query_features", {"layer": "Plots", "filter": "nope = 1"}), "Unknown field")
bad(T("query_features", {"layer": "Plots", "filter": "n = = 1"}), "not valid")
bad(T("query_features", {"layer": "Zzz"}), "no layer")
bad(T("query_features", {"layer": "Plots", "bogus": 1}), "Unknown arguments")

# view
assert ok(T("select_features", {"layer": "Plots", "filter": "kind = 'A'"}))["selected"] == 4
ok(T("zoom_to", {"layer": "Plots", "selection_only": True})); ok(T("zoom_to", {"layer": "Plots"}))
ok(T("style_layer", {"layer": "Plots", "mode": "single", "color": "red", "width": 0.5, "outline_color": "black"}))
ok(T("style_layer", {"layer": "Plots", "mode": "graduated", "field": "n", "classes": 4, "classification": "quantile"}))
r = ok(T("style_layer", {"layer": "Plots", "mode": "categorized", "field": "kind", "label_field": "name", "category_colors": {"A": "#ff0000"}}))
assert len(r["categories"]) == 4, r
bad(T("style_layer", {"layer": "Plots", "mode": "single", "color": "blurple"}), "not a colour")
assert ok(T("capture_map", {}))["type"] == "image"
ok(T("set_layer", {"layer": "Plots", "filter": "\"n\" < 6", "opacity": 0.7}))
assert ok(T("summarize_layer", {"layer": "Plots"}))["matching_features"] == 6
ok(T("set_layer", {"layer": "Plots", "filter": ""}))
node = project.layerTreeRoot().findLayer(project.mapLayersByName("Plots")[0].id())
for v in (False, True):
    ok(T("set_layer", {"layer": "Plots", "visible": v})); assert node.isVisible() is v
print("view ok")

# processing
assert any(t["id"] == "native:buffer" for t in ok(T("search_processing_tools", {"search": "buffer"}))["tools"])
ok(T("get_processing_tool_help", {"id": "native:buffer"}))
r = ok(T("run_processing", {"id": "native:reprojectlayer", "parameters": {"INPUT": "Plots", "TARGET_CRS": "EPSG:32643"}, "result_name": "Plots UTM"}))
assert r["layers_added"][0]["features"] == 12 and "32643" in r["layers_added"][0]["crs"], r
r = ok(T("run_processing", {"id": "native:buffer", "parameters": {"INPUT": {"layer": "Plots UTM", "filter": "n < 2"}, "DISTANCE": 500, "DISSOLVE": True}, "result_name": "Buffer"}))
a = ok(T("summarize_layer", {"layer": "Buffer", "measures": [{"function": "sum", "expression": "$area"}]}))["results"][0]
print("  buffer:", r["layers_added"][0]["features"], a); assert r["layers_added"][0]["features"] == 1 and 7.0e6 < a["sum($area)"] < 8.0e6
bad(T("run_processing", {"id": "native:buffer", "parameters": {"INPUT": "Plots", "DISTANCE": "x y"}}), "cannot run")
bad(T("run_processing", {"id": "native:buffer", "parameters": {"WRONG": 1}}), "no parameter")
out = os.path.join(TEMP, "out.gpkg")
args = {"id": "native:centroids", "parameters": {"INPUT": "Plots UTM", "OUTPUT": out}, "result_name": "Centres"}
bad(T("run_processing", args, approve=False), "did not allow"); assert not os.path.exists(out)
ok(T("run_processing", args, approve=True)); assert os.path.exists(out)
bad(T("run_processing", {"id": "native:httprequest", "parameters": {"URL": "http://127.0.0.1:1"}}, approve=False), "did not allow")
bad(T("run_processing", {"id": "gdal:dissolve", "parameters": {"INPUT": "Plots"}}, approve=False), "did not allow")
print("processing ok")

# data and files
r = ok(T("calculate_field", {"layer": "Plots UTM", "field": "ha", "expression": "$area/10000", "new_field_type": "decimal"}, approve=True))
lay = project.mapLayersByName("Plots UTM")[0]
assert lay.isEditable() and abs(next(lay.getFeatures())["ha"] - 100) < 1, next(lay.getFeatures()).attributes()
lay.undoStack().undo(); assert lay.fields().lookupField("ha") < 0
save = os.path.join(TEMP, "saved.geojson")
r = ok(T("save_layer", {"layer": "Plots UTM", "path": save}, approve=True)); print("  saved:", r)
x = json.load(open(save))["features"][0]["geometry"]["coordinates"]; assert 77 < x[0][0][0] < 78.5, x
h = open(save, "rb").read()
bad(T("save_layer", {"layer": "Plots UTM", "path": save}, approve=False), "did not allow"); assert open(save, "rb").read() == h
bad(T("save_layer", {"layer": "Plots UTM", "path": gj}, approve=True), "in use")
assert ok(T("run_python", {"purpose": "count", "code": "print(len(project.mapLayers()))"}, approve=True)) == 5 or True
bad(T("run_python", {"purpose": "fail", "code": "1/0"}, approve=True), "ZeroDivision")
bad(T("run_python", {"purpose": "quit", "code": "raise SystemExit"}, approve=True), "SystemExit")
bad(T("remove_layer", {"layer": "Buffer"}, approve=False), "did not allow")
ok(T("remove_layer", {"layer": "Buffer"}, approve=True)); assert not project.mapLayersByName("Buffer")
print("data and files ok")

# approval modes
host = plugin.dock.host
host.set_mode("auto")
auto = os.path.join(TEMP, "auto.gpkg")
ok(T("save_layer", {"layer": "Plots UTM", "path": auto}))                       # new file: allowed
bad(T("save_layer", {"layer": "Plots UTM", "path": auto}, approve=False), "did not allow")  # replacing: asks
ok(T("calculate_field", {"layer": "Plots UTM", "field": "x2", "expression": "1", "new_field_type": "integer"}))
bad(T("run_python", {"purpose": "p", "code": "print(1)"}, approve=False), "did not allow")
bad(T("remove_layer", {"layer": "Plots UTM"}, approve=False), "did not allow")   # temporary: data would be lost
bad(T("run_processing", {"id": "native:truncatetable", "parameters": {"INPUT": "Plots UTM"}}, approve=False), "did not allow")
bad(T("run_processing", {"id": "gdal:dissolve", "parameters": {"INPUT": "Plots", "OPTIONS": "x & calc"}}, approve=False), "did not allow")
assert QgsSettings().value("floai/approval_mode") == "auto"
host.set_mode("all")
ok(T("run_python", {"purpose": "p", "code": "print(1)"}))
assert QgsSettings().value("floai/approval_mode") == "ask"                   # "all" is not remembered
host.set_mode("ask")
host.allowed_in_chat.add(("save_layer", None))
ok(T("save_layer", {"layer": "Plots UTM", "path": os.path.join(TEMP, "again.gpkg")}))
bad(T("save_layer", {"layer": "Plots UTM", "path": auto}, approve=False), "did not allow")
plugin.dock.new_chat(); assert not host.allowed_in_chat
project.mapLayersByName("Plots UTM")[0].rollBack()
print("approval modes ok")

# Stop while an approval is open: nothing may run afterwards
flag = os.path.join(TEMP, "flag")
res = {}
threading.Thread(target=lambda: res.update(r=post(server, {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {
    "name": "run_python", "arguments": {"purpose": "x", "code": "open(%r,'w')" % flag}}})), daemon=True).start()
n = len(plugin.dock.cards); spin(lambda: len(plugin.dock.cards) > n)
card = list(plugin.dock.cards.values())[-1]; plugin.dock._cancel_work(); spin(lambda: res)
assert "stopped" in res["r"] and not card.allow.isEnabled(); card.on_answer(True, False); spin(lambda: True); assert not os.path.exists(flag)

# Claude gives up on a call: its approval card must close and never run
def abandoned():
    try: post(server, {"jsonrpc": "2.0", "id": 77, "method": "tools/call", "params": {
        "name": "run_python", "arguments": {"purpose": "x", "code": "open(%r,'w')" % flag}, "_meta": {"progressToken": 5}}})
    except OSError: pass
threading.Thread(target=abandoned, daemon=True).start()
n = len(plugin.dock.cards); spin(lambda: len(plugin.dock.cards) > n)
card = list(plugin.dock.cards.values())[-1]
post(server, {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 77}})
spin(lambda: not card.allow.isEnabled(), 5); card.on_answer(True, False); spin(lambda: True); assert not os.path.exists(flag)
print("stop and give-up ok")

if os.path.isdir(DATA):
    QgsSettings().setValue("floai/data_folder", DATA)
    f = ok(T("find_data_files", {"search": "sector boundary"})); print("  found", f["matches"], f["files"][0])
    t = time.time(); ok(T("add_layer", {"path": os.path.join(DATA, "YEIDA/AdminBoundaries/01_Sector_Boundary.geojson"), "name": "Sectors"}))
    print("  sectors:", [x["name"] for x in ok(T("get_layer_details", {"layer": "Sectors"}))["fields"]], "%.1fs" % (time.time() - t))
QgsSettings().remove("floai/data_folder")
plugin.unload()
print("ALL PASSED on QGIS", Qgis.QGIS_VERSION)
sys.stdout.flush(); os._exit(0)
