"""Runs the assistant's tool calls on the main thread and decides when to ask first."""

import os

from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal

from . import tools
from .mcp_server import PENDING, ToolError
from .settings import save_setting, setting

# Approval modes
ASK = "ask"    # ask before every change
AUTO = "auto"  # ask only for risky actions (see tools.APPROVALS)
ALL = "all"    # never ask; lasts until QGIS closes
PLAN = "plan"  # only look, then propose what to do

# What plan mode allows
LOOKING = {"get_project_overview", "get_layer_details", "query_features", "summarize_layer", "capture_map",
           "find_data_files", "search_processing_tools", "get_processing_tool_help"}

ACTIVITY = {
    "get_project_overview": "Looking at the project", "get_layer_details": "Reading layer {layer}",
    "query_features": "Querying {layer}", "summarize_layer": "Summarising {layer}",
    "capture_map": "Looking at the map", "find_data_files": "Searching for data files",
    "add_layer": "Adding {path}", "add_basemap": "Adding OpenStreetMap", "set_layer": "Updating {layer}",
    "select_features": "Selecting in {layer}", "zoom_to": "Zooming to {layer}", "style_layer": "Styling {layer}",
    "remove_layer": "Removing {layer}", "search_processing_tools": "Finding a tool for: {search}",
    "get_processing_tool_help": "Reading about {id}", "run_processing": "Running {id}",
    "calculate_field": "Calculating {field} in {layer}", "save_layer": "Saving {layer}",
    "run_python": "Running Python code",
}


def kind_of(call):
    """What "Allow in this chat" covers."""
    return call.name, call.args.get("id") if call.name == "run_processing" else None


class ToolHost(QObject):
    progress = pyqtSignal(str)
    started = pyqtSignal(object, str, str)  # call, what it does, details if it was allowed without asking
    approval_needed = pyqtSignal(object, str, str, bool)  # call, title, details, risky

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.tool_definitions = tools.DEFINITIONS
        self.current_call = None
        self.mode = AUTO if setting("approval_mode") == AUTO else ASK
        self.allowed_in_chat = set()
        self._kept = {}

    def set_mode(self, mode):
        self.mode = mode
        # "Allow everything" is not remembered, so that it is always a fresh choice.
        if mode != PLAN:
            save_setting("approval_mode", AUTO if mode == AUTO else ASK)

    def keep(self, task, things):
        """Keep a task and what it uses alive until release()."""
        self._kept[id(task)] = (task, things)

    def release(self, task):
        # Later, because this is called from the task's own signal.
        QTimer.singleShot(0, lambda: self._kept.pop(id(task), None))

    def start(self, call):
        tools.check_arguments(call.name, call.args)
        if self.mode == PLAN and call.name not in LOOKING:
            raise ToolError("Plan mode is on, so nothing may be changed. Put this step in your plan instead.")
        ask = tools.APPROVALS.get(call.name)
        question = ask(call.args) if ask else None
        if question is None:
            return self.execute(call)
        title, details, risky = question
        if self.mode == ALL or not risky and (self.mode == AUTO or kind_of(call) in self.allowed_in_chat):
            return self.execute(call, details)
        self.approval_needed.emit(call, title, details, risky)
        return PENDING

    def execute(self, call, allowed_details=""):
        values = {k: os.path.basename(v) if k == "path" else v for k, v in call.args.items()}
        label = ACTIVITY[call.name].format_map(values)
        if allowed_details:
            label += " (allowed automatically)"
        self.started.emit(call, label, allowed_details)
        self.current_call = call
        try:
            return tools.FUNCTIONS[call.name](self, call.args)
        finally:
            self.current_call = None

    def answer(self, call, allowed, repeat=False):
        if call.cancelled:
            return
        if not allowed:
            call.complete(ToolError("The person did not allow this. Nothing was done."))
            return
        if repeat:
            self.allowed_in_chat.add(kind_of(call))
        try:
            value = self.execute(call)
        except Exception as e:
            value = e
        if value is not PENDING:
            call.complete(value)
