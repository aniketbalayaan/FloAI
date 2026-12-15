"""The message box: shortcuts, / commands, @ mentions, earlier messages, pictures and dropped files."""

import os
import re
import time

from qgis.core import QgsMimeDataUtils
from qgis.PyQt.QtCore import QEvent, Qt, pyqtSignal
from qgis.PyQt.QtGui import QImage, QTextCursor
from qgis.PyQt.QtWidgets import QFrame, QListWidget, QListWidgetItem, QPlainTextEdit

from .widgets import named

PICTURES = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")

# name, other names, what it does
COMMANDS = (
    ("new", ("clear",), "Start a new chat"),
    ("resume", ("history", "continue"), "Go to a previous chat"),
    ("plan", (), "Make a plan first, without changing anything"),
    ("mode", ("permissions",), "Choose when FloAI asks before it acts"),
    ("model", (), "Choose the model"),
    ("effort", (), "Choose how long it thinks"),
    ("sources", ("add-dir",), "Add or remove folders and files"),
    ("plugins", ("plugin", "skills"), "Install and switch plugins"),
    ("memory", (), "Instructions FloAI always follows"),
    ("rename", (), "Rename this chat"),
    ("copy", (), "Copy the last answer"),
    ("export", (), "Save this chat as a text file"),
    ("status", ("usage", "cost"), "Show the program, login, model and usage"),
    ("settings", ("config",), "Open the settings"),
    ("update", (), "Look for a newer FloAI"),
    ("login", (), "Log in to Claude or Codex"),
    ("help", (), "Show commands and shortcuts"),
)

SHORTCUTS = (
    ("Enter", "Send. While FloAI works, the message waits its turn"),
    ("Shift+Enter", "New line"),
    ("Esc", "Stop the work. Twice: clear the message box"),
    ("Shift+Tab", "Switch between Ask first, Auto-allow and Plan"),
    ("Up / Down", "Your earlier messages"),
    ("/", "Commands"),
    ("@", "Mention a layer or file"),
    ("Alt+K", "Mention the layers selected in the Layers panel"),
    ("Ctrl+V", "Paste a picture or text"),
    ("Ctrl+N", "New chat"),
    ("Ctrl+R", "Previous chats"),
    ("Ctrl+Alt+Up / Down", "Jump to your previous or next message"),
    ("Ctrl+Alt+F", "Move between the map and the message box"),
)


def command_named(text):
    """Returns (command, the rest) if text is a command, otherwise (None, "")."""
    match = re.match(r"/([a-z-]+)(?:\s+(.*))?$", text.strip(), re.S)
    if match:
        for name, others, _ in COMMANDS:
            if match.group(1) == name or match.group(1) in others:
                return name, (match.group(2) or "").strip()
    return None, ""


def mention(name):
    return '@"%s"' % name


class Suggestions(QListWidget):
    """The list above the box while a / command or an @ mention is typed."""

    def __init__(self):
        super().__init__()
        self.setObjectName("suggestions")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.hide()

    def offer(self, rows):
        """rows: (text to show, value)"""
        self.clear()
        for text, value in rows:
            item = QListWidgetItem(text)
            item.setToolTip(text)
            item.setData(Qt.ItemDataRole.UserRole, value)
            self.addItem(item)
        self.setVisible(bool(rows))
        if rows:
            self.setCurrentRow(0)
            self.setFixedHeight(min(len(rows), 7) * self.sizeHintForRow(0) + 4)

    def move(self, step):
        self.setCurrentRow((self.currentRow() + step) % self.count())

    def value(self):
        return self.currentItem().data(Qt.ItemDataRole.UserRole)


