"""The parts that the chat panel is made of, and their colours."""

import os

from qgis.PyQt.QtCore import QSize, Qt, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices, QFontDatabase, QGuiApplication, QIcon, QPixmap
from qgis.PyQt.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QPlainTextEdit, QPushButton, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

NAME = "FloAI"
TAGLINE = "AI assistant for maps"

LIGHT = dict(bg="#ffffff", text="#1d2622", muted="#5d6a64", line="#d5ddd9", bubble="#e4f1eb", hover="#eef3f0",
             accent="#1f7a5c", accent_hover="#186249", link="#1f7a5c", warn="#8a5200", warn_bg="#fff6e4",
             warn_line="#e0a030", code="#f3f6f4", disabled="#b9c4bf")
DARK = dict(bg="#1e2422", text="#e8eeeb", muted="#a5b2ac", line="#3a4541", bubble="#27453a", hover="#2b3431",
            accent="#23805f", accent_hover="#2b9670", link="#6fd0ac", warn="#f4c26b", warn_bg="#332a18",
            warn_line="#a87723", code="#171c1a", disabled="#4b5753")

STYLE = """
#body, #page, #scroll { background: %(bg)s; border: none; }
#body QLabel { color: %(text)s; background: transparent; }
#body QLabel#muted { color: %(muted)s; }

#header { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #114a37, stop:1 #238a68); }
#header QLabel#brand { color: #ffffff; font-size: 22px; font-weight: bold; }
#header QLabel#tagline { color: #d7efe5; font-size: 11px; }
#header QToolButton { background: transparent; border: none; border-radius: 6px; padding: 5px; }
#header QToolButton:hover, #header QToolButton:focus { background: rgba(255, 255, 255, 50); }
#header QToolButton:disabled { background: transparent; }

#bubble { background: %(bubble)s; border-radius: 10px; }
#body QLabel#speaker { color: %(link)s; }
#hero { font-size: 16px; font-weight: bold; }
#body QPushButton#chip { text-align: left; color: %(text)s; background: %(bg)s; border: 1px solid %(line)s;
    border-radius: 8px; padding: 8px 10px; }
#body QPushButton#chip:hover, #body QPushButton#chip:focus { background: %(hover)s; border-color: %(accent)s; }

#body QLineEdit#search { background: %(bg)s; color: %(text)s; border: 1px solid %(line)s; border-radius: 8px;
    padding: 6px 8px; }
#body QLineEdit#search:focus { border-color: %(accent)s; }
#sources { color: %(muted)s; background: transparent; border: none; border-radius: 6px; padding: 2px 4px; }
#sources:hover, #sources:focus { background: %(hover)s; color: %(text)s; }
#sources::menu-indicator { image: none; width: 0; }
#body QCheckBox#tick { color: %(text)s; font-weight: bold; }
#attached { background: %(hover)s; border-radius: 8px; }
#attached QToolButton { color: %(muted)s; }
#body QListWidget#suggestions { background: %(bg)s; color: %(text)s; border: none; border-bottom: 1px solid %(line)s; }
#body QListWidget#suggestions::item { padding: 4px 6px; border-radius: 6px; }
#body QListWidget#suggestions::item:hover { background: %(hover)s; }
#body QListWidget#suggestions::item:selected { background: %(bubble)s; color: %(text)s; }

#update { background: %(bubble)s; border-bottom: 1px solid %(line)s; }
#steps { color: %(muted)s; background: transparent; border: none; border-radius: 6px; padding: 3px 4px; }
#steps:hover, #steps:focus { background: %(hover)s; }
#stepList { border-left: 2px solid %(line)s; }

#card { background: %(warn_bg)s; border: 1px solid %(warn_line)s; border-radius: 10px; }
#card[answered="true"] { background: %(bg)s; border-color: %(line)s; }
#note { background: %(warn_bg)s; border-radius: 8px; }
#body #note QLabel { color: %(warn)s; }
#setup { background: %(bg)s; border: 1px solid %(line)s; border-radius: 10px; }
#body QPlainTextEdit#code { background: %(code)s; color: %(text)s; border: 1px solid %(line)s; border-radius: 6px; }

#body QPushButton#primary { background: %(accent)s; color: #ffffff; border: 1px solid %(accent)s;
    border-radius: 6px; padding: 5px 14px; font-weight: bold; }
#body QPushButton#primary:hover, #body QPushButton#primary:focus { background: %(accent_hover)s; }
#body QPushButton#plain { background: %(bg)s; color: %(text)s; border: 1px solid %(line)s;
    border-radius: 6px; padding: 5px 12px; }
#body QPushButton#plain:hover, #body QPushButton#plain:focus { background: %(hover)s; border-color: %(accent)s; }

#body QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
#body QScrollBar::handle:vertical { background: %(disabled)s; border-radius: 3px; min-height: 30px; margin: 2px; }
#body QScrollBar::handle:vertical:hover { background: %(muted)s; }
#body QScrollBar::add-line:vertical, #body QScrollBar::sub-line:vertical { height: 0; }
#body QScrollBar::add-page:vertical, #body QScrollBar::sub-page:vertical { background: transparent; }

#composer { background: %(bg)s; border: 1px solid %(line)s; border-radius: 12px; }
#composer[focused="true"] { border-color: %(accent)s; }
#body QPlainTextEdit#input { background: transparent; color: %(text)s; border: none; }
#picker { color: %(muted)s; background: transparent; border: none; border-radius: 6px; padding: 4px 6px; }
#picker:hover, #picker:focus { background: %(hover)s; color: %(text)s; }
#picker[alert="true"] { color: %(warn)s; background: %(warn_bg)s; font-weight: bold; }
#picker::menu-indicator { image: none; width: 0; }
#voice { background: transparent; border: none; border-radius: 6px; padding: 4px; }
#voice:hover, #voice:focus { background: %(hover)s; }
#send { background: %(accent)s; border: none; border-radius: 15px; }
#send:hover, #send:focus { background: %(accent_hover)s; }
#send:disabled { background: %(disabled)s; }
"""


