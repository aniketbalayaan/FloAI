"""Finding, checking and refusing updates. A local server stands in for GitHub; nothing is installed."""
from common import *
import hashlib, io, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
QgsSettings().remove("floai")
def pack(version, extra=None):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("floai/metadata.txt", "[general]\nname=FloAI\nversion=%s\n" % version)
        if extra: z.writestr(extra, "x")
    return b.getvalue()
served = {}
class Hub(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/moved": self.send_response(302); self.send_header("Location", "/zip"); self.send_header("Content-Length", "0"); self.end_headers(); return
        b = served.get(self.path)
        if b is None: self.send_error(500); return
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)
hub = ThreadingHTTPServer(("127.0.0.1", 0), Hub); threading.Thread(target=hub.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d/" % hub.server_address[1]
import floai.updates as u
u.LATEST, u.DOWNLOADS = base + "latest", base
installed = []; u.install = installed.append
def release(version, data, digest=None, address="moved"):
    served["/zip"] = data
    served["/latest"] = json.dumps({"tag_name": "v" + version, "body": "Faster maps\n\nInstall", "assets": [{
        "name": "floai.zip", "browser_download_url": base + address if "://" not in address else address,
        "digest": digest or "sha256:" + hashlib.sha256(data).hexdigest()}]}).encode()
release("99.0.1", pack("99.0.1"))
iface, plugin = start_plugin(); d = plugin.dock; bar = d.update_bar
assert bar.isHidden(); spin(lambda: not bar.isHidden(), 15)                        # found by itself soon after the start
assert "FloAI 99.0.1 is available. Faster maps" == bar.label.text() and d.update_timer.interval() > 1e7
d.setFixedWidth(420); end = time.time() + .5; spin(lambda: time.time() > end)
if len(sys.argv) > 1: d.grab().save(sys.argv[1])
def look(): d._command("update"); spin(lambda: d.updater.reply is None, 10)
bar.later_button.click(); d._look_for_update(); spin(lambda: d.updater.reply is None, 10); assert bar.isHidden()  # not again
look(); assert not bar.isHidden()                                                  # unless asked for
bar.button.click(); assert not bar.button.isEnabled(); spin(lambda: installed, 10)
assert zipfile.ZipFile(installed[0]).namelist() == ["floai/metadata.txt"]
def refused(why):
    look(); bar.button.click(); spin(lambda: d.updater.reply is None, 10); spin(lambda: True)
    assert len(installed) == 1 and why in d.status.text() and bar.button.isEnabled(), d.status.text(); print("refused:", d.status.text())
release("99.0.2", pack("99.0.2"), digest="sha256:" + "0" * 64); refused("damaged")
release("99.0.3", pack("99.0.2")); refused("not FloAI 99.0.3")
release("99.0.4", pack("99.0.4", "other/x.py")); refused("not FloAI")
release("99.0.5", pack("99.0.5"), address="https://example.com/floai.zip"); bar.hide(); look(); assert bar.isHidden() and "unknown address" in d.status.text()
for version in (d.updater.version, "0.1.0"): release(version, pack(version)); look(); assert bar.isHidden() and "newest version" in d.status.text(), d.status.text()
del served["/latest"]; look(); assert "could not be reached" in d.status.text()
d.status.clear(); d._look_for_update(); spin(lambda: d.updater.reply is None, 10); assert d.status.text() == "" and d.update_timer.interval() == 600000    # silent by itself
release("99.1.0", pack("99.1.0")); QgsSettings().setValue("floai/check_updates", "no"); d._look_for_update(); assert d.updater.reply is None
assert u._numbers("0.10.0") > u._numbers("0.9.9")
plugin.unload(); print("UPDATE PASSED", Qgis.QGIS_VERSION); sys.stdout.flush(); os._exit(0)
