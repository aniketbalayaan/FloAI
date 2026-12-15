"""Runs the real Codex program with FloAI's tools. A local stand-in replaces the model, so no login or plan is used."""
from common import *
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from floai import engines
import floai.dock
QgsSettings().remove("floai")
seen = []


class Model(BaseHTTPRequestHandler):
    """First asks for a tool, then answers."""
    def log_message(self, *a): pass
    def do_GET(self): self.send_error(404)
    def do_POST(self):
        m = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); seen.append(m)
        last = m["input"][-1]
        if last.get("type") == "message":
            item = {"type": "function_call", "id": "f", "call_id": "c%d" % len(seen), "namespace": "mcp__qgis", "status": "completed",
                    "name": "run_python", "arguments": json.dumps({"purpose": "count", "code": "print('layers:', len(project.mapLayers()))"})}
        else:
            item = {"type": "message", "id": "m", "role": "assistant", "status": "completed", "content": [
                {"type": "output_text", "text": "Done: " + json.dumps(last)[-120:], "annotations": []}]}
        r = {"id": "r%d" % len(seen)}
        events = [{"type": "response.created", "response": r}, {"type": "response.output_item.done", "output_index": 0, "item": item},
                  {"type": "response.completed", "response": dict(r, usage={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2})}]
        b = "".join("event: %s\ndata: %s\n\n" % (e["type"], json.dumps(e)) for e in events).encode()
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)


model = ThreadingHTTPServer(("127.0.0.1", 0), Model); threading.Thread(target=model.serve_forever, daemon=True).start()
real = engines.Runner._codex
def build(self, env, *rest):
    env.insert("FAKE_KEY", "x"); env.insert("CODEX_HOME", CODEX_HOME)
    args, stdin = real(self, env, *rest)
    at = args.index("--json")
    return args[:at] + ["-c", 'model_providers.fake={name="fake",base_url="http://127.0.0.1:%d/v1",wire_api="responses",env_key="FAKE_KEY"}'
                        % model.server_address[1], "-c", 'model_provider="fake"'] + args[at:], stdin
engines.Runner._codex = build
CODEX_HOME = os.path.join(TEMP, "codex"); os.makedirs(CODEX_HOME)
QgsSettings().setValue("floai/model", "codex:")
iface, plugin = start_plugin(); d = plugin.dock
assert d.engine() == "codex", d.model.labels
d._set_effort("low")
def turn(text, approve=True):
    d.input.setPlainText(text); d.input.suggestions.hide(); d.send(); spin(lambda: d.cards or not d.runner.running(), 90)
    assert d.cards, d.chat.items[-1]
    card = list(d.cards.values())[0]; (card.allow if approve else card.deny).click(); spin(lambda: not d.runner.running(), 90)
    print("|", d.chat.items[-1]["text"]); return d.chat.items[-1]
from qgis.PyQt.QtGui import QImage
picture = QImage(50, 50, QImage.Format.Format_RGB32); picture.fill(255); d._attach_picture(picture)
a = turn("How many layers?"); assert a["type"] == "reply" and "layers: 0" in a["text"], a
everything = json.dumps(seen[0]); assert "You are FloAI" in everything and "You are Codex" not in everything and "input_image" in everything
assert '"shell' not in everything and "exec_command" not in everything.replace("tools.exec_command", "")
session = d.chat.sessions[-1][2]; n = len(seen)
a = turn("And now?", approve=False); assert "did not allow" in a["text"], a
assert d.chat.sessions[-1][2] == session and "How many layers?" in json.dumps(seen[n])     # continued
d.chat.sessions[-1][2] = "33333333-3333-3333-3333-333333333333"; n = len(seen)              # a conversation Codex does not have
a = turn("Still there?"); assert "earlier_conversation" in json.dumps(seen[n]) and d.chat.sessions[-1][2] != session and a["type"] == "reply"
plugin.unload(); print("CODEX PASSED", Qgis.QGIS_VERSION); sys.stdout.flush(); os._exit(0)
