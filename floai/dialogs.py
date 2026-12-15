"""The settings window."""

from qgis.gui import QgsFileWidget
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QSizePolicy, QTabWidget, QVBoxLayout, QWidget,
)

from . import sources, voice
from .composer import SHORTCUTS
from .engines import CLAUDE, CODEX, PROGRAM, LoginCheck, default_login_folder, find_all, find_program
from .settings import save_setting, setting
from .updates import current_version

SPEEDS = (("Slow", "-3"), ("Normal", "0"), ("Fast", "3"))
PATH_SETTING = {CLAUDE: "claude_path", CODEX: "codex_path"}


def login_folder():
    return setting("login_folder", default_login_folder())


def program(engine):
    """The program file to use, or None."""
    return find_program(engine, setting(PATH_SETTING[engine]))


def text_label(text=""):
    """A label whose text can be selected and copied."""
    label = QLabel(text)
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                  | Qt.TextInteractionFlag.TextSelectableByKeyboard)
    return label


class ProgramChoice(QWidget):
    """Offers every copy of a program that is found, so that nobody has to type a path."""

    def __init__(self, engine, on_change):
        super().__init__()
        self.engine = engine
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.box = QComboBox()
        self.box.setEditable(True)  # so that the path can be selected and copied
        self.box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.box.lineEdit().setReadOnly(True)
        self.box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.box.setMinimumContentsLength(30)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.box, 1)
        row.addWidget(browse)
        self.detect(setting(PATH_SETTING[engine]))
        self.box.currentIndexChanged.connect(lambda _: on_change())

    def detect(self, chosen=None):
        """Searches the computer again."""
        chosen = self.value() if chosen is None else chosen
        found = find_all(self.engine)
        self.box.blockSignals(True)
        self.box.clear()
        self.box.addItem("Automatic: " + (found[0] if found else "not found on this computer"), "")
        for path in found + ([chosen] if chosen and chosen not in found else []):
            self.box.addItem(path, path)
        self.box.setCurrentIndex(self.box.findData(chosen))
        self.box.lineEdit().setCursorPosition(0)
        self.box.blockSignals(False)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Find %s" % PROGRAM[self.engine])
        if path:
            self.box.addItem(path, path)
            self.box.setCurrentIndex(self.box.count() - 1)

    def value(self):
        return self.box.currentData() or ""


