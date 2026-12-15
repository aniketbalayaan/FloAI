"""Finds Claude Code and Codex on this computer and runs one of them for one chat turn at a time."""

import base64
import glob
import json
import os
import shutil
import sys

from qgis.PyQt.QtCore import QObject, QProcess, QProcessEnvironment, QTemporaryDir, pyqtSignal

CLAUDE, CODEX = "claude", "codex"
PROGRAM = {CLAUDE: "Claude Code", CODEX: "Codex"}
WINDOWS = sys.platform == "win32"

# Codex's own tools: everything that is not needed to use the QGIS tools is off.
CODEX_OFF = ("shell_tool", "unified_exec", "apps", "browser_use", "browser_use_external", "computer_use", "goals",
             "hooks", "image_generation", "in_app_browser", "memories", "multi_agent", "plugins", "remote_plugin",
             "skill_search", "sleep_tool", "tool_suggest", "view_image", "workspace_dependencies",
             "skill_mcp_dependency_install")

# --- finding the programs ---------------------------------------------------

# Where installers put them. The newest comes first where several versions match.
PLACES = {
    CLAUDE: (
        "~/.local/bin/claude{exe}",
        "%APPDATA%/npm/node_modules/@anthropic-ai/claude-code*/**/claude{exe}",
        "%LOCALAPPDATA%/Microsoft/WinGet/Links/claude{exe}",
        "%LOCALAPPDATA%/Microsoft/WinGet/Packages/Anthropic.ClaudeCode*/claude{exe}",
        "~/.vscode*/extensions/anthropic.claude-code-*/resources/native-binary/claude{exe}",
        "~/.cursor/extensions/anthropic.claude-code-*/resources/native-binary/claude{exe}",
        "~/.windsurf/extensions/anthropic.claude-code-*/resources/native-binary/claude{exe}",
        "%APPDATA%/Claude/claude-code/*/claude{exe}",
        "/opt/homebrew/bin/claude", "/usr/local/bin/claude",
    ),
    CODEX: (
        "~/.local/bin/codex{exe}",
        "%LOCALAPPDATA%/Programs/OpenAI/Codex/bin/codex{exe}",
        "%LOCALAPPDATA%/OpenAI/Codex/bin/*/codex{exe}",
        "%APPDATA%/npm/node_modules/@openai/codex*/**/codex{exe}",
        "%LOCALAPPDATA%/Microsoft/WinGet/Links/codex{exe}",
        "%LOCALAPPDATA%/Microsoft/WinGet/Packages/OpenAI.Codex*/codex*{exe}",
        "~/.vscode*/extensions/openai.chatgpt-*/bin/*/codex{exe}",
        "~/.cursor/extensions/openai.chatgpt-*/bin/*/codex{exe}",
        "/opt/homebrew/bin/codex", "/usr/local/bin/codex", "/Applications/Codex.app/Contents/Resources/codex",
    ),
}


