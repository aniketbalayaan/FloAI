# FloAI for QGIS

An AI assistant in a panel inside QGIS. Ask in plain language and it works on your open project.
It runs through the Claude Code or Codex program on your computer, with your own Claude or ChatGPT login.

Works with QGIS 3.40 and newer, including QGIS 4.

## Install

1. In QGIS: **Plugins > Manage and Install Plugins > Install from ZIP**.
2. Choose `floai.zip` and press **Install Plugin**. An older FloAI is replaced.
   If you have its earlier version, **Pushkar AI**, uninstall that one in the *Installed* tab. Your settings are kept.
3. If the panel does not appear, use **Plugins > FloAI**.
4. Claude Code and Codex are found automatically; you need only one of them. If it is missing or not logged in,
   the panel shows what to do.

## Updates

When there is a newer version, a bar at the top of the panel offers it. Press **Update now**; QGIS does not need to be
restarted, and your chats and settings are kept. **Later** hides it until QGIS starts again. Type `/update` to look
yourself, or switch the check off in the settings. (Versions before 0.5 need one last install by hand.)

## The panel

- At the top: **+** starts a new chat, the clock opens your **previous chats**, the last button opens the settings.
- Type in the box and press Enter. The round button sends, or stops the work.
- Below the box, choose the **model** (Claude or Codex), how long it thinks (**Effort**) and **when FloAI asks first**.
- Click a line such as *3 steps done* to see what was done. **Copy** is under each answer.
- You can keep typing while FloAI works. Such messages wait and are sent one after the other.

## What it works with

**Open layers are attached by themselves**, whichever folder they come from, also those in groups and hidden ones.
FloAI sees which layers are selected in the Layers panel, so "this layer" works.

**More sources.** Click *open layers* above the message box to add any number of folders and files, to attach a
picture, or to switch the automatic attaching off. You can also drop files, pictures or layers on the message box.
A picture can be pasted with Ctrl+V, for example a screenshot of a map or legend.

## Previous chats

Every chat is kept on this computer until you delete it. Open the clock button, search if needed, and click a chat
to read it and continue. Map changes are not undone or repeated when you open a chat.
If Claude or Codex no longer has the conversation, or you change between them, FloAI tells it the chat so far.
Chats made before version 0.4 are not in the list.

## Commands

Type `/` to see them: `/new`, `/resume`, `/plan`, `/mode`, `/model`, `/effort`, `/sources`, `/plugins`, `/memory`, `/rename`,
`/copy`, `/export`, `/status`, `/settings`, `/update`, `/login`, `/help`.

- `/plan Make a land-use map of sector 18` only looks at the data and proposes the steps. You then choose whether to
  carry them out.
- `/memory` holds instructions for every chat, such as "give areas in hectares and acres".

## Plugins

Type `/plugins`, or choose **Plugins** in the menu above the message box. Search the Claude Code catalogue and press
**Install**, or use **Add marketplace** for a list of plugins from somewhere else. Plugins about maps come first.

- Claude uses an installed skill by itself when it fits. To choose one, type `/` and pick it from the list.
- The tick before a plugin switches it on or off. Plugins of your own Claude Code are listed too, switched off.
- Plugins installed here are for FloAI only; Claude Code elsewhere does not get them.
- FloAI uses the skills and commands of a plugin. Its hooks, programs, agents and connectors (MCP servers) are not
  run, because they would act without asking you. A plugin with only those does nothing in FloAI.
- Plugins work with the Claude models, not with Codex. Most need Git on the computer to be installed.

## Shortcuts

| Keys | What they do |
|---|---|
| Enter / Shift+Enter | Send / new line |
| Esc | Stop the work. Twice: clear the box |
| Shift+Tab | Switch between Ask first, Auto-allow and Plan |
| Up / Down | Your earlier messages |
| @ | Mention a layer or file |
| Alt+K | Mention the layers selected in the Layers panel |
| Ctrl+N / Ctrl+R | New chat / previous chats |
| Ctrl+Alt+Up / Down | Your previous or next message in the chat |
| Ctrl+Alt+F | Move between the map and the message box |

All but Alt+K and Ctrl+Alt+F work only while the message box has the cursor, so they do not disturb QGIS.

## Voice (Windows)

**Speaking.** Press the microphone in the message box. The Windows voice bar opens; speak, check the text, and
press Enter. It is the same as Win+H, and needs an internet connection and a microphone. It listens in the
language of your Windows keyboard: switch with Win+Space, for example to English (India) or Hindi.
The speech is turned into text by Microsoft's online service, under your Windows privacy settings.

**Listening.** Press the loudspeaker to have answers read aloud, and again to stop. Choose the voice and speed in
the settings. This works without internet. For Hindi or Indian English, add the voice under
Windows Settings > Time & language > Speech > Manage voices.

## When it asks first

Reading, adding, styling, filtering, selecting, zooming and making temporary analysis layers never need approval.

| Action | Ask first | Auto-allow | Allow everything |
|---|---|---|---|
| Save a new file | asks | runs | runs |
| Change attribute values (left unsaved, so you can undo) | asks | runs | runs |
| Remove a layer that is stored in a file | asks | runs | runs |
| GDAL, GRASS and similar tools | asks | runs | runs |
| Replace an existing file | asks | asks | runs |
| Remove a temporary layer (its data is lost) | asks | asks | runs |
| Tools that use the network or change data directly | asks | asks | runs |
| Python code | asks | asks | runs |

**Allow in this chat** on an approval stops the questions for that kind of action until you start a new chat.
**Allow everything** switches off when QGIS closes. Use it only with data you trust: text inside map data
from other people could mislead the assistant.

Temporary layers are lost when QGIS closes. Ask FloAI to save the ones you want to keep.

## Which login it uses

For Claude, the login of Claude Code for VS Code (`.claude-vscode` in your user folder) if that folder exists, otherwise
the normal login. Change it in the settings under **Claude login folder**. For Codex, its normal login.
Use counts towards that plan's limits.

## What leaves this computer

Your messages, and the layer names, file paths, sample values, query results and map pictures needed to answer,
go to the maker of the model you choose: Anthropic (Claude) or OpenAI (Codex). The data files themselves are not
uploaded, but attached pictures are. Chats are kept on this computer in the QGIS profile folder, under `floai/chats`;
Claude Code and Codex also keep their own record. Deleting a chat in FloAI deletes both.
To look for updates, FloAI also asks GitHub for its newest version. Nothing about you or your project is sent.
