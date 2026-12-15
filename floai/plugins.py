"""Claude Code plugins in FloAI: installing them, switching them on, and what Claude may do with them.

FloAI uses the skills and commands of a plugin, which are written instructions. A plugin's hooks, shell commands,
agents and connectors are not run, because they would act without the approvals in the panel.
"""

import glob
import json
import os
import re

from qgis.PyQt.QtCore import QObject, QProcess, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QToolButton,
    QVBoxLayout, QWidget,
)

from .engines import CLAUDE, environment, search_path
from .settings import save_setting, setting
from .widgets import MessageLabel, icon, named

MOST_SHOWN = 30
TIMEOUT = 180000
MAPS = re.compile(r"\b(qgis|gis|geoai|geospatial|geojson|cartography|remote sensing)\b", re.I)


# --- what is on disk --------------------------------------------------------

def plugin_name(path):
    try:
        with open(os.path.join(path, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            name = json.load(f)["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return name if isinstance(name, str) and re.fullmatch(r"[\w.-]+", name) else ""


def skills_of(path):
    """The skills and commands of a plugin folder, as (full name, what it is for)."""
    name = plugin_name(path)
    if not name:
        return []
    here = glob.escape(path)
    found = {os.path.basename(os.path.dirname(f)): f for f in glob.glob(os.path.join(here, "skills", "*", "SKILL.md"))}
    for f in glob.glob(os.path.join(here, "commands", "*.md")):
        found.setdefault(os.path.splitext(os.path.basename(f))[0], f)
    rows = []
    for short, file in sorted(found.items()):
        try:
            with open(file, encoding="utf-8", errors="replace") as f:
                about = re.search(r"^description:[ \t]*(?:[|>][-+]?[ \t]*\n[ \t]+)?(.+)$", f.read(4000), re.M)
        except OSError:
            continue
        rows.append(("%s:%s" % (name, short), about.group(1).strip().strip("\"'") if about else ""))
    return rows


def saved_choice():
    """The plugins that are switched on: {id: folder}"""
    try:
        saved = json.loads(setting("plugins") or "{}")
        return saved if isinstance(saved, dict) else {}
    except ValueError:
        return {}


def switched_on():
    return {i: p for i, p in saved_choice().items() if os.path.isdir(p)}


def skills():
    return [skill for path in switched_on().values() for skill in skills_of(path)]


def claude_arguments():
    """Lets Claude use the skills of these plugins, and nothing else of them.
    Returns (arguments, tools it may use without asking)."""
    allowed, folders = [], []
    for path in switched_on().values():
        name = plugin_name(path)
        if name and skills_of(path):
            place = os.path.abspath(path).replace("\\", "/")
            if place[1:2] == ":":  # Claude Code writes C:/x as /c/x
                place = "/" + place[0].lower() + place[2:]
            allowed += ["Skill(%s:*)" % name, "Read(/%s/**)" % place]
            folders += ["--plugin-dir", path]
    if not folders:
        return ["--tools", "", "--disable-slash-commands"], []
    limits = {"disableAllHooks": True, "disableSkillShellExecution": True, "disableBundledSkills": True}
    return ["--tools", "Skill,Read", "--settings", json.dumps(limits)] + folders, allowed


# --- Claude Code's plugin commands ------------------------------------------

class PluginManager(QObject):
    changed = pyqtSignal()     # the installed ones or the catalogue
    message = pyqtSignal(str)  # what is going on, or how it ended

    def __init__(self, work_dir, program, login_folder, parent=None):
        """program() and login_folder() say which Claude Code to use. Plugins are installed
        for work_dir only, so Claude Code elsewhere does not get them."""
        super().__init__(parent)
        self.work_dir, self.program, self.login_folder = work_dir, program, login_folder
        self.installed = []    # as Claude Code lists them
        self.available = []
        self.jobs = []         # (arguments, what to do with the output)
        self.proc = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.proc and self.proc.kill())

    def busy(self):
        return self.proc is not None

    def _run(self, arguments, done):
        self.jobs.append((arguments, done))
        if self.proc is None:
            self._next()

    def _next(self):
        if not self.jobs:
            return
        arguments, done = self.jobs.pop(0)
        exe = self.program()
        if exe is None:
            self.jobs.clear()
            self.message.emit("Plugins need Claude Code, which is not installed on this computer.")
            return
        env = environment(CLAUDE, self.login_folder())
        env.insert("PATH", search_path())       # it needs git, which QGIS hides
        env.insert("GIT_TERMINAL_PROMPT", "0")  # fail instead of waiting for a password
        env.insert("GCM_INTERACTIVE", "never")
        proc = self.proc = QProcess(self)
        proc.setWorkingDirectory(self.work_dir)
        proc.setProcessEnvironment(env)
        proc.finished.connect(lambda *_: self._done(proc, done))
        proc.errorOccurred.connect(
            lambda error: self._done(proc, done) if error == QProcess.ProcessError.FailedToStart else None)
        proc.start(exe, ["plugin"] + arguments + ["--json"])
        proc.closeWriteChannel()
        self.timer.start(TIMEOUT)

    def _done(self, proc, done):
        if proc is not self.proc:
            return
        self.timer.stop()
        self.proc = None
        output = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace").strip()
        proc.deleteLater()
        done(output)
        if self.proc is None:
            self._next()

    @staticmethod
    def _result(output):
        """(worked, message) of a command that changes something"""
        try:
            answer = json.loads(output.splitlines()[-1])
            return answer.get("outcome") == "ok", str(answer.get("message") or "")
        except (ValueError, IndexError, AttributeError):
            return False, "Claude Code gave no answer. It may be too old for this, or the connection was too slow."

    def refresh(self):
        self._run(["list"], self._listed)

    def load_catalogue(self):
        self.message.emit("Loading the list of plugins\u2026")
        self._run(["list", "--available"], self._catalogued)

    def _listed(self, output):
        try:
            self.installed = [p for p in json.loads(output)
                              if p.get("installPath") and (p.get("scope") != "local" or self.is_own(p))]
        except (ValueError, AttributeError, TypeError):
            return
        paths = {p["id"]: p["installPath"] for p in self.installed}  # an update changes the folder
        self._save({i: paths[i] for i in saved_choice() if i in paths})
        self.changed.emit()

    def _catalogued(self, output):
        try:
            rows = [p for p in json.loads(output)["available"] if p.get("pluginId")]
        except (ValueError, KeyError, TypeError):
            self.message.emit("The list of plugins could not be loaded. Is there an internet connection?")
            return
        # Those about maps first; otherwise in the given order.
        rows.sort(key=lambda p: not MAPS.search(p.get("name", "") + " " + p.get("description", "")))
        self.available = rows
        self.message.emit("")
        self.changed.emit()

    def is_own(self, plugin):
        """Installed by FloAI, not for the person's Claude Code."""
        def same(path):
            return os.path.normcase(os.path.abspath(path))
        return plugin.get("scope") == "local" and same(plugin.get("projectPath") or ".") == same(self.work_dir)

    def _save(self, chosen):
        save_setting("plugins", json.dumps(chosen, ensure_ascii=False))

    def switch(self, plugin, on):
        chosen = saved_choice()
        chosen.pop(plugin["id"], None)
        if on:
            chosen[plugin["id"]] = plugin["installPath"]
        self._save(chosen)

    def install(self, plugin_id):
        self.message.emit("Installing %s\u2026" % plugin_id.split("@")[0])
        self._run(["install", plugin_id, "--scope", "local"], lambda output: self._installed(plugin_id, output))

    def _installed(self, plugin_id, output):
        worked, text = self._result(output)
        if not worked:
            self.message.emit("It could not be installed. " + text)
            return

        def listed(output):
            self._listed(output)
            plugin = next((p for p in self.installed if p["id"] == plugin_id), None)
            name = plugin_id.split("@")[0]
            found = skills_of(plugin["installPath"]) if plugin else []
            if found:
                self.switch(plugin, True)
                self.message.emit("%s is ready. Type / to see its %d skill%s." % (
                    name, len(found), "" if len(found) == 1 else "s"))
            else:
                self.message.emit("%s is installed, but it has no skills, so FloAI cannot use it." % name)
            self.changed.emit()
        self._run(["list"], listed)

    def remove(self, plugin):
        self._run(["uninstall", plugin["id"], "--scope", "local"], lambda output: self._changed_one(output, "Removed"))

    def update_all(self):
        own = [p for p in self.installed if self.is_own(p)]
        self.message.emit("Updating\u2026" if own else "There are no plugins to update.")
        for plugin in own:
            self._run(["update", plugin["id"], "--scope", "local"],
                      lambda output: self._changed_one(output, "The plugins are up to date"))

    def _changed_one(self, output, text):
        worked, problem = self._result(output)
        self.message.emit(text if worked else problem)
        self.refresh()

    def add_marketplace(self, source):
        self.message.emit("Adding %s\u2026" % source)

        def added(output):
            worked, text = self._result(output)
            if worked:
                self.load_catalogue()
            else:
                self.message.emit("It could not be added. " + text)
        self._run(["marketplace", "add", source, "--scope", "local"], added)

    def stop(self):
        self.jobs.clear()
        self.timer.stop()
        proc, self.proc = self.proc, None
        if proc is not None:
            proc.blockSignals(True)
            proc.kill()
            proc.waitForFinished(2000)


# --- the page ---------------------------------------------------------------

class PluginsPage(QWidget):
    closed = pyqtSignal()

    def __init__(self, manager):
        super().__init__()
        self.manager = manager
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 4)
        top = QHBoxLayout()
        back = named(QPushButton("Back"), "plain")
        back.clicked.connect(lambda: self.closed.emit())
        top.addWidget(named(QLabel("Plugins"), "hero"), 1)
        top.addWidget(back)
        box.addLayout(top)
        box.addWidget(MessageLabel("Claude Code plugins teach FloAI new skills. They work with the Claude models.",
                                   markdown=False, muted=True))
        self.search = named(QLineEdit(), "search")
        self.search.setPlaceholderText("Search plugins")
        self.search.setClearButtonEnabled(True)
        box.addWidget(self.search)
        self.state = MessageLabel("", markdown=False)
        self.state.hide()
        box.addWidget(self.state)
        self.scroll = named(QScrollArea(), "scroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.scroll, 1)
        foot = QHBoxLayout()
        for text, action in (("Add marketplace\u2026", self._add_marketplace), ("Update plugins", manager.update_all)):
            button = named(QPushButton(text), "plain")
            button.clicked.connect(lambda _=False, a=action: a())
            foot.addWidget(button)
        foot.addStretch()
        box.addLayout(foot)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setInterval(200)
        self.delay.timeout.connect(self.show_plugins)
        self.search.textChanged.connect(lambda _: self.delay.start())
        manager.changed.connect(self.show_plugins)
        manager.message.connect(self._say)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.closed.emit()
        else:
            super().keyPressEvent(event)

    def _say(self, text):
        self.state.setText(text)
        self.state.setVisible(bool(text))

    def open(self):
        self._say("")
        self.search.clear()
        self.show_plugins()
        self.manager.refresh()
        if not self.manager.available:
            self.manager.load_catalogue()
        self.search.setFocus()

    def show_plugins(self):
        if self.isHidden():
            return
        page = named(QWidget(), "page")
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 4, 4, 4)
        column.setSpacing(8)
        words = self.search.text().casefold().split()

        def fits(plugin):
            text = " ".join(str(plugin.get(k, "")) for k in ("name", "id", "description")).casefold()
            return all(w in text for w in words)

        shown = [p for p in self.manager.installed if fits(p)]
        if shown:
            column.addWidget(named(QLabel("Installed"), "speaker"))
        on = switched_on()
        for plugin in shown:
            column.addWidget(self._installed_row(plugin, plugin["id"] in on))
        have = {p["id"] for p in self.manager.installed}
        matches = [p for p in self.manager.available if p["pluginId"] not in have and fits(p)]
        if matches:
            column.addWidget(named(QLabel("Available (%d)" % len(matches)), "speaker"))
        for plugin in matches[:MOST_SHOWN]:
            column.addWidget(self._available_row(plugin))
        if len(matches) > MOST_SHOWN:
            column.addWidget(MessageLabel("Type in the search box to find the others.", markdown=False, muted=True))
        elif not matches and not shown and not self.manager.busy():
            column.addWidget(MessageLabel("No plugin found.", markdown=False, muted=True))
        column.addStretch()
        self.scroll.setWidget(page)

    @staticmethod
    def _row():
        row = named(QFrame(), "setup")
        box = QVBoxLayout(row)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(4)
        return row, box

    def _installed_row(self, plugin, on):
        row, box = self._row()
        line = QHBoxLayout()
        name = plugin["id"].split("@")[0]
        found = skills_of(plugin["installPath"])
        tick = named(QCheckBox(name), "tick")
        tick.setChecked(on)
        tick.setEnabled(bool(found))
        tick.setToolTip("Use this plugin in FloAI")
        tick.toggled.connect(lambda value, p=plugin: self.manager.switch(p, value))
        line.addWidget(tick, 1)
        if self.manager.is_own(plugin):
            remove = named(QToolButton(), "voice")
            remove.setIcon(icon("delete"))
            remove.setToolTip("Remove this plugin")
            remove.setAccessibleName("Remove plugin: " + name)
            remove.clicked.connect(lambda _=False, p=plugin: self._remove(p))
            line.addWidget(remove)
        box.addLayout(line)
        text = ", ".join(s.split(":", 1)[1] for s, _ in found) if found else "No skills that FloAI can use"
        if not self.manager.is_own(plugin):
            text += "\nFrom your own Claude Code"
        box.addWidget(MessageLabel(text, markdown=False, muted=True))
        return row

    def _available_row(self, plugin):
        row, box = self._row()
        line = QHBoxLayout()
        name = MessageLabel(plugin.get("name", plugin["pluginId"]), markdown=False)
        font = name.font()
        font.setBold(True)
        name.setFont(font)
        line.addWidget(name, 1)
        button = named(QPushButton("Install"), "plain")
        button.clicked.connect(lambda _=False, p=plugin: self._install(p))
        line.addWidget(button)
        box.addLayout(line)
        about = " ".join(plugin.get("description", "").split())
        if about:
            box.addWidget(MessageLabel(about[:160] + ("\u2026" if len(about) > 160 else ""),
                                       markdown=False, muted=True))
        return row

    def _ask(self, title, text):
        return QMessageBox.question(
            self, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes

    def _install(self, plugin):
        source = plugin.get("source")
        place = (source.get("url") or source.get("repo") or source.get("path")) if isinstance(source, dict) else source
        if self._ask("Install plugin?",
                     "Install \u201c%s\u201d?\n\nIt comes from:\n%s\n\nIts skills are instructions that Claude will "
                     "follow in FloAI, so install only what you trust. Its own programs and connectors are not run, and "
                     "FloAI still asks before it acts, as you have set." % (plugin.get("name"), place or "unknown")):
            self.search.clear()  # so that the new one is seen among the installed ones
            self.manager.install(plugin["pluginId"])

    def _remove(self, plugin):
        if self._ask("Remove plugin?", "Remove \u201c%s\u201d from FloAI?" % plugin["id"].split("@")[0]):
            self.manager.remove(plugin)

    def _add_marketplace(self):
        source, ok = QInputDialog.getText(
            self, "Add marketplace", "A marketplace is a list of plugins that someone publishes.\n"
            "Give its GitHub name (owner/repository), web address or folder:")
        source = source.strip()
        if ok and source and not source.startswith("-"):
            self.manager.add_marketplace(source)
