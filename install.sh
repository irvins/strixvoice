#!/usr/bin/env bash
# strixvoice installer (Fedora/Nobara + GNOME Wayland). Idempotent: safe to re-run.
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO"

echo "==> strixvoice install (repo: $REPO)"

# 0) sanity
[ "${XDG_CURRENT_DESKTOP:-}" = "GNOME" ] || echo "WARN: not GNOME (\$XDG_CURRENT_DESKTOP=${XDG_CURRENT_DESKTOP:-unset}); hotkeys/notify assume GNOME."
command -v uv >/dev/null || { echo "ERROR: uv not found. Install: curl -LsSf https://astral.sh/uv/install.sh | sh"; exit 1; }

# 1) system packages
echo "==> system packages (needs sudo)"
sudo dnf install -y ydotool wl-clipboard pipewire-utils libnotify || true

# 2) config
[ -f config.env ] || { cp config.env.example config.env; echo "==> created config.env from example - EDIT IT (esp. SV_SINK, SV_WHISPER_MODEL) then re-run if needed"; }
set -a; . ./config.env; set +a

# 3) venvs
echo "==> python venvs"
[ -d .venv ]      || uv venv --python 3.12 .venv
[ -d .venv-wake ] || uv venv --python 3.11 .venv-wake
uv pip install --python .venv/bin/python      faster-whisper webrtcvad numpy fastapi uvicorn "setuptools<81"
uv pip install --python .venv-wake/bin/python openwakeword onnxruntime

# 4) models (whisper downloads on first run; pre-pull openwakeword)
echo "==> downloading wake-word models"
.venv-wake/bin/python -c "import openwakeword.utils as u; u.download_models()"
echo "==> warming whisper model ($SV_WHISPER_MODEL) - first time downloads it"
.venv/bin/python -c "from faster_whisper import WhisperModel; WhisperModel(\"$SV_WHISPER_MODEL\", device=\"cpu\", compute_type=\"int8\"); print(\"whisper ready\")"

# 5) systemd --user units (substitute @REPO@)
echo "==> systemd --user services"
mkdir -p ~/.config/systemd/user
for u in strixy-whisper ydotoold strixvoice strixvoice-wake; do
  sed "s|@REPO@|$REPO|g" "systemd/$u.service" > ~/.config/systemd/user/$u.service
done
systemctl --user daemon-reload
systemctl --user enable --now strixy-whisper.service ydotoold.service strixvoice.service strixvoice-wake.service

# 6) GNOME hotkeys (activate + emergency stop)
echo "==> GNOME hotkeys: activate=$SV_HOTKEY_ACTIVATE  stop=$SV_HOTKEY_STOP"
python3 - "$REPO" "$SV_HOTKEY_ACTIVATE" "$SV_HOTKEY_STOP" << "PY"
import ast, subprocess, sys
repo, act, stop = sys.argv[1], sys.argv[2], sys.argv[3]
SCHEMA="org.gnome.settings-daemon.plugins.media-keys"
CB=SCHEMA+".custom-keybinding"
base="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
defs={base+"strixvoice/":("strixvoice activate", repo+"/sv-trigger", act),
      base+"strixvoice-stop/":("strixvoice stop", repo+"/sv-stop", stop)}
cur=subprocess.run(["gsettings","get",SCHEMA,"custom-keybindings"],capture_output=True,text=True).stdout.strip()
try: lst=ast.literal_eval(cur)
except Exception: lst=[]
if not isinstance(lst,list): lst=[]
for kp in defs:
    if kp not in lst: lst.append(kp)
subprocess.run(["gsettings","set",SCHEMA,"custom-keybindings",str(lst)])
for kp,(name,cmd,binding) in defs.items():
    subprocess.run(["gsettings","set",f"{CB}:{kp}","name",name])
    subprocess.run(["gsettings","set",f"{CB}:{kp}","command",cmd])
    subprocess.run(["gsettings","set",f"{CB}:{kp}","binding",binding])
print("hotkeys set")
PY

echo ""
echo "==> DONE. Say \"$SV_WAKEWORD\" or press $SV_HOTKEY_ACTIVATE, then talk."
echo "    Logs:   journalctl --user -u strixvoice -f"
echo "    Status: systemctl --user status strixvoice strixvoice-wake strixy-whisper"
