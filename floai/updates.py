"""Looks for a newer FloAI on GitHub and installs it when the person agrees."""

import configparser
import hashlib
import json
import os
import re
import tempfile
import zipfile

from qgis.core import QgsNetworkAccessManager
from qgis.PyQt.QtCore import QObject, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest

LATEST = "https://api.github.com/repos/aniketbalayaan/FloAI/releases/latest"
DOWNLOADS = "https://github.com/aniketbalayaan/FloAI/releases/download/"


def _version_in(text):
    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read_string(text)
    return metadata["general"]["version"]


def current_version():
    with open(os.path.join(os.path.dirname(__file__), "metadata.txt"), encoding="utf-8") as f:
        return _version_in(f.read())


def _numbers(version):
    return [int(n) for n in version.split(".")]


def check_zip(data, digest, version):
    """Raises ValueError unless data is exactly the published ZIP of this version."""
    if digest != "sha256:" + hashlib.sha256(data).hexdigest():
        raise ValueError("the download is damaged or incomplete")
    path = os.path.join(tempfile.mkdtemp(prefix="floai_update_"), "floai.zip")
    with open(path, "wb") as f:
        f.write(data)
    with zipfile.ZipFile(path) as z:
        if not all(name.startswith("floai/") and ".." not in name for name in z.namelist()) \
                or _version_in(z.read("floai/metadata.txt").decode("utf-8")) != version:
            raise ValueError("the file is not FloAI %s" % version)
    return path


def install(path):
    """Replaces the running plugin, the same way as Install from ZIP."""
    import pyplugin_installer

    pyplugin_installer.instance().installFromZipFile(path)


class Updater(QObject):
    found = pyqtSignal(str, str)  # version, what is new
    nothing_new = pyqtSignal()
    problem = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.version = current_version()
        self.release = None  # (version, address, digest) of the newer one
        self.reply = None

    def _get(self, address, done):
        if self.reply is not None:
            return
        request = QNetworkRequest(QUrl(address))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        reply = self.reply = QgsNetworkAccessManager.instance().get(request)
        reply.finished.connect(lambda: self._answered(reply, done))

    def _answered(self, reply, done):
        if reply is not self.reply:
            return
        self.reply = None
        reply.deleteLater()
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self.problem.emit("GitHub could not be reached: %s" % reply.errorString())
            return
        try:
            done(bytes(reply.readAll()))
        except (ValueError, KeyError, TypeError, StopIteration, OSError, zipfile.BadZipFile) as e:
            self.problem.emit("The update could not be used: %s" % (e or "unexpected answer"))

    def check(self):
        self._get(LATEST, self._checked)

    def _checked(self, data):
        info = json.loads(data)
        version = info["tag_name"].lstrip("v")
        if not re.fullmatch(r"\d+(\.\d+)*", version):
            raise ValueError("unknown version")
        if _numbers(version) <= _numbers(self.version):
            self.nothing_new.emit()
            return
        asset = next(a for a in info["assets"] if a["name"] == "floai.zip")
        if not asset["browser_download_url"].startswith(DOWNLOADS):
            raise ValueError("unknown address")
        self.release = version, asset["browser_download_url"], asset["digest"]
        self.found.emit(version, (info.get("body") or "").split("\n")[0].strip()[:300])

    def update(self):
        """Downloads the newer version, checks it and installs it."""
        self._get(self.release[1], self._downloaded)

    def _downloaded(self, data):
        path = check_zip(data, self.release[2], self.release[0])
        # After this event: installing removes the panel that this belongs to.
        QTimer.singleShot(0, lambda: install(path))

    def stop(self):
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()
