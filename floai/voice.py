"""Voice: speaking to FloAI and hearing its answers, with what Windows provides.

Speaking uses Windows voice typing (the same as pressing Win+H), which types
into the message box. Answers are read by the voices installed in Windows.
"""

import ctypes
import os
import re
import sys

from qgis.PyQt.QtCore import QObject, QProcess, pyqtSignal

AVAILABLE = sys.platform == "win32"
# The full path, because QGIS starts with a shortened PATH.
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32", "WindowsPowerShell", "v1.0", "powershell.exe")

# Lists the voices, or reads the text from standard input. Voices for newer
# Windows languages are only in the second category (OneCore).
SCRIPT = r"""
param()
$ErrorActionPreference = 'Stop'
$tokens = @()
foreach ($place in 'Speech', 'Speech_OneCore') {
  try {
    $category = New-Object -ComObject SAPI.SpObjectTokenCategory
    $category.SetId("HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\$place\Voices", $false)
    foreach ($t in $category.EnumerateTokens()) { $tokens += $t }
  } catch {}
}
if ($env:FLOAI_VOICE_LIST) {
  [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
  foreach ($t in $tokens) { [Console]::WriteLine($t.Id + '|' + $t.GetDescription()) }
  exit 0
}
$reader = New-Object System.IO.StreamReader([Console]::OpenStandardInput(), [System.Text.Encoding]::UTF8)
$text = $reader.ReadToEnd()
$voice = New-Object -ComObject SAPI.SpVoice
$chosen = $null
foreach ($language in $env:FLOAI_VOICE_LANGUAGES.Split(';')) {
  $fits = @($tokens | Where-Object { $_.GetAttribute('Language').Split(';') -contains $language })
  $wanted = @($fits | Where-Object { $_.Id -eq $env:FLOAI_VOICE_ID })
  if ($wanted) { $chosen = $wanted[0]; break }
  if ($fits -and -not $chosen) { $chosen = $fits[0] }
}
if (-not $chosen) { exit 3 }
$voice.Voice = $chosen
$voice.Rate = [int]$env:FLOAI_VOICE_RATE
if ($env:FLOAI_VOICE_FILE) {
  $file = New-Object -ComObject SAPI.SpFileStream
  $file.Open($env:FLOAI_VOICE_FILE, 3)
  $voice.AudioOutputStream = $file
}
[void]$voice.Speak($text, 16)   # 16: plain text, never read as speech markup
if ($file) { $file.Close() }
"""
HINDI = "439"
ENGLISH = "4009;809;409;c09;1009"  # India first, then UK, US, Australia, Canada


def start_dictation():
    """Opens Windows voice typing for the field that has the focus."""
    user32 = ctypes.windll.user32
    win, h, key_up = 0x5B, 0x48, 2
    user32.keybd_event(win, 0, 0, 0)
    user32.keybd_event(h, 0, 0, 0)
    user32.keybd_event(h, 0, key_up, 0)
    user32.keybd_event(win, 0, key_up, 0)


def speakable(markdown):
    """The text of an answer as one would say it."""
    text = re.sub(r"```.*?(```|\Z)", " The code is in the chat. ", markdown, flags=re.S)
    lines, in_table = [], False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("|"):
            if not in_table:
                lines.append("The table is in the chat.")
            in_table = True
            continue
        in_table = False
        line = re.sub(r"^(#+|[-*+]|>)\s+", "", line)
        if line and line[-1] not in ".!?:;,।":
            line += "."
        if line:
            lines.append(line)
    text = " ".join(lines)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", "the link in the chat", text)
    text = re.sub(r"[*`]+", "", text).replace("_", " ")
    for pattern, words in ((r"(?<=\d) ?ha\b", " hectares"), (r"(?<=\d) ?km²", " square kilometres"),
                           (r"(?<=\d) ?m²", " square metres"), (r"(?<=\d) ?km\b", " kilometres"),
                           (r"(?<=\d) ?m\b", " metres")):
        text = re.sub(pattern, words, text)
    return text.strip()


class Reader(QObject):
    """Reads text aloud. A new text replaces the one being read."""

    changed = pyqtSignal(bool)       # whether it is reading now
    problem = pyqtSignal(str)
    voices = pyqtSignal(list)        # [(id, name)]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = None
        self.lister = None

    def _process(self, **variables):
        from .engines import CLAUDE, environment

        env = environment(CLAUDE)
        for name, value in variables.items():
            env.insert("FLOAI_VOICE_" + name, value)
        proc = QProcess(self)
        proc.setProcessEnvironment(env)
        return proc

    def _start(self, proc):
        proc.start(POWERSHELL, ["-NoProfile", "-NonInteractive", "-Command", SCRIPT])

    def read(self, markdown, voice_id="", rate=0, file=""):
        self.stop()
        text = speakable(markdown)
        if not text or not AVAILABLE:
            return
        hindi = re.search("[ऀ-ॿ]", text) is not None
        proc = self.proc = self._process(
            LANGUAGES=HINDI if hindi else ENGLISH, ID=voice_id, RATE=str(rate), FILE=file)
        proc.finished.connect(lambda code, _: self._finished(proc, code, hindi))
        proc.errorOccurred.connect(lambda error: self._failed(proc, error))
        self._start(proc)
        proc.write(text.encode("utf-8"))
        proc.closeWriteChannel()
        self.changed.emit(True)

    def stop(self):
        proc, self.proc = self.proc, None
        if proc is not None:
            self._end(proc)
            self.changed.emit(False)

    def _end(self, proc):
        proc.blockSignals(True)
        proc.kill()
        proc.waitForFinished(1000)
        proc.deleteLater()

    def _failed(self, proc, error):
        if proc is self.proc and error == QProcess.ProcessError.FailedToStart:
            self.proc = None
            self.changed.emit(False)
            self.problem.emit("Windows PowerShell, which reads the answers aloud, could not be started.")

    def _finished(self, proc, code, hindi):
        if proc is not self.proc:
            return
        self.proc = None
        proc.deleteLater()
        self.changed.emit(False)
        if code == 3:
            self.problem.emit(
                "This answer cannot be read aloud: Windows has no %s voice installed. Add one under Windows "
                "Settings > Time & language > Speech > Manage voices." % ("Hindi" if hindi else "English"))
        elif code != 0:
            self.problem.emit("The answer could not be read aloud.")

    def list_voices(self):
        if not AVAILABLE or self.lister is not None:
            return
        proc = self.lister = self._process(LIST="1")

        def done(*_):
            self.lister = None
            lines = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace").splitlines()
            proc.deleteLater()
            self.voices.emit([tuple(line.split("|", 1)) for line in lines if "|" in line])
        proc.finished.connect(done)
        proc.errorOccurred.connect(lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        self._start(proc)
        proc.closeWriteChannel()

    def shutdown(self):
        self.stop()
        if self.lister is not None:
            proc, self.lister = self.lister, None
            self._end(proc)