class Input(QPlainTextEdit):
    submitted = pyqtSignal()
    command = pyqtSignal(str)        # chosen from the list
    stop_wanted = pyqtSignal()
    shortcut = pyqtSignal(str)       # "mode", "new", "history", "mention", "previous", "next"
    focus_changed = pyqtSignal(bool)
    picture = pyqtSignal(object)     # QImage
    files = pyqtSignal(list)         # dropped or pasted file paths

    def __init__(self, names, skills):
        """names(): what can be mentioned, as (text to show, name)
        skills(): the skills of plugins, as (name, what it is for)"""
        super().__init__()
        named(self, "input")
        self.names = names
        self.skills = skills
        self.suggestions = Suggestions()
        self.suggestions.itemClicked.connect(lambda _: self._accept(run=True))
        self.earlier = []     # messages sent before, oldest first
        self._at = None       # position in earlier while browsing
        self._draft = ""
        self._last_escape = 0
        self.textChanged.connect(self._suggest)
        self.cursorPositionChanged.connect(self._suggest)

    # --- suggestions ---

    def _typed(self):
        cursor = self.textCursor()
        return cursor.block().text()[:cursor.positionInBlock()], cursor

    def _suggest(self):
        rows = []
        before, cursor = self._typed()
        word = re.search(r'(?:^|\s)@"?([^@"]{0,60})$', before)
        if self._at is not None or cursor.hasSelection():
            pass
        elif re.fullmatch(r"/[\w.:-]*", self.toPlainText()) and cursor.atEnd():
            typed = before[1:]
            rows = [("/%s   %s" % (name, about), "/" + name) for name, others, about in COMMANDS
                    if any(n.startswith(typed) for n in (name,) + others)]
            rows += [("/%s   %s" % (name, about), "/" + name) for name, about in self.skills()
                     if typed.casefold() in name.casefold()]
        elif word:
            typed = word.group(1).casefold().split()
            rows = [(text, mention(name)) for text, name in self.names()
                    if all(t in text.casefold() for t in typed)][:60]
        self.suggestions.offer(rows)

    def _accept(self, run):
        value = self.suggestions.value()
        if value.startswith("/"):
            if run and command_named(value)[0]:
                self.clear()
                self.command.emit(value)
            else:
                self.setPlainText(value + " ")
                self.moveCursor(QTextCursor.MoveOperation.End)
            return
        before, cursor = self._typed()
        cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor,
                            len(before) - before.rindex("@"))
        cursor.insertText(value + " ")
        self.setTextCursor(cursor)
        self.suggestions.hide()
        self.setFocus()

    def insert_mentions(self, names):
        if names:
            before, _ = self._typed()
            space = "" if not before or before[-1].isspace() else " "
            self.insertPlainText(space + " ".join(mention(n) for n in names) + " ")
            self.suggestions.hide()
        self.setFocus()

    # --- keys ---

    def _shortcut_of(self, event):
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        ctrl, alt = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier
        key = event.key()
        if key == Qt.Key.Key_Backtab:
            return "mode"
        if mods == alt and key == Qt.Key.Key_K:
            return "mention"
        if mods == ctrl:
            return {Qt.Key.Key_N: "new", Qt.Key.Key_R: "history"}.get(key)
        if mods == ctrl | alt:
            return {Qt.Key.Key_Up: "previous", Qt.Key.Key_Down: "next"}.get(key)
        return None

    def event(self, event):
        # Take these keys before QGIS uses them, for example Ctrl+N for a new project.
        if event.type() == QEvent.Type.ShortcutOverride \
                and (self._shortcut_of(event) or event.key() == Qt.Key.Key_Escape):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        key = event.key()
        shortcut = self._shortcut_of(event)
        enter = key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if shortcut:
            self.shortcut.emit(shortcut)
        elif not self.suggestions.isHidden() and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.suggestions.move(-1 if key == Qt.Key.Key_Up else 1)
        elif not self.suggestions.isHidden() and (key == Qt.Key.Key_Tab or enter and not event.modifiers()):
            self._accept(run=enter)
        elif key == Qt.Key.Key_Escape:
            self._escape()
        elif enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
        elif key == Qt.Key.Key_Tab:
            self.focusNextChild()
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not event.modifiers() and self._browse(key == Qt.Key.Key_Up):
            pass
        else:
            self._at = None if event.text() else self._at
            super().keyPressEvent(event)

    def _escape(self):
        if not self.suggestions.isHidden():
            self.suggestions.hide()
            return
        self.stop_wanted.emit()
        now = time.monotonic()
        if now - self._last_escape < 0.8 and self.toPlainText():
            self.remember(self.toPlainText())  # Up brings it back
            self.clear()
        self._last_escape = now

    def remember(self, text):
        if text.strip() and (not self.earlier or self.earlier[-1] != text):
            self.earlier.append(text)
        self._at = None

    def _browse(self, back):
        """Up on the first line and Down on the last one go through earlier messages."""
        probe = self.textCursor()
        moved = probe.movePosition(QTextCursor.MoveOperation.Up if back else QTextCursor.MoveOperation.Down)
        if moved or not self.earlier or self._at is None and not back:
            return False
        if self._at is None:
            self._draft = self.toPlainText()
            self._at = len(self.earlier)
        at = self._at + (-1 if back else 1)
        if at < 0:
            return True
        self._at = at
        self.setPlainText(self.earlier[at] if at < len(self.earlier) else self._draft)
        self.moveCursor(QTextCursor.MoveOperation.End)
        if at >= len(self.earlier):
            self._at = None
        return True

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.focus_changed.emit(False)

    # --- pasting and dropping ---

    def canInsertFromMimeData(self, data):
        return data.hasImage() or data.hasUrls() or QgsMimeDataUtils.isUriList(data) \
            or super().canInsertFromMimeData(data)

    def insertFromMimeData(self, data):
        if QgsMimeDataUtils.isUriList(data):  # from the Layers or Browser panel
            self.insert_mentions([uri.name for uri in QgsMimeDataUtils.decodeUriList(data) if uri.name])
            return
        paths = [os.path.normpath(url.toLocalFile()) for url in data.urls() if url.isLocalFile()]
        if paths:
            self.files.emit(paths)
        elif data.hasImage() and not data.hasText():  # copied table cells have both: take the text
            image = data.imageData()
            if isinstance(image, QImage) and not image.isNull():
                self.picture.emit(image)
        else:
            super().insertFromMimeData(data)
