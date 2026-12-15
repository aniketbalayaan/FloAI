"""Checks voice without using the loudspeaker or the microphone."""
from common import *
import array, wave
QgsSettings().remove("floai")
QgsSettings().setValue("pushkar_ai/data_folder", "D:/old_name")
iface, plugin = start_plugin(); d = plugin.dock
from floai import voice
from floai.dock import SettingsDialog
assert QgsSettings().value("floai/data_folder") == "D:/old_name"   # settings of the old name are kept
QgsSettings().remove("pushkar_ai")

said = voice.speakable("**Total:** 53.05 ha in `scheme_id`\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- IND: 18 ha\n- see [docs](https://x.y)\n```py\ncode\n```")
print(said)
assert said == "Total: 53.05 hectares in scheme id. The table is in the chat. IND: 18 hectares. see docs. The code is in the chat."

r = voice.Reader(); seen = []; problems = []
r.voices.connect(seen.append); r.problem.connect(problems.append)
r.list_voices(); spin(lambda: seen, 30); print([v[1] for v in seen[0]]); assert seen[0]

def to_file(text, name, **kw):
    path = os.path.join(TEMP, name); r.read(text, file=path, **kw); assert r.proc
    spin(lambda: r.proc is None, 60)
    if not os.path.exists(path): return 0
    with wave.open(path) as w:
        data = array.array("h", w.readframes(w.getnframes())); seconds = w.getnframes() / w.getframerate()
    print(name, "%.1f s, loudest %d" % (seconds, max(map(abs, data)))); assert max(map(abs, data)) > 2000
    return seconds
text = "The total area is 53.05 ha. <speak> & \"quotes\" 'single' $env:PATH $(1+1) are read as plain text."
normal = to_file(text, "normal.wav"); assert normal > 4 and not problems, problems
assert to_file(text, "fast.wav", rate=3) < normal * 0.9
assert to_file(text, "chosen.wav", voice_id=seen[0][-1][0]) > 3
if not any("Hindi" in v[1] for v in seen[0]):
    assert to_file("\u0915\u0941\u0932 \u0915\u094d\u0937\u0947\u0924\u094d\u0930\u092b\u0932", "hindi.wav") == 0 and "Hindi" in problems[0]; print("no Hindi voice:", problems[0])
r.read(text * 20, file=os.path.join(TEMP, "long.wav")); t = time.time(); r.stop(); assert r.proc is None and time.time() - t < 1.5

# the panel: what it reads, and when
reads = []; d.reader.read = lambda text, *a: reads.append(text)
d._reply_piece("First part."); d._reply_break(); d._reply_piece("Final **answer**."); d._finished(""); assert reads == []   # off by default
d.aloud_button.click(); d._reply_piece("Final **answer**."); d._finished(""); assert reads == ["Final **answer**."], reads
d._finished("Stopped."); assert len(reads) == 1
assert QgsSettings().value("floai/read_aloud") == "yes"
pressed = []
voice.ctypes = SimpleNamespace(windll=SimpleNamespace(user32=SimpleNamespace(keybd_event=lambda *a: pressed.append((a[0], a[2])))))
d.mic_button.click(); spin(lambda: len(pressed) == 4, 5)
assert pressed == [(0x5B, 0), (0x48, 0), (0x48, 2), (0x5B, 2)]   # Win+H, all released

s = SettingsDialog(d); spin(lambda: s.voices_loaded, 30); assert s.voice.count() == len(seen[0]) + 1
s.voice.setCurrentIndex(1); s.speed.setCurrentIndex(2); s.resize(560, s.sizeHint().height()); s.show()
end = time.time() + 3; spin(lambda: time.time() > end)
if len(sys.argv) > 1: s.grab().save(os.path.join(sys.argv[1], "settings.png"))
s.accept(); assert QgsSettings().value("floai/voice_id") == seen[0][0][0] and QgsSettings().value("floai/voice_rate") == "3"
print("VOICE PASSED", Qgis.QGIS_VERSION); plugin.unload(); end = time.time() + 1; spin(lambda: time.time() > end); print("unloaded cleanly"); sys.stdout.flush(); os._exit(0)