def icon(name):
    return QIcon(os.path.join(os.path.dirname(__file__), "icons", name + ".svg"))


def is_dark(widget):
    return widget.palette().window().color().lightness() < 128


def restyle(widget, name, value):
    """Set a property that the style sheet looks at."""
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def named(widget, name):
    widget.setObjectName(name)
    return widget


class MessageLabel(QLabel):
    def __init__(self, text="", markdown=True, muted=False):
        super().__init__()
        if muted:
            self.setObjectName("muted")
        self.setTextFormat(Qt.TextFormat.MarkdownText if markdown else Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                     | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.linkActivated.connect(self._open)
        self.setText(text)

    # Exactly as tall as the text at the current width. The default hints assume
    # a narrower label, which leaves growing blank space in a scroll area.
    def sizeHint(self):
        return QSize(0, self.heightForWidth(max(self.width(), 50)))

    minimumSizeHint = sizeHint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.updateGeometry()

    def _open(self, link):
        url = QUrl(link)
        if url.scheme() in ("http", "https"):  # never local files or programs
            QDesktopServices.openUrl(url)


class Header(QFrame):
    """Name and tagline, with the New chat, Previous chats and Settings buttons."""

    def __init__(self):
        super().__init__()
        self.setObjectName("header")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 8, 10)
        row.setSpacing(10)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(named(QLabel(NAME), "brand"))
        tagline = named(QLabel(TAGLINE), "tagline")
        tagline.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        words.addWidget(tagline)
        row.addLayout(words, 1)
        self.new_button = self._button("new", "New chat (Ctrl+N)")
        self.history_button = self._button("history", "Previous chats (Ctrl+R)")
        self.settings_button = self._button("settings", "Settings")
        row.addWidget(self.new_button)
        row.addWidget(self.history_button)
        row.addWidget(self.settings_button)

    def _button(self, name, tip):
        button = QToolButton()
        button.setIcon(icon(name))
        button.setIconSize(QSize(18, 18))
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        return button


