# For developers

- `floai/` is the plugin. `python build_zip.py` rebuilds `floai.zip` after a change.
- `tests/test_plugin.py` checks the tools, approvals and connection without using Claude.
- `tests/test_chat.py` checks sources, attached layers, previous chats, commands, shortcuts, plan mode and pictures. A
  small script stands in for Claude Code and Codex. Add a folder name to save pictures of the panel.
- `tests/test_codex.py` runs the real Codex program against a stand-in for its model, so it needs no login.
- `tests/test_update.py` checks updating with a local stand-in for GitHub.
- `tests/test_plugins.py` installs a made-up plugin with the real Claude Code into an empty login folder. Add `live`
  to also let Claude use it, which takes a little of the plan.
- `tests/test_ui.py` checks the layout. Add a folder name to save pictures of the panel.
- `tests/test_voice.py` checks voice without sound: it writes speech to files and never opens the microphone.
- `tests/test_live.py` holds one real conversation and uses a little of the Claude plan.
- Run them in Git Bash from `tests/`: `bash run.sh test_plugin.py`. Set `QGIS_BAT` for another QGIS version.
- Tested with QGIS 3.40.15 (Qt 5) and 4.0.3 (Qt 6).

## Releasing

1. For a larger change, raise `version` in `floai/metadata.txt` and add a line for it at the top of `changelog`.
2. Run `python build_zip.py`. If the code changed but the version is still the published one, it raises the last
   number by itself, because people are only offered an update with a higher version.
3. Commit and push to `main`.

GitHub then publishes `floai.zip` as a release by itself (`.github/workflows/release.yml`), and every installed FloAI
offers it. If the ZIP does not match the code, or its version was published before, the run fails and nothing is
published.
