# strixvoice

Hands-free, fully-local voice dictation for **Fedora/Nobara + GNOME (Wayland)**.
Say a wake word (or hit a hotkey), talk, and your speech is typed into whatever app is focused.
Speech-to-text runs on your own machine (faster-whisper); nothing leaves the box.

Built for an AMD "Strixy" box but runs on any Fedora/GNOME machine. Tune the whisper model size for your RAM.

## What it does
- **Wake word** ("hey rhasspy" by default) or **hotkey** (Ctrl+Cmd+Space) to start
- **Conversation mode**: keeps re-arming for the next sentence until you go quiet
- **Emergency stop** hotkey (Ctrl+Option+Space) aborts instantly
- Pastes via clipboard (handles any language; works in browsers, GUI fields, TUIs incl. the Claude CLI)
- Audio chimes + GNOME mic-icon as "listening" cue

## Architecture
| Piece | What | Where |
|---|---|---|
| `whisper_server.py` | warm faster-whisper, HTTP `:8771` | `.venv` (py3.12), systemd `strixy-whisper` |
| `daemon.py` | mic capture -> VAD endpoint -> POST to whisper -> paste | `.venv` (py3.12), systemd `strixvoice` |
| `wake.py` | openWakeWord always-listening -> pokes daemon | `.venv-wake` (py3.11!), systemd `strixvoice-wake` |
| `sv-trigger` / `sv-stop` | poke / abort the daemon (bound to hotkeys) | host |
| ydotool | injects Ctrl+V at kernel level (compositor-agnostic) | systemd `ydotoold` |

Daemon and wake listener talk over a unix socket (`\$XDG_RUNTIME_DIR/strixvoice.sock`).

## Why two venvs / Python versions
- `.venv` = **py3.12**: faster-whisper, webrtcvad (needs `setuptools<81` for pkg_resources).
- `.venv-wake` = **py3.11**: openWakeWord hard-requires `tflite-runtime`, which has **no py3.12+ wheel**.
  (System py3.14 breaks both - hence pinned venvs.)

## Prerequisites
- Fedora/Nobara with **GNOME on Wayland**
- [`uv`](https://docs.astral.sh/uv/) installed
- A microphone (set it as the default PipeWire source; boost gain via `SV_MIC_GAIN` if quiet)
- An always-on graphical session (input injection needs a live desktop; `/dev/uinput` is granted to the active-session user via ACL, so ydotool runs without root)

## Install
\`\`\`bash
git clone <this-repo> strixvoice && cd strixvoice
cp config.env.example config.env   # then EDIT (see below)
./install.sh
\`\`\`
Re-running `install.sh` is safe (idempotent).

## Configure (`config.env`)
- **`SV_SINK`** - chime output device. Empty = system default. Find yours: `wpctl status` (Sinks) or `pw-cli ls Node | grep node.name`.
- **`SV_WHISPER_MODEL`** - RAM/accuracy tradeoff: `tiny` `base` `small` `medium` `large-v3-turbo`.
  *Less RAM? Use `small` (~0.5GB) or `base` (~0.15GB).* `large-v3-turbo` (~1.5GB) is most accurate.
- **`SV_WAKEWORD`** - `hey_rhasspy` `hey_jarvis` `hey_mycroft` `alexa`. (Custom phrase = train an openWakeWord model.)
- **`SV_MIC_GAIN`** - applied to default source at daemon start (1.0 = unchanged; raise if your mic is quiet).
- **`SV_HOTKEY_ACTIVATE` / `SV_HOTKEY_STOP`** - GNOME accel syntax (`<Super>`=Cmd, `<Alt>`=Option).

## Usage
- Say **"hey rhasspy"** (or press the activate hotkey) -> beep -> talk -> pause -> it types.
- Conversation: after each sentence it re-arms (higher beep). Stop talking to end.
- **Ctrl+Option+Space** = abort now.

## Troubleshooting
- `journalctl --user -u strixvoice -f` (and `-u strixvoice-wake`, `-u strixy-whisper`)
- Nothing types into a **bare terminal**: terminals need Ctrl+Shift+V; works in GUI/browser/TUIs.
- `systemctl --user` over SSH: export `XDG_RUNTIME_DIR=/run/user/\$(id -u)` and `DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/\$(id -u)/bus`.
- Wake word too sensitive / not sensitive: tune `SV_WAKE_THRESHOLD`.
- No notification banners on GNOME: known; rely on the mic icon + the pasted text.

## Uninstall
\`\`\`bash
systemctl --user disable --now strixvoice strixvoice-wake strixy-whisper ydotoold
rm ~/.config/systemd/user/{strixvoice,strixvoice-wake,strixy-whisper,ydotoold}.service
# remove the two custom GNOME keybindings in Settings > Keyboard > Custom Shortcuts
\`\`\`
