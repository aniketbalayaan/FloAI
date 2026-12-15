"""Keeps the chats on this computer, and shows the list of earlier ones."""

import glob
import json
import os
import re
import time
import uuid

from qgis.PyQt.QtCore import QDateTime, QProcess, QSize, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from .engines import CLAUDE
from .widgets import icon, named


class Chat:
    """One conversation. items are what the panel shows, as plain data: user has
    "text" and "images" (file names); reply and note have "text"; steps has
    "steps": [[text, worked, details]]."""

    def __init__(self):
        self.id = uuid.uuid4().hex
        self.title = ""
        self.updated = time.time()
        self.sessions = []  # [engine, login folder, its own id]; the last one continues the chat
        self.items = []

    def add(self, kind, **values):
        item = dict(values, type=kind)
        self.items.append(item)
        if kind == "user" and not self.title:
            self.title = " ".join(values["text"].split())[:80] or "Picture"
        return item

    def as_text(self, count=None):
        """The conversation as Markdown; count: only the first so many items."""
        names = {"user": "You", "reply": "FloAI"}
        return "\n\n".join("**%s:** %s" % (names[i["type"]], i["text"])
                           for i in self.items[:count] if i["type"] in names)

    def recap(self, count, most=24000):
        """The first count items as text, for a program that does not have them."""
        text = self.as_text(count)
        return text if len(text) <= most else "[Earlier part left out]\n" + text[-most:]


class ChatStore:
    def __init__(self, folder):
        self.folder = folder
        self.images = os.path.join(folder, "images")
        os.makedirs(self.images, exist_ok=True)

    def _path(self, chat_id):
        if not re.fullmatch("[0-9a-f]{32}", chat_id):
            raise ValueError("not a chat id")
        return os.path.join(self.folder, chat_id + ".json")

    def save_image(self, image):
        """Keeps a QImage for a message; returns its file name."""
        if max(image.width(), image.height()) > 1500:
            image = image.scaled(1500, 1500, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        name = uuid.uuid4().hex + ".png"
        if not image.save(self.image_path(name), "PNG"):
            raise OSError("The picture could not be saved.")
        return name

    def image_path(self, name):
        return os.path.join(self.images, os.path.basename(name))

    def save(self, chat):
        chat.updated = time.time()
        path = self._path(chat.id)
        with open(path + ".new", "w", encoding="utf-8") as f:
            json.dump(vars(chat), f, ensure_ascii=False)
        os.replace(path + ".new", path)  # never leaves a half-written chat

    def load(self, chat_id):
        with open(self._path(chat_id), encoding="utf-8") as f:
            data = json.load(f)
        chat = Chat()
        for name in vars(chat):
            setattr(chat, name, data[name])
        return chat

    def all(self):
        """All readable chats, newest first."""
        chats = []
        for path in glob.glob(os.path.join(glob.escape(self.folder), "*.json")):
            try:
                chats.append(self.load(os.path.splitext(os.path.basename(path))[0]))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(chats, key=lambda c: c.updated, reverse=True)

    def delete(self, chat, codex_program):
        """Deletes the chat here, and Claude Code's or Codex's own record of it."""
        os.remove(self._path(chat.id))
        for item in chat.items:
            for name in item.get("images", ()):
                if os.path.isfile(self.image_path(name)):
                    os.remove(self.image_path(name))
        for engine, login_folder, session in chat.sessions:
            if not re.fullmatch("[0-9a-fA-F-]{36}", session):
                continue
            if engine == CLAUDE:
                home = login_folder or os.path.expanduser(os.path.join("~", ".claude"))
                for path in glob.glob(os.path.join(glob.escape(home), "projects", "*", session + ".jsonl")):
                    os.remove(path)
            elif codex_program:
                QProcess.startDetached(codex_program, ["delete", "--force", session])


def when(seconds):
    moment = QDateTime.fromSecsSinceEpoch(int(seconds))
    days = moment.date().daysTo(QDateTime.currentDateTime().date())
    if days == 0:
        return "Today " + moment.toString("HH:mm")
    if days == 1:
        return "Yesterday " + moment.toString("HH:mm")
    return moment.toString("d MMM yyyy")


class HistoryPage(QWidget):
    opened = pyqtSignal(str)   # chat id
    deleted = pyqtSignal(str)
    closed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 4)
        top = QHBoxLayout()
        title = named(QLabel("Previous chats"), "hero")
        back = named(QPushButton("Back"), "plain")
        back.clicked.connect(lambda: self.closed.emit())
        top.addWidget(title, 1)
        top.addWidget(back)
        box.addLayout(top)
        self.search = named(QLineEdit(), "search")
        self.search.setPlaceholderText("Search in your chats")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        box.addWidget(self.search)
        self.scroll = named(QScrollArea(), "scroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.scroll, 1)
        self.rows = []  # (searchable text, row widget)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.closed.emit()
        else:
            super().keyPressEvent(event)

    def show_chats(self, chats, current_id):
        page = named(QWidget(), "page")
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 4, 4, 4)
        column.setSpacing(6)
        self.rows = []
        for chat in chats:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(4)
            note = when(chat.updated) + (" – open now" if chat.id == current_id else "")
            button = named(QPushButton("%s\n%s" % (chat.title.replace("&", "&&"), note)), "chip")
            button.setToolTip(chat.title)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _=False, i=chat.id: self.opened.emit(i))
            remove = named(QToolButton(), "voice")
            remove.setIcon(icon("delete"))
            remove.setIconSize(QSize(18, 18))
            remove.setToolTip("Delete this chat")
            remove.setAccessibleName("Delete chat: " + chat.title)
            remove.clicked.connect(lambda _=False, c=chat: self._delete(c))
            line.addWidget(button, 1)
            line.addWidget(remove)
            column.addWidget(row)
            text = " ".join(i.get("text", "") for i in chat.items)
            self.rows.append(((chat.title + " " + text).casefold(), row))
        self.empty = named(QLabel(), "muted")
        self.empty.setWordWrap(True)
        column.addWidget(self.empty)
        column.addStretch()
        self.scroll.setWidget(page)
        self._filter()

    def _filter(self):
        words = self.search.text().casefold().split()
        shown = 0
        for text, row in self.rows:
            fits = all(w in text for w in words)
            row.setVisible(fits)
            shown += fits
        self.empty.setText("No chat contains these words." if self.rows else "There are no earlier chats yet.")
        self.empty.setVisible(shown == 0)

    def _delete(self, chat):
        answer = QMessageBox.question(
            self, "Delete chat?", "Delete “%s”? This cannot be undone." % chat.title,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Yes:
            self.deleted.emit(chat.id)
