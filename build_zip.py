"""Builds floai.zip, the file that QGIS installs."""
import pathlib
import zipfile

here = pathlib.Path(__file__).parent
with zipfile.ZipFile(here / "floai.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for path in sorted((here / "floai").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            z.write(path, path.relative_to(here).as_posix())
    print("\n".join(z.namelist()))
