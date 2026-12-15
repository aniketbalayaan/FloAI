"""Builds floai.zip, the file that QGIS installs. Raises the version if this one is already on GitHub."""
import io
import pathlib
import re
import subprocess
import zipfile

here = pathlib.Path(__file__).parent
metadata = here / "floai" / "metadata.txt"


def files():
    return {p.relative_to(here).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
            for p in sorted((here / "floai").rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def version_of(content):
    return re.search(r"^version=([\d.]+)$", content["floai/metadata.txt"].decode("utf-8"), re.M).group(1)


def published():
    """The files of the ZIP that was last pushed; empty if there is none."""
    git = subprocess.run(["git", "show", "origin/main:floai.zip"], cwd=here, capture_output=True)
    if git.returncode:
        return {}
    with zipfile.ZipFile(io.BytesIO(git.stdout)) as z:
        return {name: z.read(name).replace(b"\r\n", b"\n") for name in z.namelist()}


old, new = published(), files()
if old and old != new and version_of(old) == version_of(new):
    version = version_of(new)
    first, last = version.rsplit(".", 1)
    raised = "%s.%d" % (first, int(last) + 1)
    text = metadata.read_text(encoding="utf-8")
    text = text.replace("version=%s\n" % version, "version=%s\n" % raised, 1)
    text = text.replace("changelog=", "changelog=%s Improvements and fixes\n  " % raised, 1)
    metadata.write_text(text, encoding="utf-8", newline="\n")
    print("Version raised from %s to %s" % (version, raised))
    new = files()

if old != new or not (here / "floai.zip").exists():
    with zipfile.ZipFile(here / "floai.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in new.items():
            z.writestr(name, data)
print("floai.zip holds FloAI %s, %d files" % (version_of(new), len(new)))
