"""The chat panel."""

import os
import re
import subprocess
import sys
import time

from qgis.core import QgsApplication, QgsProject
from qgis.gui import QgsDockWidget
from qgis.PyQt.QtCore import QEvent, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QCursor, QGuiApplication, QImage
from qgis.PyQt.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox, QScrollArea, QSizePolicy,
    QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from . import plugins, sources, voice
from .chats import Chat, ChatStore, HistoryPage
from .composer import COMMANDS, PICTURES, SHORTCUTS, Input, command_named
from .dialogs import SettingsDialog, login_folder, program
from .engines import CLAUDE, CODEX, PROGRAM, LoginCheck, Runner, codex_models, environment
from .host import ALL, ASK, AUTO, PLAN, ToolHost
from .mcp_server import McpServer
from .prompt import instructions
from .settings import adopt_old_settings, save_setting, setting
from .tools import DATA_EXTENSIONS, DEFINITIONS
from .updates import Updater
from .widgets import (
    DARK, LIGHT, NAME, STYLE, ApprovalCard, Chip, CopyButton, Header, MessageLabel, Note, Picker, PlanCard, SetupCard,
    Speaker, Steps, UpdateBar, UserBubble, Welcome, icon, is_dark, named, restyle,
)

CLAUDE_MODELS = (
    ("claude:", "Claude", "Default Claude model"),
    ("claude:fable", "Fable", "Fable \u2013 most capable, uses most of your limit"),
    ("claude:opus", "Opus", "Opus \u2013 very capable"),
    ("claude:sonnet", "Sonnet", "Sonnet \u2013 balanced"),
    ("claude:haiku", "Haiku", "Haiku \u2013 fastest, uses least of your limit"),
)
EFFORTS = (("", "Default"), ("low", "Low"), ("medium", "Medium"), ("high", "High"), ("xhigh", "Extra high"),
           ("max", "Max"))
MODES = (
    (ASK, "Ask first", "Ask first \u2013 approve every change yourself"),
    (AUTO, "Auto-allow", "Auto-allow \u2013 still asks for code, replacing files and other risky actions"),
    (PLAN, "Plan", "Plan \u2013 only looks, then proposes what to do"),
    (ALL, "Allow everything", "Allow everything \u2013 never asks, until QGIS closes"),
)


