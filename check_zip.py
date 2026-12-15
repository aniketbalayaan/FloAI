"""Checks that floai.zip matches the code, prints VERSION=... and writes the release notes to the given file."""
import configparser
import pathlib
import sys
import zipfile

here = pathlib.Path(__file__).parent


def lines(data):
    return data.replace(b"\r\n", b"\n")


with zipfile.ZipFile(here / "floai.zip") as z:
    packed = {name: lines(z.read(name)) for name in z.namelist()}
source = {p.relative_to(here).as_posix(): lines(p.read_bytes()) for p in (here / "floai").rglob("*")
          if p.is_file() and "__pycache__" not in p.parts}
different = sorted(n for n in packed.keys() | source.keys() if packed.get(n) != source.get(n))
if different:
    sys.exit("floai.zip is out of date. Run build_zip.py again. Different: " + ", ".join(different))

metadata = configparser.ConfigParser(interpolation=None)
metadata.read_string(packed["floai/metadata.txt"].decode("utf-8"))
version = metadata["general"]["version"]
news = next((line.strip()[len(version):].strip() for line in metadata["general"]["changelog"].splitlines()
             if line.strip().startswith(version + " ")), "")
pathlib.Path(sys.argv[1]).write_text(
    "%s\n\n**Install:** download `floai.zip` below. In QGIS (3.40 or newer, including QGIS 4) choose "
    "Plugins > Manage and Install Plugins > Install from ZIP.\n" % news, encoding="utf-8")
print("VERSION=" + version)
