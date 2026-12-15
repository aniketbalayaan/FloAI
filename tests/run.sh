# Runs a test script in a QGIS without opening a window, e.g.  bash run.sh test_plugin.py
# Set QGIS_BAT to the python-qgis*.bat of another QGIS version to test with that one.
BAT=${QGIS_BAT:-/c/Program Files/QGIS 4.0.3/bin/python-qgis.bat}
QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=${P:-offscreen} "$BAT" -u -X faulthandler -W ignore "$@" 2>&1 | tail -60; echo "exit ${PIPESTATUS[0]}"
