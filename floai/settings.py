"""What is remembered between sessions."""

from qgis.core import QgsSettings

SETTINGS = "floai/"


def setting(name, default=""):
    return QgsSettings().value(SETTINGS + name, default, type=str)


def save_setting(name, value):
    QgsSettings().setValue(SETTINGS + name, value)


def adopt_old_settings():
    """Take over the settings of this plugin's earlier name, once."""
    settings = QgsSettings()
    for name in ("data_folder", "claude_path", "login_folder", "model", "approval_mode"):
        if settings.contains("pushkar_ai/" + name) and not settings.contains(SETTINGS + name):
            settings.setValue(SETTINGS + name, settings.value("pushkar_ai/" + name))
