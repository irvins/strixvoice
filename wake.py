#!/usr/bin/env python3
"""strixvoice wake listener (py3.11 venv): openWakeWord -> pokes the daemon socket. Config via env."""
import os, socket, subprocess, time
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
import numpy as np
from openwakeword.model import Model

SOCK = f"{RUNTIME}/strixvoice.sock"
WAKEWORD = os.environ.get("SV_WAKEWORD", "hey_rhasspy")
THRESHOLD = float(os.environ.get("SV_WAKE_THRESHOLD", "0.5"))
COOLDOWN = 7.0
NBYTES = 1280 * 2

def read_exact(stream, n):
    b = b""
    while len(b) < n:
        c = stream.read(n - len(b))
        if not c: return None
        b += c
    return b

def trigger():
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(SOCK); s.sendall(b"go"); s.close()
    except Exception as e:
        print("trigger fail:", e, flush=True)

model = Model(wakeword_models=[WAKEWORD], inference_framework="onnx")
proc = subprocess.Popen(["pw-record","--rate","16000","--channels","1","--format","s16","--raw","-"],
                        stdout=subprocess.PIPE)
print(f"wake listener ready ({WAKEWORD}, thr={THRESHOLD})", flush=True)
last = 0.0
while True:
    buf = read_exact(proc.stdout, NBYTES)
    if buf is None: break
    score = model.predict(np.frombuffer(buf, dtype="<i2")).get(WAKEWORD, 0.0)
    now = time.time()
    if score > THRESHOLD and now - last > COOLDOWN:
        last = now; print(f"WAKE! score={score:.2f}", flush=True); trigger()