class Picker(QToolButton):
    """A small button that opens a menu of choices."""

    changed = pyqtSignal(str)

    def __init__(self, tip, choices):
        """choices: see fill()"""
        super().__init__()
        self.setObjectName("picker")
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setMenu(QMenu(self))
        self.suffix = ""  # shown after the choice
        self.value = None
        self.fill(choices)

    def fill(self, choices):
        """choices: (value, short label, menu text); without a value it is a heading."""
        menu = self.menu()
        menu.clear()
        self.labels, self.items = {}, {}
        for value, label, text in choices:
            if value is None:
                if menu.actions():
                    menu.addSeparator()
                menu.addAction(text).setEnabled(False)
                continue
            action = menu.addAction(text)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, v=value: self._chosen(v))
            self.labels[value], self.items[value] = label, action
        self.set(self.value)

    def set(self, value):
        self.value = value if value in self.labels else next(iter(self.labels))
        self.setText(self.labels[self.value] + self.suffix + "  ▾")
        for v, action in self.items.items():
            action.setChecked(v == self.value)

    def _chosen(self, value):
        before = self.value
        self.set(value)
        if self.value != before:
            self.changed.emit(self.value)


class Welcome(QWidget):
    asked = pyqtSignal(str)

    SUGGESTIONS = (
        "What layers do I have, and what is in them?",
        "Which GIS files are in my sources?",
        "Colour a layer by one of its fields and add labels",
        "Show the total area per category, in hectares",
    )

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 14, 0, 0)
        box.setSpacing(8)
        title = named(QLabel("What shall we do with your map?"), "hero")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        title.setWordWrap(True)
        box.addWidget(title)
        box.addSpacing(4)
        self.chips = []
        for text in self.SUGGESTIONS:
            chip = named(QPushButton(text), "chip")
            chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            chip.setToolTip(text)
            chip.clicked.connect(lambda _=False, t=text: self.asked.emit(t))
            box.addWidget(chip)
            self.chips.append(chip)
        box.addSpacing(4)
        box.addWidget(MessageLabel(
            "Type / for commands and @ to mention a layer.\n\nYour messages, and the layer names, sample values, "
            "results and map pictures needed to answer, are sent to the model you choose: Anthropic (Claude) or "
            "OpenAI (Codex), through your own login.", markdown=False, muted=True))


class SetupCard(QFrame):
    """Says what is missing before the first message can be sent."""

    check_again = pyqtSignal()
    login = pyqtSignal()

    def __init__(self, title, steps, can_login=False):
        """steps: (explanation, command to copy or "")"""
        super().__init__()
        self.setObjectName("setup")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 12, 12, 12)
        heading = MessageLabel("**%s**" % title)
        box.addWidget(heading)
        if can_login:
            button = named(QPushButton("Log in\u2026"), "primary")
            button.clicked.connect(lambda: self.login.emit())
            box.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        for number, (text, command) in enumerate(steps, 1):
            box.addWidget(MessageLabel("%d. %s" % (number, text) if len(steps) > 1 else text, markdown=False))
            if command:
                line = named(QPlainTextEdit(command), "code")
                line.setReadOnly(True)
                line.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
                line.setFixedHeight(line.fontMetrics().lineSpacing() * 2 + 14)
                box.addWidget(line)
                copy = named(QPushButton("Copy"), "plain")
                copy.clicked.connect(lambda _=False, c=command: QGuiApplication.clipboard().setText(c))
                box.addWidget(copy, 0, Qt.AlignmentFlag.AlignLeft)
        again = named(QPushButton("Check again"), "plain" if can_login else "primary")
        again.clicked.connect(lambda: self.check_again.emit())
        box.addWidget(again, 0, Qt.AlignmentFlag.AlignLeft)