def search_path():
    """The folders of PATH. QGIS for Windows shortens its own PATH, so ask Windows for the real one."""
    parts = [os.environ.get("PATH", "")]
    if WINDOWS:
        import winreg

        for root, key in ((winreg.HKEY_CURRENT_USER, "Environment"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            try:
                with winreg.OpenKey(root, key) as k:
                    parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
            except OSError:
                pass
    return os.pathsep.join(p for p in parts if p)


def find_all(engine):
    """Every copy of the program on this computer, the preferred one first."""
    exe = ".exe" if WINDOWS else ""
    found = [shutil.which(engine + exe, path=search_path())]
    for place in PLACES[engine]:
        pattern = os.path.expandvars(os.path.expanduser(place.format(exe=exe)))
        if "%" not in pattern:
            found += sorted(glob.glob(pattern, recursive=True), key=os.path.getmtime, reverse=True)
    unique = {}
    for path in found:
        if path and os.path.isfile(path):
            path = os.path.normpath(path)
            unique.setdefault(os.path.normcase(path), path)
    return list(unique.values())


def find_program(engine, configured=""):
    if configured:
        return configured if os.path.isfile(configured) else None
    return next(iter(find_all(engine)), None)


def default_login_folder():
    """The login that Claude Code for VS Code uses, if there is a separate one."""
    folder = os.path.expanduser(os.path.join("~", ".claude-vscode"))
    return os.path.normpath(folder) if os.path.isdir(folder) else ""


def codex_models():
    """The models that Codex offers this login, as (id, name); empty if not known."""
    home = os.environ.get("CODEX_HOME") or os.path.expanduser(os.path.join("~", ".codex"))
    try:
        with open(os.path.join(home, "models_cache.json"), encoding="utf-8") as f:
            return [(m["slug"], m.get("display_name") or m["slug"])
                    for m in json.load(f)["models"] if m.get("visibility") == "list"]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def environment(engine, login_folder=""):
    """What the program is started with. login_folder is Claude Code's settings
    folder, which holds the login; empty means the standard one (~/.claude)."""
    env = QProcessEnvironment.systemEnvironment()
    for key in env.keys():
        if key == "CLAUDECODE" or key.startswith("CLAUDE_CODE_"):
            env.remove(key)
    # Always use the person's own login, never separate API billing.
    for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CONFIG_DIR", "OPENAI_API_KEY", "CODEX_API_KEY"):
        env.remove(key)
    if engine == CLAUDE and login_folder:
        env.insert("CLAUDE_CONFIG_DIR", login_folder)
    return env


# --- login ------------------------------------------------------------------

class LoginCheck(QObject):
    """Finds out, without using the plan, whether messages can be sent."""

    READY, NO_LOGIN, NO_PROGRAM = "ready", "no login", "no program"
    finished = pyqtSignal(str, str)  # state, plan name

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = None
        self.engine = CLAUDE

    def start(self, engine, exe, login_folder=""):
        self.stop()
        self.engine = engine
        if not exe:
            self.finished.emit(self.NO_PROGRAM, "")
            return
        proc = self.proc = QProcess(self)
        proc.setProcessEnvironment(environment(engine, login_folder))
        proc.finished.connect(lambda *_: self._done(proc))
        proc.errorOccurred.connect(lambda error: self._error(proc, error))
        proc.start(exe, ["auth", "status"] if engine == CLAUDE else ["login", "status"])
        proc.closeWriteChannel()

    def stop(self):
        proc, self.proc = self.proc, None
        if proc is not None:
            proc.blockSignals(True)
            proc.kill()
            proc.waitForFinished(1000)
            proc.deleteLater()

    def _error(self, proc, error):
        if proc is self.proc and error == QProcess.ProcessError.FailedToStart:
            self.proc = None
            self.finished.emit(self.NO_PROGRAM, "")

    def _done(self, proc):
        if proc is not self.proc:
            return
        self.proc = None
        output = bytes(proc.readAllStandardOutput())
        logged_in, plan = True, ""
        if self.engine == CODEX:
            text = (output + bytes(proc.readAllStandardError())).decode("utf-8", "replace")
            logged_in = "not logged in" not in text.lower()
            plan = "ChatGPT" if "ChatGPT" in text else ""
        else:
            try:
                info = json.loads(output)
                logged_in = info.get("loggedIn") is not False
                plan = str(info.get("subscriptionType") or "").capitalize()
            except ValueError:
                pass  # an older Claude Code; a real problem shows when sending
        proc.deleteLater()
        self.finished.emit(self.READY if logged_in else self.NO_LOGIN, plan if logged_in else "")


# --- one turn ---------------------------------------------------------------

class Runner(QObject):
    text = pyqtSignal(str)        # a piece of the reply
    text_break = pyqtSignal()     # the next text is a new paragraph block
    notice = pyqtSignal(str)      # e.g. usage limit nearly reached
    skill = pyqtSignal(str)       # a plugin's skill is being used
    finished = pyqtSignal(str)    # error message, or "" when all went well

    def __init__(self, work_dir, server, tool_names, parent=None):
        super().__init__(parent)
        self.work_dir = work_dir
        os.makedirs(work_dir, exist_ok=True)
        self.server = server
        self.tool_names = tool_names
        self.engine = CLAUDE
        self.session_id = None     # the conversation to continue
        self.needs_login = False
        self.lost_session = False  # the program no longer has the earlier conversation
        self.stopped = False
        self.limits = {}           # usage window -> percent used
        self.proc = None
        self._temp = QTemporaryDir()
        self.config_path = self._temp.filePath("mcp.json")
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(server.config(), f)

    def running(self):
        return self.proc is not None

    def send(self, engine, exe, message, instructions, images=(), model="", effort="", login_folder=""):
        self.engine = engine
        env = environment(engine, login_folder)
        no_proxy = env.value("NO_PROXY", "")
        env.insert("NO_PROXY", (no_proxy + "," if no_proxy else "") + "127.0.0.1")
        build = self._claude if engine == CLAUDE else self._codex
        args, stdin = build(env, message, instructions, images, model, effort)

        self._buffer = b""
        self._stderr = b""
        self._error_text = ""
        self._completed = False
        self.stopped = False
        self.needs_login = False
        self.lost_session = False
        proc = self.proc = QProcess(self)
        proc.setWorkingDirectory(self.work_dir)
        proc.setProcessEnvironment(env)
        proc.readyReadStandardOutput.connect(self._read)
        proc.readyReadStandardError.connect(self._read_error)
        proc.finished.connect(lambda *_: self._done())
        proc.errorOccurred.connect(self._process_error)
        proc.start(exe, args)
        proc.write(stdin.encode("utf-8"))
        proc.closeWriteChannel()

    def _claude(self, env, message, instructions, images, model, effort):
        from .plugins import claude_arguments  # it uses this module

        tools, allowed = claude_arguments()         # no file, shell or web tools; skills if plugins are on
        args = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                "--strict-mcp-config", "--mcp-config", self.config_path,
                "--permission-mode", "dontAsk",
                "--setting-sources", "",
                "--system-prompt", instructions,
                "--allowedTools", "mcp__qgis"]      # approvals are asked in the QGIS panel
        args += allowed + tools
        if model:
            args += ["--model", model]
        if effort:
            args += ["--effort", effort]
        if self.session_id:
            args += ["--resume", self.session_id]
        env.insert("MCP_TOOL_TIMEOUT", "14400000")
        env.insert("CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT", "0")  # approvals may wait for a long time
        env.insert("ENABLE_TOOL_SEARCH", "false")
        if not images:
            return args, message
        content = [{"type": "text", "text": message}]
        for path in images:
            with open(path, "rb") as f:
                data = base64.b64encode(f.read()).decode()
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}})
        line = json.dumps({"type": "user", "message": {"role": "user", "content": content}})
        return args + ["--input-format", "stream-json"], line + "\n"

    def _codex(self, env, message, instructions, images, model, effort):
        path = self._temp.filePath("instructions.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(instructions + "\nTools\nThe qgis tools may not be listed at first. Find them with tool_search, or in "
                    "ALL_TOOLS inside exec. They are: %s. Use only these.\n" % ", ".join(self.tool_names))
        env.insert("FLOAI_TOKEN", self.server.token)
        args = ["exec"] + (["resume"] if self.session_id else [])
        args += ["--json", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules"]
        for feature in CODEX_OFF:
            args += ["--disable", feature]
        config = {
            "mcp_servers.qgis.url": self.server.url, "mcp_servers.qgis.bearer_token_env_var": "FLOAI_TOKEN",
            "mcp_servers.qgis.tool_timeout_sec": 14400, "mcp_servers.qgis.required": True,
            "mcp_servers.qgis.default_tools_approval_mode": "approve",  # approvals are asked in the QGIS panel
            "sandbox_mode": "read-only", "approval_policy": "never", "web_search": "disabled",
            "model_instructions_file": path, "skills.include_instructions": False, "skills.bundled.enabled": False,
            "include_permissions_instructions": False, "include_environment_context": False,
        }
        if effort:
            config["model_reasoning_effort"] = effort
        if model:
            config["model"] = model
        for key, value in config.items():
            args += ["-c", "%s=%s" % (key, json.dumps(value))]  # these JSON values are also valid TOML
        args += ["--image=" + image for image in images]
        if self.session_id:
            args.append(self.session_id)
        return args + ["-"], message  # "-": the message comes through stdin

    def stop(self):
        if self.proc is not None:
            self.stopped = True
            self.proc.kill()

    def shutdown(self):
        if self.proc is not None:
            proc, self.proc = self.proc, None
            proc.blockSignals(True)
            proc.kill()
            proc.waitForFinished(2000)

    # --- what it answers ---

    def _read(self):
        self._buffer += bytes(self.proc.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b"\n")
        for line in lines:
            self._line(line)

    def _read_error(self):
        self._stderr = (self._stderr + bytes(self.proc.readAllStandardError()))[-4000:]

    def _line(self, line):
        try:
            msg = json.loads(line)
        except ValueError:
            return
        (self._claude_event if self.engine == CLAUDE else self._codex_event)(msg)

    def _claude_event(self, msg):
        kind = msg.get("type")
        if kind == "system" and msg.get("subtype") == "init":
            self.session_id = msg.get("session_id") or self.session_id
            broken = [s for s in msg.get("mcp_servers", []) if s.get("status") not in ("connected", "pending")]
            if broken:
                self.notice.emit("Claude Code could not connect to the QGIS tools. Turn the plugin off and on again.")
        elif kind == "stream_event":
            event = msg.get("event", {})
            if event.get("type") == "content_block_start" and event.get("content_block", {}).get("type") == "text":
                self.text_break.emit()
            delta = event.get("delta", {})
            if delta.get("type") == "text_delta":
                self.text.emit(delta.get("text", ""))
        elif kind == "assistant":
            for part in msg.get("message", {}).get("content", []):
                if part.get("type") == "tool_use" and part.get("name") == "Skill":
                    self.skill.emit(str(part.get("input", {}).get("skill", "")))
        elif kind == "rate_limit_event":
            info = msg.get("rate_limit_info", {})
            used = info.get("utilization")
            window = {"five_hour": "5-hour", "seven_day": "weekly"}.get(info.get("rateLimitType"), "usage")
            if used:
                self.limits[window] = round(used * 100)
                if info.get("status") == "allowed_warning":
                    self.notice.emit("You have used %d%% of your Claude %s limit." % (self.limits[window], window))
        elif kind == "result":
            self._completed = not msg.get("is_error")
            if not self._completed:
                self._error_text = msg.get("result") or "; ".join(map(str, msg.get("errors") or []))

    def _codex_event(self, msg):
        kind = msg.get("type")
        if kind == "thread.started":
            self.session_id = msg.get("thread_id") or self.session_id
        elif kind == "item.completed" and msg.get("item", {}).get("type") == "agent_message":
            self.text_break.emit()
            self.text.emit(msg["item"].get("text", ""))
        elif kind == "turn.completed":
            self._completed = True
        elif kind == "turn.failed":
            self._error_text = (msg.get("error") or {}).get("message") or self._error_text
        elif kind == "error":
            self._error_text = msg.get("message") or self._error_text

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._finish("%s could not be started. Check its location in Settings." % PROGRAM[self.engine])

    def _done(self):
        if self.proc is None:
            return
        self._read()
        self._read_error()
        if self._buffer:
            self._line(self._buffer)
        if self.stopped:
            self._finish("Stopped.")
            return
        if self._completed:
            self._finish("")
            return
        text = (self._error_text or self._stderr.decode("utf-8", "replace").strip()
                or "%s stopped without an answer." % PROGRAM[self.engine])
        low = text.lower()
        if "/login" in low or "not logged in" in low or "sign in again" in low or "401 unauthorized" in low:
            self.needs_login = True  # the panel then shows how to log in
            text = "%s is not logged in, or its login has expired." % PROGRAM[self.engine]
        elif "no conversation found" in low or "no rollout found" in low:
            self.session_id = None
            self.lost_session = True
        self._finish(text)

    def _finish(self, error):
        proc, self.proc = self.proc, None
        if proc is not None:
            proc.deleteLater()
            self.finished.emit(error)
