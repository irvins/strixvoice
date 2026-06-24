#!/usr/bin/env python3
"""strixvoice daemon: trigger -> conversation loop -> shared whisper svc -> paste into focus.
Config via env (see config.env). SIGUSR1 = emergency abort (kills capture, skips paste, daemon survives)."""
import os, socket, subprocess, math, wave, io, time, urllib.request, json, signal

RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
os.environ.setdefault("WAYLAND_DISPLAY", "wayland-0")
os.environ.setdefault("YDOTOOL_SOCKET", f"{RUNTIME}/.ydotool_socket")

import numpy as np
import webrtcvad

RATE = 16000
FRAME_BYTES = 640
START_FRAMES = 4
SILENCE_FRAMES = 40
PREROLL_FRAMES = 20
CALIB_FRAMES = 20
NO_SPEECH_FRAMES = 250
MAX_FRAMES = 60 * 50

SINK = os.environ.get("SV_SINK", "").strip()
PORT = os.environ.get("SV_WHISPER_PORT", "8771")
LANG = os.environ.get("SV_LANG", "en")
WHISPER_URL = f"http://127.0.0.1:{PORT}/transcribe?language={LANG}"
MIC_GAIN = os.environ.get("SV_MIC_GAIN", "").strip()
SOCK = f"{RUNTIME}/strixvoice.sock"
SILENCE_WAV = "/tmp/sv_silence.wav"

vad = webrtcvad.Vad(2)
CURRENT_PROC = None
ABORT = False

def on_abort(signum, frame):
    global ABORT, CURRENT_PROC
    ABORT = True
    if CURRENT_PROC:
        try: CURRENT_PROC.terminate()
        except Exception: pass

def play(path):
    cmd = ["pw-play"] + (["--target", SINK] if SINK else []) + [path]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def frame_rms(buf):
    a = np.frombuffer(buf, dtype="<i2").astype("float32") / 32768.0
    return float(np.sqrt(np.mean(a**2))) if a.size else 0.0

def read_exact(stream, n):
    buf = b""
    while len(buf) < n:
        c = stream.read(n - len(buf))
        if not c: return None
        buf += c
    return buf

def ensure_silence():
    if not os.path.exists(SILENCE_WAV):
        with wave.open(SILENCE_WAV, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
            w.writeframes(b"\x00\x00" * (RATE * 65))
    return SILENCE_WAV

def chime(freq, ms=120):
    n = int(RATE*ms/1000); t = np.linspace(0, ms/1000, n, False)
    wav = (0.25*np.sin(2*math.pi*freq*t)*32767).astype("<i2")
    p = f"/tmp/sv_chime_{freq}.wav"
    with wave.open(p,"wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(wav.tobytes())
    play(p)

def notify_show(body, close_after=2.5):
    r = subprocess.run(["notify-send","-a","strixvoice","-p","-t","0","strixvoice",body],
                       capture_output=True, text=True)
    nid = r.stdout.strip()
    if nid and close_after:
        subprocess.Popen(["sh","-c",
            f"sleep {close_after}; gdbus call --session --dest org.freedesktop.Notifications "
            f"--object-path /org/freedesktop/Notifications "
            f"--method org.freedesktop.Notifications.CloseNotification {nid}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def paste(text):
    old = subprocess.run(["wl-paste","-n"], capture_output=True).stdout
    subprocess.run(["wl-copy"], input=text.encode())
    subprocess.run(["ydotool","key","29:1","47:1","47:0","29:0"])
    time.sleep(0.3)
    subprocess.run(["wl-copy"], input=old)

def transcribe(pcm):
    b = io.BytesIO()
    with wave.open(b,"wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm)
    req = urllib.request.Request(WHISPER_URL, data=b.getvalue(),
                                 headers={"Content-Type":"application/octet-stream"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("text","").strip()

def capture_cycle(start_freq=880):
    global CURRENT_PROC, ABORT
    ka = play(ensure_silence())
    time.sleep(0.3)
    if ABORT: ka.terminate(); return False
    chime(start_freq)
    proc = subprocess.Popen(["pw-record","--rate","16000","--channels","1","--format","s16","--raw","-"],
                            stdout=subprocess.PIPE)
    CURRENT_PROC = proc
    calib = []
    for _ in range(CALIB_FRAMES):
        b = read_exact(proc.stdout, FRAME_BYTES)
        if b is None: break
        calib.append(frame_rms(b))
    noise = float(np.median(calib)) if calib else 0.0
    thr = max(0.030, noise*2.2)
    print(f"  noise={noise:.4f} gate={thr:.4f}", flush=True)
    preroll, frames = [], []
    in_speech=False; silence=0; total=0; vrun=0
    try:
        while True:
            if ABORT: break
            buf = read_exact(proc.stdout, FRAME_BYTES)
            if buf is None: break
            total += 1
            if total > MAX_FRAMES: break
            voiced = (frame_rms(buf) > thr) and vad.is_speech(buf, RATE)
            if not in_speech:
                if total > NO_SPEECH_FRAMES: break
                preroll.append(buf); preroll = preroll[-PREROLL_FRAMES:]
                vrun = vrun+1 if voiced else 0
                if vrun >= START_FRAMES:
                    in_speech=True; frames=list(preroll); silence=0
            else:
                frames.append(buf)
                silence = 0 if voiced else silence+1
                if silence >= SILENCE_FRAMES: break
    finally:
        proc.terminate(); CURRENT_PROC = None
    if ABORT:
        ka.terminate(); chime(330, 200); print("  ABORTED", flush=True)
        notify_show("⏹ stopped", 1.2); return False
    chime(660)
    time.sleep(0.4); ka.terminate()
    pcm = b"".join(frames)
    print(f"  captured {len(pcm)/2/RATE:.2f}s frames={len(frames)}", flush=True)
    if not pcm:
        print("  no speech", flush=True); notify_show("— no speech", 1.2); return False
    try:
        text = transcribe(pcm)
    except Exception as e:
        print(f"  whisper svc error: {e}", flush=True); notify_show("⚠ whisper error", 2); return False
    print(f"  -> {text!r}", flush=True)
    if text:
        paste(text); notify_show(f"✅ {text[:60]}", 2.5); return True
    notify_show("— no speech", 1.2); return False

def main():
    global ABORT
    signal.signal(signal.SIGUSR1, on_abort)
    if MIC_GAIN:
        subprocess.run(["wpctl","set-volume","@DEFAULT_AUDIO_SOURCE@",MIC_GAIN],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.path.exists(SOCK): os.unlink(SOCK)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK); srv.listen(4)
    busy = False
    print(f"strixvoice daemon ready (socket {SOCK}); whisper={WHISPER_URL}; sink={SINK or 'default'}", flush=True)
    while True:
        conn, _ = srv.accept()
        try:
            conn.recv(16)
            if busy:
                print("  (busy, ignoring)", flush=True); continue
            busy = True; ABORT = False
            print("trigger -> conversation", flush=True)
            first = True
            while capture_cycle(880 if first else 990):
                first = False
                if ABORT: break
                print("  re-arm (conversation)", flush=True)
        finally:
            busy = False; conn.close()

if __name__ == "__main__":
    main()