class UserBubble(QWidget):
    def __init__(self, text, pictures=()):
        """pictures: file paths"""
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(36, 4, 0, 4)
        bubble = named(QFrame(), "bubble")
        inner = QVBoxLayout(bubble)
        inner.setContentsMargins(11, 8, 11, 8)
        for path in pictures:
            picture = QPixmap(path)
            if not picture.isNull():
                label = QLabel()
                label.setPixmap(picture.scaled(220, 160, Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))
                inner.addWidget(label)
        if text:
            inner.addWidget(MessageLabel(text, markdown=False))
        row.addWidget(bubble)


class Speaker(QWidget):
    """The name above each answer."""

    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(6)
        name = named(QLabel(NAME), "speaker")
        font = name.font()
        font.setBold(True)
        name.setFont(font)
        row.addWidget(name)
        row.addStretch()


class CopyButton(QToolButton):
    """Under an answer: copies its text."""

    def __init__(self, text):
        super().__init__()
        self.setObjectName("steps")
        self.setText("Copy")
        self.setToolTip("Copy this answer")
        self.clicked.connect(lambda: (QGuiApplication.clipboard().setText(text), self.setText("Copied")))


class Chip(QFrame):
    """A line above the message box, for an attached picture or a waiting message."""

    removed = pyqtSignal()

    def __init__(self, text, tip):
        super().__init__()
        self.setObjectName("attached")
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 2, 2, 2)
        row.setSpacing(4)
        label = QLabel(" ".join(text.split()))
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        label.setToolTip(text)
        row.addWidget(label, 1)
        button = named(QToolButton(), "voice")
        button.setText("\u2715")
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        button.clicked.connect(lambda: self.removed.emit())
        row.addWidget(button)


class UpdateBar(QFrame):
    """Under the header: there is a newer version."""

    update_wanted = pyqtSignal()
    later = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("update")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 8, 12, 8)
        self.label = MessageLabel("", markdown=False)
        box.addWidget(self.label)
        row = QHBoxLayout()
        self.button = named(QPushButton("Update now"), "primary")
        self.button.clicked.connect(lambda: self.update_wanted.emit())
        self.later_button = named(QPushButton("Later"), "plain")
        self.later_button.clicked.connect(lambda: self.later.emit())
        row.addWidget(self.button)
        row.addWidget(self.later_button)
        row.addStretch()
        box.addLayout(row)
        self.hide()

    def offer(self, version, news):
        self.label.setText("FloAI %s is available. %s" % (version, news))
        self.busy(False)
        self.show()

    def busy(self, on):
        self.button.setText("Updating\u2026" if on else "Update now")
        self.button.setEnabled(not on)
        self.later_button.setEnabled(not on)


class PlanCard(QFrame):
    """After a plan: carry it out?"""

    def __init__(self, on_answer):
        """on_answer(auto): True = allow ordinary changes without asking; None = keep planning"""
        super().__init__()
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.addWidget(MessageLabel("**Carry out this plan?**"))
        self.buttons = []
        for text, name, auto in (("Yes, and auto-allow changes", "primary", True),
                                 ("Yes, ask me before each change", "plain", False),
                                 ("No, keep planning", "plain", None)):
            button = named(QPushButton(text), name)
            button.clicked.connect(lambda _=False, a=auto: on_answer(a))
            box.addWidget(button)
            self.buttons.append(button)


class Note(QFrame):
    def __init__(self, text):
        super().__init__()
        self.setObjectName("note")
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 7, 10, 7)
        box.addWidget(MessageLabel(text, markdown=False))


