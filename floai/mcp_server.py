"""A small MCP server inside QGIS that gives the assistant its QGIS tools.

Requests arrive on worker threads. Anything that touches the project is passed
to the main thread through Bridge; long read-only loops stay on the worker.
Only this computer can connect, and only with the per-session token.
"""

import hmac
import json
import secrets
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal

from .updates import current_version

KEEPALIVE_SECONDS = 10


class ToolError(Exception):
    """A problem to explain to Claude, not a crash."""


class Background:
    """Returned by a tool step: run fn(call) on the worker thread next."""

    def __init__(self, fn):
        self.fn = fn


class OnMain:
    """Returned by a tool step: run fn(call) on the main thread next."""

    def __init__(self, fn):
        self.fn = fn


# Returned by a main-thread step that will call call.complete() later.
PENDING = object()


class Call:
    def __init__(self, name, args, request_id=None):
        self.name = name
        self.request_id = request_id
        self.args = args
        self.cancelled = False
        self.on_cancel = []
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._value = None

    def complete(self, value):
        with self._lock:
            if not self._event.is_set():
                self._value = value
                self._event.set()

    def cancel(self):
        self.cancelled = True
        for fn in list(self.on_cancel):
            fn()
        self.complete(ToolError("The user stopped this request."))

    def check(self):
        if self.cancelled:
            raise ToolError("The user stopped this request.")

    def run_on_main(self, bridge, fn):
        self.check()
        self._event.clear()
        bridge.posted.emit(self, fn)
        self._event.wait()
        self.check()
        if isinstance(self._value, Exception):
            raise self._value
        return self._value


class Bridge(QObject):
    """Moves work from worker threads to the thread that owns this object."""

    posted = pyqtSignal(object, object)
    done = pyqtSignal(object, bool)  # the call, and whether it worked
    cancelled = pyqtSignal(object)  # the call; nobody is waiting for it any more

    def __init__(self, parent=None):
        super().__init__(parent)
        self.posted.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def _run(self, call, fn):
        if call.cancelled:
            call.complete(ToolError("The user stopped this request."))
            return
        try:
            value = fn(call)
        except Exception as e:
            value = e
        if value is not PENDING:
            call.complete(value)


class McpServer:
    def __init__(self, host):
        """host has .tool_definitions and .start(call), which runs on the main thread."""
        self.host = host
        self.token = secrets.token_urlsafe(32)
        self.bridge = Bridge()
        self.calls = set()
        self._calls_lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                outer._post(self)

            def do_GET(self):
                self.send_error(405)

            do_DELETE = do_GET

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.httpd.block_on_close = False
        self.url = "http://127.0.0.1:%d/mcp" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def config(self):
        return {"mcpServers": {"qgis": {
            "type": "http", "url": self.url,
            "headers": {"Authorization": "Bearer " + self.token}}}}

    def cancel_all(self):
        self._cancel(lambda call: True)

    def _cancel(self, which):
        with self._calls_lock:
            calls = [call for call in self.calls if which(call)]
        for call in calls:
            call.cancel()
            self.bridge.cancelled.emit(call)

    def stop(self):
        self.cancel_all()
        self.httpd.shutdown()
        self.httpd.server_close()

    # --- worker threads -------------------------------------------------

    def _post(self, h):
        # Read the body even if it will be refused; otherwise Windows resets
        # the connection before the client sees the answer.
        body = h.rfile.read(max(0, int(h.headers.get("Content-Length") or 0)))
        sent = h.headers.get("Authorization", "").encode("utf-8", "replace")
        if not hmac.compare_digest(sent, ("Bearer " + self.token).encode()) or h.headers.get("Origin"):
            h.send_error(401)
            return
        try:
            msg = json.loads(body)
            method = msg["method"]
        except (ValueError, KeyError, TypeError):
            h.send_error(400)
            return
        if "id" not in msg:  # a notification
            if method == "notifications/cancelled":
                # Claude Code gave up on a call, so it must not run later.
                request_id = (msg.get("params") or {}).get("requestId")
                self._cancel(lambda c: c.request_id == request_id)
            h.send_response(202)
            h.send_header("Content-Length", "0")
            h.end_headers()
            return

        params = msg.get("params") or {}
        if method == "tools/call":
            self._tool_call(h, msg["id"], params)
            return
        reply = {"jsonrpc": "2.0", "id": msg["id"]}
        if method == "initialize":
            reply["result"] = {
                "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "qgis", "version": current_version()}}
        elif method == "tools/list":
            reply["result"] = {"tools": self.host.tool_definitions}
        elif method == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": "Unknown method"}
        data = json.dumps(reply).encode()
        h.send_response(200)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)

    def _tool_call(self, h, msg_id, params):
        call = Call(params.get("name"), params.get("arguments") or {}, msg_id)
        progress_token = (params.get("_meta") or {}).get("progressToken")
        waits = 0
        with self._calls_lock:
            self.calls.add(call)
        done = threading.Event()
        box = {}

        def work():
            try:
                box["result"] = self._run_steps(call)
            finally:
                self.bridge.done.emit(call, not box.get("result", {}).get("isError", True))
                done.set()

        try:
            # An event stream, so that a slow tool or an unanswered approval
            # does not hit the client's idle timeout.
            h.send_response(200)
            h.send_header("Content-Type", "text/event-stream")
            h.send_header("Cache-Control", "no-cache")
            h.end_headers()
            h.wfile.flush()
            threading.Thread(target=work, daemon=True).start()
            while not done.wait(KEEPALIVE_SECONDS):
                waits += 1
                if progress_token is None:
                    h.wfile.write(b": waiting\n\n")
                else:
                    h.wfile.write(b"event: message\ndata: " + json.dumps({
                        "jsonrpc": "2.0", "method": "notifications/progress",
                        "params": {"progressToken": progress_token, "progress": waits}}).encode() + b"\n\n")
                h.wfile.flush()
            reply = {"jsonrpc": "2.0", "id": msg_id, "result": box["result"]}
            h.wfile.write(b"event: message\ndata: " + json.dumps(reply).encode() + b"\n\n")
            h.wfile.flush()
        except OSError:  # Claude Code went away: do not finish the work for nobody
            call.cancel()
            self.bridge.cancelled.emit(call)
        finally:
            with self._calls_lock:
                self.calls.discard(call)

    def _run_steps(self, call):
        try:
            step = call.run_on_main(self.bridge, self.host.start)
            while isinstance(step, (Background, OnMain)):
                call.check()
                if isinstance(step, Background):
                    step = step.fn(call)
                else:
                    step = call.run_on_main(self.bridge, step.fn)
            if isinstance(step, dict) and "_image" in step:
                content = [{"type": "image", "data": step["_image"], "mimeType": "image/png"}]
            else:
                text = step if isinstance(step, str) else json.dumps(step, ensure_ascii=False, default=str)
                if len(text) > 40000:
                    text = text[:40000] + "\n[Cut off here. Ask for fewer rows or columns.]"
                content = [{"type": "text", "text": text}]
            return {"content": content, "isError": False}
        except ToolError as e:
            text = str(e)
        except Exception as e:
            traceback.print_exc()
            text = "%s: %s" % (type(e).__name__, e)
        return {"content": [{"type": "text", "text": text}], "isError": True}