class SettingsDialog(QDialog):
    ASSISTANT, SOURCES, INSTRUCTIONS = 0, 1, 2

    def __init__(self, parent, page=ASSISTANT):
        super().__init__(parent)
        self.setWindowTitle("FloAI settings")
        self.setMinimumWidth(580)
        self.voices_loaded = False
        box = QVBoxLayout(self)
        self.tabs = QTabWidget()
        box.addWidget(self.tabs)
        self._assistant_page()
        self._sources_page()
        self._instructions_page()
        if voice.AVAILABLE:
            self._voice_page()
        self._shortcuts_page()
        self.tabs.setCurrentIndex(page)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.test()

    def _page(self, title):
        page = QWidget()
        self.tabs.addTab(page, title)
        return page

    def _form(self, title):
        form = QFormLayout(self._page(title))
        form.setVerticalSpacing(6)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        return form

    def _hint(self, form, text):
        label = text_label(text)
        label.setContentsMargins(0, 0, 0, 10)
        form.addRow("", label)

    def _assistant_page(self):
        form = self._form("Assistant")
        self.programs, self.states, self.checks = {}, {}, {}
        for engine in (CLAUDE, CODEX):
            self.programs[engine] = ProgramChoice(engine, self.test)
            form.addRow(PROGRAM[engine], self.programs[engine])
            if engine == CLAUDE:
                self.login = QgsFileWidget()
                self.login.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
                self.login.setFilePath(login_folder())
                self.login.fileChanged.connect(lambda _: self.test())
                form.addRow("Claude login folder", self.login)
            self.states[engine] = text_label()
            self.states[engine].setContentsMargins(0, 0, 0, 10)
            form.addRow("", self.states[engine])
            check = self.checks[engine] = LoginCheck(self)
            check.finished.connect(lambda state, plan, e=engine: self._show_state(e, state, plan))
        self._hint(form, "You need only one of the two. Both are found automatically; choose a file only if you want a "
                         "different copy. Leave the login folder empty for the normal Claude login, or use "
                         ".claude-vscode for the login of Claude Code for VS Code.")
        again = QPushButton("Detect again")
        again.clicked.connect(self._detect)
        form.addRow("", again)
        self.updates = QCheckBox("Tell me when there is a newer version")
        self.updates.setToolTip("FloAI then looks at its page on GitHub when QGIS starts")
        self.updates.setChecked(setting("check_updates", "yes") == "yes")
        form.addRow("FloAI " + current_version(), self.updates)

    def _sources_page(self):
        page = QVBoxLayout(self._page("Sources"))
        page.addWidget(text_label("Folders and files that FloAI searches. The layers open in QGIS are attached by "
                                  "themselves, whichever folder they are in."))
        self.sources = sources.SourceList()
        page.addWidget(self.sources)
        page.addStretch()

    def _instructions_page(self):
        page = QVBoxLayout(self._page("Instructions"))
        page.addWidget(text_label("What FloAI should always know or do, in every chat. For example: give areas in "
                                  "hectares and acres; answer in Hindi; my sector layer is called Sector_Boundary."))
        self.instructions = QPlainTextEdit(setting("instructions"))
        page.addWidget(self.instructions, 1)

    def _voice_page(self):
        form = self._form("Voice")
        self.voice = QComboBox()
        self.voice.addItem("Automatic", "")
        self.speed = QComboBox()
        for label, value in SPEEDS:
            self.speed.addItem(label, value)
        self.speed.setCurrentIndex(self.speed.findData(setting("voice_rate", "0")))
        self.reader = voice.Reader(self)
        self.reader.voices.connect(self._show_voices)
        self.finished.connect(self.reader.shutdown)
        listen = QPushButton("Listen")
        listen.clicked.connect(lambda: self.reader.read(
            "Hello, I am FloAI. This is how I sound.", self.voice.currentData(), int(self.speed.currentData())))
        row = QHBoxLayout()
        row.addWidget(self.voice, 1)
        row.addWidget(self.speed)
        row.addWidget(listen)
        form.addRow("Reading voice", row)
        self._hint(form, "Add more voices, such as Hindi or Indian English, in Windows Settings > Time & language > "
                         "Speech.")
        self.reader.list_voices()

    def _shortcuts_page(self):
        form = self._form("Shortcuts")
        for keys, about in SHORTCUTS:
            form.addRow(keys, text_label(about))
        self._hint(form, "Change Alt+K and Ctrl+Alt+F in QGIS under Settings > Keyboard Shortcuts.")

    def _show_voices(self, voices):
        for voice_id, name in voices:
            self.voice.addItem(name, voice_id)
        self.voice.setCurrentIndex(max(0, self.voice.findData(setting("voice_id"))))
        self.voices_loaded = True

    def _detect(self):
        for choice in self.programs.values():
            choice.detect()
        self.test()

    def test(self):
        for engine, check in self.checks.items():
            self.states[engine].setText("Checking…")
            check.start(engine, find_program(engine, self.programs[engine].value()), self.login.filePath().strip())

    def _show_state(self, engine, state, plan):
        self.states[engine].setText({
            LoginCheck.READY: "✓ Installed and logged in%s" % (" (%s)" % plan if plan else ""),
            LoginCheck.NO_LOGIN: "✗ Installed, but not logged in. Choose it below the message box, then type /login.",
            LoginCheck.NO_PROGRAM: "✗ Not found on this computer",
        }[state])

    def done(self, result):
        for check in self.checks.values():
            check.stop()
        super().done(result)

    def accept(self):
        sources.save(self.sources.paths())
        save_setting("check_updates", "yes" if self.updates.isChecked() else "no")
        save_setting("instructions", self.instructions.toPlainText().strip())
        for engine, choice in self.programs.items():
            save_setting(PATH_SETTING[engine], choice.value())
        save_setting("login_folder", self.login.filePath().strip())
        if voice.AVAILABLE:
            save_setting("voice_rate", self.speed.currentData())
            if self.voices_loaded:
                save_setting("voice_id", self.voice.currentData())
        super().accept()