class ChatDock(QgsDockWidget):
    def __init__(self, iface):
        super().__init__(NAME)
        self.setObjectName("FloAiDock")
        adopt_old_settings()
        self.iface = iface
        self.host = ToolHost(iface, self)
        self.server = McpServer(self.host)
        folder = os.path.join(QgsApplication.qgisSettingsDirPath(), "floai")
        self.runner = Runner(folder, self.server, [d["name"] for d in DEFINITIONS], self)
        self.plugins = plugins.PluginManager(folder, lambda: program(CLAUDE), login_folder, self)
        self.store = ChatStore(os.path.join(folder, "chats"))
        self.chat = Chat()
        self.turn_start = 0     # where the latest message is in chat.items
        self.last_context = ""  # what was last said about the project in this chat
        self.planning = False   # the last message was sent in plan mode
        self.queue = []         # messages that wait: (text, picture files)
        self.pictures = []      # picture files for the next message
        self.run_engine, self.run_login = CLAUDE, ""  # what the latest message went to
        self.plan_card = None
        self.login_window = None
        self.plan_name = ""
        self.check = LoginCheck(self)
        self.reader = voice.Reader(self)
        self.reply = None
        self.reply_text = ""
        self.steps = None       # the open group of steps
        self.running_steps = {}  # call -> (group, step, record in the chat)
        self.cards = {}         # call -> its approval card
        self.welcome = None
        self.setup = None
        self.last_notice = ""
        self.dark = None
        self.paint_timer = QTimer(self)
        self.paint_timer.setSingleShot(True)
        self.paint_timer.setInterval(80)
        self.paint_timer.timeout.connect(self._paint_reply)
        self.activity = ""
        self.started_at = 0
        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self._tick)
        self.login_timer = QTimer(self)
        self.login_timer.setInterval(1000)
        self.login_timer.timeout.connect(self._login_window_closed)
        self.updater = Updater(self)
        self.updater.found.connect(self._update_found)
        self.updater.nothing_new.connect(lambda: self._update_answer("FloAI %s is the newest version" % self.updater.version))
        self.updater.problem.connect(self._update_problem)
        self.update_asked = False  # the person asked, so also say when there is nothing new
        self.offered = ""          # the version that was offered last
        self.update_timer = QTimer(self)
        self.update_timer.setInterval(5000)
        self.update_timer.timeout.connect(self._look_for_update)
        self.update_timer.start()
        self._build()
        self._apply_theme()
        self._show_welcome()

        self.host.started.connect(self._step_started)
        self.host.progress.connect(self._busy)
        self.host.approval_needed.connect(self._approval)
        self.server.bridge.done.connect(self._step_done)
        self.server.bridge.cancelled.connect(self._call_cancelled)
        self.runner.text.connect(self._reply_piece)
        self.runner.text_break.connect(self._reply_break)
        self.runner.notice.connect(self._notice)
        self.runner.skill.connect(self._skill_used)
        self.runner.finished.connect(self._finished)
        self.check.finished.connect(self._login_checked)
        for signal in self._project_signals():
            signal.connect(self._show_sources)
        self.reader.problem.connect(self._notice)
        self.reader.changed.connect(self._reading_changed)
        self.check_setup()

    # --- building ---

    def _build(self):
        body = self.body = named(QWidget(), "body")
        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.header = Header()
        self.header.new_button.clicked.connect(self.new_chat)
        self.header.history_button.clicked.connect(self._toggle_history)
        self.header.settings_button.clicked.connect(lambda: self._open_settings())
        outer.addWidget(self.header)

        self.scroll = named(QScrollArea(), "scroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        bar = self.scroll.verticalScrollBar()
        self._follow = False  # keep the newest message in view
        bar.sliderMoved.connect(lambda v: setattr(self, "_follow", v >= bar.maximum() - 30))
        bar.actionTriggered.connect(
            lambda _: setattr(self, "_follow", bar.sliderPosition() >= bar.maximum() - 30))
        bar.rangeChanged.connect(lambda low, high: bar.setValue(high) if self._follow else None)
        self.history = HistoryPage()
        self.history.opened.connect(self.open_chat)
        self.history.deleted.connect(self._delete_chat)
        self.history.closed.connect(self._close_history)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.scroll)
        self.pages.addWidget(self.history)
        self.plugins_page = plugins.PluginsPage(self.plugins)
        self.plugins_page.closed.connect(self._close_history)
        self.pages.addWidget(self.plugins_page)
        self.update_bar = UpdateBar()
        self.update_bar.update_wanted.connect(self._update)
        self.update_bar.later.connect(self.update_bar.hide)
        outer.addWidget(self.update_bar)
        outer.addWidget(self.pages, 1)

        foot = QVBoxLayout()
        foot.setContentsMargins(10, 4, 10, 10)
        foot.setSpacing(4)
        self.status = named(QLabel(), "muted")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        foot.addWidget(self.status)
        foot.addWidget(self._build_composer())
        outer.addLayout(foot)
        self.setWidget(body)

    def _build_composer(self):
        self.composer = named(QFrame(), "composer")
        box = QVBoxLayout(self.composer)
        box.setContentsMargins(8, 6, 8, 6)
        box.setSpacing(2)
        self.input = Input(self._mentionable, lambda: plugins.skills() if self.engine() == CLAUDE else [])
        self.input.setPlaceholderText("Ask FloAI about your map")
        self.input.submitted.connect(self.send)
        self.input.command.connect(lambda text: self._command(*command_named(text)))
        self.input.stop_wanted.connect(self._stop)
        self.input.shortcut.connect(self._shortcut)
        self.input.picture.connect(self._attach_picture)
        self.input.files.connect(self.add_files)
        self.input.focus_changed.connect(
            lambda on: restyle(self.composer, "focused", "true" if on else "false"))
        self.input.textChanged.connect(self._input_changed)

        box.addWidget(self.input.suggestions)
        self.chips = QVBoxLayout()  # attached pictures and waiting messages
        self.chips.setSpacing(3)
        box.addLayout(self.chips)
        self.sources_button = named(QToolButton(), "sources")
        self.sources_button.setIcon(icon("layers"))
        self.sources_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.sources_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.sources_button.setToolTip("What FloAI works with. Click to add folders, files or a picture.")
        menu = QMenu(self.sources_button)
        menu.setToolTipsVisible(True)
        menu.aboutToShow.connect(self._fill_sources_menu)
        self.sources_button.setMenu(menu)
        self._show_sources()
        box.addWidget(self.sources_button, 0, Qt.AlignmentFlag.AlignLeft)
        box.addWidget(self.input)

        row = QHBoxLayout()
        row.setSpacing(2)
        self.model = Picker("Model and effort", CLAUDE_MODELS)
        self.effort_menu = QMenu("Effort: how long it thinks", self)
        self._fill_models()
        self.model.changed.connect(self._model_changed)
        self.mode = Picker("When FloAI asks before it acts (Shift+Tab)", MODES)
        self.mode.set(self.host.mode)
        self.mode.changed.connect(self._mode_changed)
        self.send_button = named(QToolButton(), "send")
        self.send_button.setFixedSize(30, 30)
        self.send_button.setIconSize(QSize(16, 16))
        self.send_button.clicked.connect(lambda: self._stop() if self.runner.running() else self.send())
        row.addWidget(self.model)
        row.addWidget(self.mode)
        row.addStretch()
        self.aloud_button = self._voice_button()
        self.aloud_button.setCheckable(True)
        self.aloud_button.setChecked(setting("read_aloud") == "yes")
        self.aloud_button.toggled.connect(self._aloud_toggled)
        self.mic_button = self._voice_button()
        self.mic_button.setIcon(icon("mic"))
        self.mic_button.setToolTip("Speak your message. Windows voice typing turns it into text, using Microsoft's online service.")
        self.mic_button.setAccessibleName("Speak your message")
        self.mic_button.clicked.connect(self.dictate)
        self._show_aloud()
        row.addWidget(self.aloud_button)
        row.addWidget(self.mic_button)
        row.addWidget(self.send_button)
        box.addLayout(row)
        self._input_changed()
        self._show_running(False)
        return self.composer

    def _voice_button(self):
        button = named(QToolButton(), "voice")
        button.setIconSize(QSize(20, 20))
        button.setVisible(voice.AVAILABLE)
        return button

    def sizeHint(self):
        return QSize(400, 640)

    def _apply_theme(self):
        dark = is_dark(self)
        if dark != self.dark:
            self.dark = dark
            self.body.setStyleSheet(STYLE % (DARK if dark else LIGHT))
            for label in self.body.findChildren(MessageLabel):
                label.updateGeometry()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange) and hasattr(self, "body"):
            self._apply_theme()

    def _input_changed(self):
        """Grow from two to seven lines with the text."""
        lines = max(2, min(7, int(self.input.document().size().height())))
        self.input.setFixedHeight(self.input.fontMetrics().lineSpacing() * lines + 12)
        self._update_send()

    def _update_send(self):
        if hasattr(self, "send_button"):
            self.send_button.setEnabled(
                self.runner.running() or bool(self.input.toPlainText().strip() or self.pictures))

    def _show_running(self, running):
        self.send_button.setIcon(icon("stop" if running else "send"))
        tip = "Stop (Esc)" if running else "Send (Enter)"
        self.send_button.setToolTip(tip)
        self.send_button.setAccessibleName(tip)
        self.header.new_button.setEnabled(not running)
        self.header.history_button.setEnabled(not running)
        self._update_send()

    def _busy(self, text):
        """Says what is going on, with the seconds since the message was sent."""
        self.activity = text
        self._tick()

    def _tick(self):
        if self.runner.running():
            self.status.setText("%s  %d s \u00b7 Esc stops" % (self.activity, time.monotonic() - self.started_at))

    # --- setup and settings ---

    def engine(self):
        return self.model.value.split(":")[0]

    def check_setup(self):
        self.check.start(self.engine(), program(self.engine()), login_folder())

    def _login_checked(self, state, plan):
        self.plan_name = plan
        self._remove_setup()
        if self.welcome is not None:
            self.welcome.setVisible(state == LoginCheck.READY)
        if state == LoginCheck.READY:
            return
        windows = sys.platform == "win32"
        terminal = "PowerShell" if windows else "a terminal"
        engine = self.engine()
        name, folder = PROGRAM[engine], login_folder() if engine == CLAUDE else ""
        can_login = False
        if state == LoginCheck.NO_PROGRAM:
            title = "One more step: install " + name
            address = "https://claude.ai/install" if engine == CLAUDE else "https://chatgpt.com/codex/install"
            steps = [("FloAI works through %s. Open %s and run:" % (name, terminal),
                      "irm %s.ps1 | iex" % address if windows else "curl -fsSL %s.sh | bash" % address),
                     ("When it has finished, press Check again. It is found automatically.", "")]
            if engine == CLAUDE:
                steps.append(("If you prefer ChatGPT's Codex, install that instead: it is found automatically too.", ""))
        else:
            title = "One more step: log in to " + name
            command = "'%s' %s" % (program(engine), " ".join(self._login_arguments(engine)))
            if windows:
                command = "& " + command
                if folder:
                    command = "$env:CLAUDE_CONFIG_DIR='%s'; %s" % (folder, command)
            elif folder:
                command = "CLAUDE_CONFIG_DIR='%s' %s" % (folder, command)
            can_login = windows
            steps = [("A window opens and takes you to your browser. If that does not work, open %s and run:" % terminal
                      if windows else "Open %s and run:" % terminal, command)]
        self.setup = SetupCard(title, steps, can_login)
        self.setup.check_again.connect(self.check_setup)
        self.setup.login.connect(self.log_in)
        self._add(self.setup)

    def _remove_setup(self):
        if self.setup is not None:
            self.setup.hide()
            self.setup.deleteLater()
            self.setup = None

    @staticmethod
    def _login_arguments(engine):
        return ["auth", "login"] if engine == CLAUDE else ["login"]

    def log_in(self):
        """Opens the program's own login in a window, and looks again when that closes."""
        engine = self.engine()
        exe = program(engine)
        if exe is None or sys.platform != "win32":
            self._login_checked(LoginCheck.NO_PROGRAM if exe is None else LoginCheck.NO_LOGIN, "")
            return
        env = environment(engine, login_folder())
        self.login_window = subprocess.Popen(
            [exe] + self._login_arguments(engine), env={k: env.value(k) for k in env.keys()},
            creationflags=subprocess.CREATE_NEW_CONSOLE)
        self.login_timer.start()

    def _login_window_closed(self):
        if self.login_window is None or self.login_window.poll() is not None:
            self.login_timer.stop()
            self.login_window = None
            self.check_setup()

    def _open_settings(self, page=SettingsDialog.ASSISTANT):
        dialog = SettingsDialog(self, page)
        if dialog.exec():
            self._fill_models()
            self.check_setup()
            self._show_sources()
        dialog.deleteLater()

    # --- updates ---

    def _look_for_update(self):
        self.update_timer.setInterval(6 * 3600 * 1000)  # the first time is soon after the start
        if setting("check_updates", "yes") == "yes" and self.update_bar.isHidden():
            self.updater.check()

    def _update_found(self, version, news):
        if self.update_asked or version != self.offered:  # "Later" lasts until QGIS starts again
            self.offered = version
            self.update_bar.offer(version, news)
        self._update_answer("")

    def _update_answer(self, text):
        if self.update_asked and not self.runner.running():
            self.status.setText(text)
        self.update_asked = False

    def _update_problem(self, text):
        self.update_timer.setInterval(600 * 1000)  # perhaps it works in ten minutes
        if not self.update_bar.button.isEnabled():  # while updating
            self.update_bar.busy(False)
            self.update_asked = True
        self._update_answer(text)

    def _update(self):
        if self.runner.running():
            self._busy("The update can start when this is finished.")
            return
        self.update_bar.busy(True)
        self.updater.update()

    # --- model and mode ---

    def _fill_models(self):
        """Offers the models of the programs that are on this computer."""
        claude, codex = program(CLAUDE), program(CODEX)
        choices = []
        if claude or not codex:
            choices += [(None, "", "Claude")] + list(CLAUDE_MODELS)
        if codex:
            choices += [(None, "", "Codex"), ("codex:", "Codex", "Default Codex model")]
            choices += [("codex:" + slug, name, name) for slug, name in codex_models()]
        saved = setting("model")
        self.model.value = saved if ":" in saved else "claude:" + saved  # before 0.4 there was only Claude
        self.model.fill(choices)
        self.model.menu().addSeparator()
        self.model.menu().addMenu(self.effort_menu)
        self._show_effort()

    def _model_changed(self, value):
        save_setting("model", value)
        self._show_effort()
        if not self.runner.running():
            self.check_setup()

    def _efforts(self):
        return [e for e in EFFORTS if e[0] != "max" or self.engine() == CLAUDE]

    def _effort(self):
        saved = setting("effort")
        return saved if saved in [e for e, _ in self._efforts()] else ""

    def _show_effort(self):
        self.effort_menu.clear()
        for value, label in self._efforts():
            action = self.effort_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == self._effort())
            action.triggered.connect(lambda _=False, v=value: self._set_effort(v))
        self.model.suffix = " \u00b7 " + dict(EFFORTS)[self._effort()] if self._effort() else ""
        self.model.set(self.model.value)

    def _set_effort(self, value):
        save_setting("effort", value)
        self._show_effort()

    def _set_mode(self, mode):
        self.mode.set(mode)
        self._mode_changed(mode)

    def _mode_changed(self, mode):
        if mode == ALL:
            answer = QMessageBox.warning(
                self, "Allow everything?",
                "FloAI will run Python code, replace files and change data on this computer without asking "
                "you.\n\nText inside map data from other people could mislead it. Use this only with data you "
                "trust.\n\nIt switches off when QGIS closes.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                self.mode.set(self.host.mode)
                return
        self.host.set_mode(mode)
        restyle(self.mode, "alert", "true" if mode == ALL else "false")

    # --- sources and pictures ---

    def _project_signals(self):
        project = QgsProject.instance()
        return project.layersAdded, project.layersRemoved, project.cleared

    def _show_sources(self, *_):
        parts = []
        if sources.attach_layers():
            count = len(QgsProject.instance().mapLayers())
            parts.append("1 open layer" if count == 1 else "%d open layers" % count)
        count = len(sources.load())
        if count:
            parts.append("1 source" if count == 1 else "%d sources" % count)
        self.sources_button.setText(" " + (" + ".join(parts) or "Add sources") + "  \u25be")

    def _fill_sources_menu(self):
        menu = self.sources_button.menu()
        menu.clear()
        attach = menu.addAction("Attach open layers automatically")
        attach.setCheckable(True)
        attach.setChecked(sources.attach_layers())
        attach.setToolTip("FloAI knows every layer open in QGIS, whichever folder it comes from")
        attach.toggled.connect(self._attach_toggled)
        menu.addSeparator()
        menu.addAction("Add folder\u2026").triggered.connect(lambda: self._add_sources(sources.choose_folder(self)))
        menu.addAction("Add files\u2026").triggered.connect(lambda: self._add_sources(sources.choose_files(self)))
        menu.addAction("Attach picture\u2026").triggered.connect(lambda: self._choose_picture())
        added = sources.load()
        if added:
            menu.addSeparator()
        for path in added[:15]:
            name = os.path.basename(path) or path
            entry = menu.addMenu(name.replace("&", "&&") + ("" if os.path.exists(path) else " (not found)"))
            entry.addAction(path.replace("&", "&&")).setEnabled(False)
            entry.addAction("Remove from sources").triggered.connect(lambda _=False, p=path: self._remove_source(p))
        menu.addSeparator()
        menu.addAction("Plugins\u2026").triggered.connect(lambda: self.open_plugins())
        menu.addAction("Manage sources\u2026").triggered.connect(lambda: self._open_settings(SettingsDialog.SOURCES))

    def _attach_toggled(self, on):
        save_setting("attach_layers", "yes" if on else "no")
        self._show_sources()

    def _add_sources(self, paths):
        sources.add(paths)
        self._show_sources()

    def _remove_source(self, path):
        sources.save([p for p in sources.load() if p != path])
        self._show_sources()

    def _mentionable(self):
        """What @ offers: open layers first, then added folders and files."""
        rows = []
        for node in QgsProject.instance().layerTreeRoot().findLayers():
            if node.layer() is not None:
                group = sources.group_path(node)
                name = node.layer().name()
                rows.append((name + ("   in " + group if group and group != name else ""), name))
        return rows + [(path, path) for path in sources.load()]

    def mention_selected(self):
        """Puts the layers selected in the Layers panel into the message."""
        self.setUserVisible(True)
        self.input.insert_mentions([layer.name() for layer in sources.selected_layers(self.iface)])

    def _choose_picture(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Attach pictures", "", "Pictures (%s)" % " ".join("*" + e for e in PICTURES))
        self.add_files(paths)

    def add_files(self, paths):
        """Files dropped on the message box: pictures are attached, map data becomes a source."""
        for path in paths:
            if path.lower().endswith(PICTURES):
                self._attach_picture(QImage(path))
            elif os.path.isdir(path) or path.lower().endswith(DATA_EXTENSIONS):
                self._add_sources([path])
                self.input.insert_mentions([path])
            else:
                self._notice("%s is not a picture or a map file that FloAI can use." % os.path.basename(path))

    def _attach_picture(self, image):
        if image.isNull():
            self._notice("This picture could not be read.")
            return
        try:
            self.pictures.append(self.store.save_image(image))
        except OSError as e:
            self._notice(str(e))
        self._show_chips()

    def _show_chips(self):
        while self.chips.count():
            chip = self.chips.takeAt(0).widget()
            chip.hide()
            chip.deleteLater()
        for number, name in enumerate(self.pictures, 1):
            self._chip("Picture %d" % number, "Remove this picture", self.pictures, name)
        for message in self.queue:
            self._chip("Next: " + (message[0] or "Picture"), "Do not send this message", self.queue, message)
        self._update_send()

    def _chip(self, text, tip, things, thing):
        chip = Chip(text, tip)
        chip.removed.connect(lambda: (things.remove(thing), self._show_chips()))
        self.chips.addWidget(chip)

    # --- shortcuts and commands ---

    def _shortcut(self, name):
        if name == "mode":
            order = (ASK, AUTO, PLAN)
            self._set_mode(order[(order.index(self.host.mode) + 1) % 3] if self.host.mode in order else ASK)
        elif name == "mention":
            self.mention_selected()
        elif name == "new":
            self.new_chat()
        elif name == "history":
            self._toggle_history()
        else:
            self._jump(-1 if name == "previous" else 1)

    def _jump(self, step):
        """Scrolls to the person's previous or next message."""
        bar = self.scroll.verticalScrollBar()
        tops = [w.y() for w in (self.messages.itemAt(i).widget() for i in range(self.messages.count()))
                if isinstance(w, UserBubble)]
        beyond = [y for y in tops if (y < bar.value() - 4 if step < 0 else y > bar.value() + 4)]
        if beyond:
            self._follow = False
            bar.setValue(beyond[-1] if step < 0 else beyond[0])

    def toggle_focus(self):
        if self.input.hasFocus():
            self.iface.mapCanvas().setFocus()
        else:
            self.setUserVisible(True)
            self.input.setFocus()

    def _command(self, name, rest=""):
        if name == "new":
            self.new_chat()
        elif name == "resume":
            self._toggle_history()
        elif name == "plan":
            self._set_mode(PLAN)
            if rest:
                self._submit(rest, [])
        elif name == "mode":
            if rest.lower() in (ASK, AUTO, PLAN):
                self._set_mode(rest.lower())
            else:
                self.mode.showMenu()
        elif name == "model":
            match = [v for v, label in self.model.labels.items() if rest and rest.lower() in (v + " " + label).lower()]
            if match:
                self.model.set(match[0])
                self._model_changed(match[0])
            else:
                self.model.showMenu()
        elif name == "effort":
            if rest.lower() in [e for e, _ in self._efforts() if e]:
                self._set_effort(rest.lower())
            else:
                self.effort_menu.exec(QCursor.pos())
        elif name == "sources":
            self._open_settings(SettingsDialog.SOURCES)
        elif name == "plugins":
            self.open_plugins()
        elif name == "memory":
            self._open_settings(SettingsDialog.INSTRUCTIONS)
        elif name == "settings":
            self._open_settings()
        elif name == "rename":
            self._rename(rest)
        elif name == "copy":
            answers = [i["text"] for i in self.chat.items if i["type"] == "reply"]
            if answers:
                QGuiApplication.clipboard().setText(answers[-1])
            self.status.setText("Copied the last answer" if answers else "There is no answer to copy yet")
        elif name == "export":
            self._export()
        elif name == "status":
            self._say(self._status_text())
        elif name == "update":
            self.update_asked = True
            self.status.setText("Looking for a newer version\u2026")
            self.updater.check()
        elif name == "login":
            self.log_in()
        elif name == "help":
            self._say("**Commands**\n\n%s\n\n**Shortcuts**\n\n%s" % (
                "\n".join("- `/%s` %s" % (n, about) for n, _, about in COMMANDS),
                "\n".join("- **%s** %s" % row for row in SHORTCUTS)))

    def _say(self, text):
        """Shows something that is not part of the conversation."""
        self._close_history()
        self._follow = True
        self._add(MessageLabel(text))

    def _status_text(self):
        engine = self.engine()
        lines = ["**%s**%s" % (PROGRAM[engine], " (%s)" % self.plan_name if self.plan_name else ""),
                 "Program: `%s`" % (program(engine) or "not found"),
                 "Model: %s" % self.model.labels[self.model.value],
                 "Effort: %s" % dict(EFFORTS)[self._effort()],
                 "Mode: %s" % self.mode.labels[self.mode.value],
                 "Sources: %d added, %d open layers" % (len(sources.load()), len(QgsProject.instance().mapLayers()))]
        if engine == CLAUDE:
            lines.insert(2, "Login folder: `%s`" % (login_folder() or "the normal one"))
            lines += ["%s limit: %d%% used" % (w.capitalize(), p) for w, p in self.runner.limits.items()] \
                or ["Usage: shown after Claude reports it"]
        return "\n".join("- " + line if i else line + "\n" for i, line in enumerate(lines))

    def _rename(self, title):
        if not title:
            title, ok = QInputDialog.getText(self, "Rename chat", "Name of this chat", text=self.chat.title)
            if not ok:
                return
        if title.strip():
            self.chat.title = title.strip()[:80]
            self._save_chat()
            self.status.setText("This chat is now called \u201c%s\u201d" % self.chat.title)

    def _export(self):
        text = self.chat.as_text()
        if not text:
            self.status.setText("There is nothing to save yet")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save chat", "FloAI chat.md", "Text (*.md *.txt)")
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("# %s\n\n%s\n" % (self.chat.title, text))
            except OSError as e:
                self._notice("The chat could not be saved: %s" % e)

    # --- voice ---

    def dictate(self):
        """Windows types what it hears into the message box."""
        self.reader.stop()
        self.input.setFocus()
        self.status.setText("Speak after the Windows voice bar appears, then press Enter to send")
        # Wait until the click is over and the box has the focus.
        QTimer.singleShot(200, voice.start_dictation)

    def _aloud_toggled(self, on):
        save_setting("read_aloud", "yes" if on else "no")
        if not on:
            self.reader.stop()
        self._show_aloud()

    def _show_aloud(self):
        on = self.aloud_button.isChecked()
        self.aloud_button.setIcon(icon("speaker_on" if on else "speaker_off"))
        tip = "Answers are read aloud. Click to stop." if on else "Read answers aloud"
        self.aloud_button.setToolTip(tip)
        self.aloud_button.setAccessibleName(tip)

    def _read_aloud(self, text):
        if self.aloud_button.isChecked():
            self.reader.read(text, setting("voice_id"), int(setting("voice_rate", "0")))

    def _reading_changed(self, reading):
        if not self.runner.running():
            self.status.setText("Reading aloud\u2026" if reading else "")

    # --- a turn ---

    def _stop(self):
        if self.runner.running():
            self._cancel_work()
            self.runner.stop()

    def ask(self, text):
        self._submit(text, [])

    def send(self):
        text = self.input.toPlainText().strip()
        pictures, self.pictures = self.pictures, []
        if not text and not pictures:
            return
        self.input.remember(text)
        self.input.clear()
        command, rest = command_named(text)
        if command:
            self.pictures = pictures
            self._command(command, rest)
        else:
            self._submit(text, pictures)
        self._show_chips()

    def _submit(self, text, pictures):
        """Sends a message now, or after the running one."""
        if self.runner.running():
            self.queue.append((text, pictures))
            self._show_chips()
            return
        exe = program(self.engine())
        if exe is None:
            self.input.setPlainText(text)
            self.pictures = pictures
            self.check_setup()  # shows how to install it
            return
        self.reader.stop()
        self.reply_text = ""
        self._remove_setup()
        for card in (self.welcome, self.plan_card):
            if card is not None:
                card.hide()
                card.deleteLater()
        self.welcome = self.plan_card = None
        self._close_history()
        self._follow = True
        self._add(UserBubble(text, [self.store.image_path(p) for p in pictures]))
        self._add(Speaker())
        self.reply = None
        self.steps = None
        self.turn_start = len(self.chat.items)
        self.chat.add("user", text=text, images=pictures)
        self._save_chat()
        login = login_folder() if self.engine() == CLAUDE else ""
        last = self.chat.sessions[-1] if self.chat.sessions else None
        if last and last[:2] == [self.engine(), login]:
            self.runner.session_id = last[2]
            self._run(exe)
        else:  # a new chat, or one that another program or login had so far
            self.runner.session_id = None
            self._run(exe, self.chat.recap(self.turn_start))
        self.started_at = time.monotonic()
        self._busy("Thinking\u2026")
        self.clock.start()
        self._show_running(True)

    def _run(self, exe, recap=""):
        """Sends the latest message, with what the model cannot know otherwise."""
        message = self.chat.items[self.turn_start]
        if self.runner.session_id is None:
            self.last_context, self.planning = "", False
        parts = []
        if recap:
            parts.append("<earlier_conversation>\n%s\n</earlier_conversation>" % recap)
        context = sources.project_context(self.iface) if sources.attach_layers() else ""
        if context and context != self.last_context:
            parts.append(context)
        self.last_context = context
        planning = self.host.mode == PLAN
        if planning or self.planning:
            parts.append("Plan mode is on." if planning else "Plan mode is off.")
        self.planning = planning
        skills = [name for name, _ in plugins.skills()] if self.engine() == CLAUDE else []
        chosen = re.match(r"/([\w.-]+:[\w.-]+)(?:\s|$)", message["text"])
        if chosen and chosen.group(1) in skills:
            parts.append('The person chose the skill "%s". Load it with the Skill tool first.' % chosen.group(1))
        parts.append(message["text"] or "See the picture.")
        self.run_engine, self.run_login = self.engine(), login_folder() if self.engine() == CLAUDE else ""
        self.runner.send(
            self.run_engine, exe, "\n\n".join(parts), instructions(setting("instructions"), bool(skills)),
            [self.store.image_path(p) for p in message["images"] if os.path.isfile(self.store.image_path(p))],
            self.model.value.split(":", 1)[1], self._effort(), self.run_login)

    def _finished(self, error):
        exe = program(self.runner.engine)
        if self.runner.lost_session and exe is not None and self.runner.engine == self.engine():
            # The programs delete old conversations. Tell it this one from our own copy.
            self._run(exe, self.chat.recap(self.turn_start))
            return
        session = [self.run_engine, self.run_login, self.runner.session_id]
        if self.runner.session_id and session not in self.chat.sessions[-1:]:
            self.chat.sessions.append(session)
        answered = bool(self.reply_text) and not error
        self._reply_break()
        self._cancel_work()
        self.steps = None
        self.clock.stop()
        self.status.clear()
        self._show_running(False)
        if answered:
            self._add(CopyButton(self.reply_text))
        if error:
            self._note(error)
            if self.runner.needs_login:
                self._login_checked(LoginCheck.NO_LOGIN, "")
        self._save_chat()
        if error:
            self._take_back_queue()
        elif self.queue:
            message = self.queue.pop(0)
            self._show_chips()
            self._submit(*message)
        else:
            self._read_aloud(self.reply_text)
            if answered and self.planning and self.host.mode == PLAN:
                self.plan_card = self._add(PlanCard(self._plan_answered))

    def _plan_answered(self, auto):
        card, self.plan_card = self.plan_card, None
        if card is None:
            return
        card.hide()
        card.deleteLater()
        if auto is None:
            self.input.setFocus()
        else:
            self._set_mode(AUTO if auto else ASK)
            self._submit("Carry out the plan.", [])

    def _take_back_queue(self):
        """After a stop or a problem, waiting messages go back to the box."""
        if self.queue:
            texts = [text for text, _ in self.queue] + [self.input.toPlainText()]
            for _, pictures in self.queue:
                self.pictures += pictures
            self.queue.clear()
            self.input.setPlainText("\n\n".join(t for t in texts if t))
            self._show_chips()

    def _cancel_work(self):
        self.server.cancel_all()
        for card in self.cards.values():
            card.close_with("Cancelled")
        self.cards.clear()

    # --- chats ---

    def new_chat(self):
        if not self.runner.running():
            self._switch_to(Chat())
            self.check_setup()

    def open_chat(self, chat_id):
        if self.runner.running():
            return
        try:
            chat = self.store.load(chat_id)
        except (OSError, ValueError, KeyError, TypeError):
            QMessageBox.warning(self, NAME, "This chat could not be opened.")
            return
        self._switch_to(chat)
        self.welcome.hide()
        self.welcome.deleteLater()
        self.welcome = None
        self._follow = True
        answer = ""
        for item in chat.items:
            kind = item["type"]
            if kind == "user":
                if answer:
                    self._add(CopyButton(answer))
                    answer = ""
                self._add(UserBubble(item["text"], [self.store.image_path(p) for p in item["images"]]))
                self._add(Speaker())
            elif kind == "reply":
                answer = item["text"]
                self._add(MessageLabel(answer))
            elif kind == "note":
                self._add(Note(item["text"]))
            elif kind == "steps":
                group = self._add(Steps())
                for text, worked, details in item["steps"]:
                    group.finish(group.add(text, details), worked)
        if answer:
            self._add(CopyButton(answer))
        self.input.earlier = [i["text"] for i in chat.items if i["type"] == "user" and i["text"]]
        self.check_setup()
        self.input.setFocus()

    def _switch_to(self, chat):
        self._cancel_work()
        self.reader.stop()
        self.chat = chat
        self.last_context = ""
        self.planning = False
        self.steps = self.reply = self.plan_card = None
        self.reply_text = ""
        self.host.allowed_in_chat.clear()
        self.last_notice = ""
        self.running_steps.clear()
        self.status.clear()
        self._close_history()
        self._show_welcome()

    def _save_chat(self):
        if not self.chat.title:  # nothing was asked yet
            return
        try:
            self.store.save(self.chat)
        except OSError as e:
            self._notice("This chat could not be saved: %s" % e)

    def _toggle_history(self):
        if self.pages.currentWidget() is self.history:
            self._close_history()
        elif not self.runner.running():
            self.history.search.clear()
            self.history.show_chats(self.store.all(), self.chat.id)
            self.pages.setCurrentWidget(self.history)
            self.history.search.setFocus()

    def open_plugins(self):
        self.pages.setCurrentWidget(self.plugins_page)
        self.plugins_page.open()

    def _close_history(self):
        self.pages.setCurrentWidget(self.scroll)

    def _delete_chat(self, chat_id):
        try:
            self.store.delete(self.store.load(chat_id), program(CODEX))
        except (OSError, ValueError, KeyError, TypeError) as e:
            QMessageBox.warning(self, NAME, "This chat could not be deleted: %s" % e)
        if chat_id == self.chat.id:
            self._switch_to(Chat())
            self.check_setup()
            self._toggle_history()
        else:
            self.history.show_chats(self.store.all(), self.chat.id)

    # --- output ---

    def _show_welcome(self):
        page = named(QWidget(), "page")
        self.messages = QVBoxLayout(page)
        self.messages.setContentsMargins(12, 8, 12, 8)
        self.messages.setSpacing(8)
        self.messages.addStretch()
        self._follow = False
        self.setup = None
        self.scroll.setWidget(page)  # deletes the previous page
        self.welcome = Welcome()
        self.welcome.asked.connect(self.ask)
        self._add(self.welcome)

    def _add(self, widget):
        self.messages.insertWidget(self.messages.count() - 1, widget)
        return widget

    def _reply_break(self):
        self._paint_reply()
        self.reply = None

    def _reply_piece(self, text):
        if self.reply is None:
            if not text.strip():
                return
            self.reply = self._add(MessageLabel())
            self.reply_item = self.chat.add("reply", text="")
            self.reply_text = ""
            self.steps = None
            self._busy("Writing\u2026")
        self.reply_text += text
        if not self.paint_timer.isActive():
            self.paint_timer.start()

    def _paint_reply(self):
        self.paint_timer.stop()
        if self.reply is not None:
            self.reply.setText(self.reply_text)
            self.reply_item["text"] = self.reply_text

    def _note(self, text):
        self.steps = None
        self._add(Note(text))
        self.chat.add("note", text=text)

    def _notice(self, text):
        if text != self.last_notice:
            self.last_notice = text
            self._note(text)

    def _step_started(self, call, text, details):
        self._reply_break()
        if self.steps is None:
            self.steps = self._add(Steps())
            self.steps_item = self.chat.add("steps", steps=[])
        record = [text, False, details]  # worked: set when it has
        self.steps_item["steps"].append(record)
        self.running_steps[call] = self.steps, self.steps.add(text, details), record
        self._busy("Working\u2026")

    def _skill_used(self, name):
        call = object()  # shown like a step, although nothing of QGIS is involved
        self._step_started(call, "Using the skill %s" % name, "")
        self._step_done(call, True)

    def _step_done(self, call, ok):
        if call in self.running_steps:
            group, step, record = self.running_steps.pop(call)
            group.finish(step, ok)
            record[1] = ok
            if not self.runner.running():  # it ended after the turn did
                self._save_chat()
            if self.runner.running() and not self.running_steps:
                self._busy("Thinking\u2026")

    def _approval(self, call, title, details, risky):
        self._reply_break()
        self.steps = None
        self._busy("Waiting for your approval")
        card = ApprovalCard(
            title, details, lambda allowed, repeat: self.host.answer(call, allowed, repeat), can_repeat=not risky)
        self.cards[call] = card
        self._add(card)
        self.setUserVisible(True)
        self._read_aloud("I need your approval. " + title)

    def _call_cancelled(self, call):
        if call in self.cards:
            self.cards[call].close_with("Cancelled")

    def shutdown(self):
        for signal in self._project_signals():
            signal.disconnect(self._show_sources)
        self.clock.stop()
        self.login_timer.stop()
        self.update_timer.stop()
        self.updater.stop()
        self.plugins.stop()
        self._cancel_work()
        self.check.stop()
        self.reader.shutdown()
        self.runner.shutdown()
        self.server.stop()
