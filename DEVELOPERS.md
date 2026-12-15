# For developers

- `floai/` is the plugin. `python build_zip.py` rebuilds `floai.zip` after a change.
- `tests/test_plugin.py` checks the tools, approvals and connection without using Claude.
- `tests/test_chat.py` checks sources, attached layers, previous chats, commands, shortcuts, plan mode and pictures. A
  small script stands in for Claude Code and Codex. Add a folder name to save pictures of the panel.
- `tests/test_codex.py` runs the real Codex program against a stand-in for its model, so it needs no login.
- `tests/test_ui.py` checks the layout. Add a folder name to save pictures of the panel.
- `tests/test_voice.py` checks voice without sound: it writes speech to files and never opens the microphone.
- `tests/test_live.py` holds one real conversation and uses a little of the Claude plan.
- Run them in Git Bash from `tests/`: `bash run.sh test_plugin.py`. Set `QGIS_BAT` for another QGIS version.
- Tested with QGIS 3.40.15 (Qt 5) and 4.0.3 (Qt 6).

## Releasing

1. Raise `version` in `floai/metadata.txt` and add a line for it at the top of `changelog`.
2. Run `python build_zip.py`, then commit and push to `main`.

GitHub then publishes `floai.zip` as a release by itself (`.github/workflows/release.yml`). If the version was not
raised, the ZIP of that version's release is replaced. If the ZIP does not match the code, nothing is published.