class Steps(QWidget):
    """The actions of one stretch of work: one line, which opens to a list."""

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        self.button = named(QToolButton(), "steps")
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.button.setCheckable(True)
        self.button.toggled.connect(self._toggled)
        box.addWidget(self.button)
        self.list = named(QFrame(), "stepList")
        self.rows = QVBoxLayout(self.list)
        self.rows.setContentsMargins(10, 2, 0, 2)
        self.rows.setSpacing(2)
        self.list.hide()
        outer = QHBoxLayout()
        outer.setContentsMargins(10, 0, 0, 0)
        outer.addWidget(self.list)
        box.addLayout(outer)
        self.steps = []  # [text, state, label, details]; state: None while running, then True or False
        self._toggled(False)

    def _toggled(self, is_open):
        self.list.setVisible(is_open)
        self.button.setArrowType(Qt.ArrowType.DownArrow if is_open else Qt.ArrowType.RightArrow)

    def add(self, text, details=""):
        label = MessageLabel("", markdown=False, muted=True)
        step = [text, None, label, details]
        self.steps.append(step)
        self.rows.addWidget(label)
        if details:  # what was allowed without asking
            view = named(QPlainTextEdit(details), "code")
            view.setReadOnly(True)
            view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
            view.setFixedHeight(view.fontMetrics().lineSpacing() * min(10, details.count("\n") + 2) + 14)
            self.rows.addWidget(view)
        self._show()
        return step

    def finish(self, step, ok):
        if step[1] is None:
            step[1] = ok
            self._show()

    def _show(self):
        for text, state, label, _ in self.steps:
            label.setText({None: "… ", True: "✓ ", False: "✗ "}[state] + text)
        running = [s for s in self.steps if s[1] is None]
        failed = sum(s[1] is False for s in self.steps)
        if running:
            summary = running[-1][0] + "…"
        elif len(self.steps) == 1:
            summary = self.steps[0][0] + (" – did not work" if failed else "")
        else:
            summary = "%d steps done" % (len(self.steps) - failed) + (", %d did not work" % failed if failed else "")
        self.button.setText(summary)
        self.button.setToolTip("Show or hide what was done")


class ApprovalCard(QFrame):
    """Asks before an action. can_repeat: offer to allow the same kind for the whole chat."""

    def __init__(self, title, details, on_answer, can_repeat=False):
        super().__init__()
        self.on_answer = on_answer
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        heading = MessageLabel(title, markdown=False)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        box.addWidget(heading)
        view = named(QPlainTextEdit(details), "code")
        view.setReadOnly(True)
        view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        view.setFixedHeight(view.fontMetrics().lineSpacing() * min(16, details.count("\n") + 3) + 16)
        box.addWidget(view)
        self.allow = named(QPushButton("Allow"), "primary")
        self.repeat = named(QPushButton("Allow in this chat"), "plain")
        self.repeat.setToolTip("Do not ask again for this kind of action until you start a new chat")
        self.deny = named(QPushButton("Don't allow"), "plain")
        self.allow.clicked.connect(lambda: self.close_with("Allowed", True))
        self.repeat.clicked.connect(lambda: self.close_with("Allowed in this chat", True, True))
        self.deny.clicked.connect(lambda: self.close_with("Not allowed", False))
        self.buttons = QWidget()
        row = QHBoxLayout(self.buttons)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.allow)
        row.addWidget(self.repeat)
        row.addWidget(self.deny)
        row.addStretch()
        self.repeat.setVisible(can_repeat)
        box.addWidget(self.buttons)
        self.state = named(QLabel(), "muted")
        self.state.hide()
        box.addWidget(self.state)

    def close_with(self, text, allowed=None, repeat=False):
        if not self.allow.isEnabled():
            return
        for button in (self.allow, self.repeat, self.deny):
            button.setEnabled(False)
        self.buttons.hide()
        self.state.setText(text)
        self.state.show()
        restyle(self, "answered", "true")
        if allowed is not None:
            # Let the panel repaint first; the action may take a while.
            QTimer.singleShot(0, lambda: self.on_answer(allowed, repeat))
