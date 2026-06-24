#!/usr/bin/env python3
"""Shared warm faster-whisper service. POST wav bytes to /transcribe?language=en -> {text, language}."""
import io, os
from fastapi import FastAPI, Request
from faster_whisper import WhisperModel

MODEL = os.environ.get("SV_WHISPER_MODEL", "large-v3-turbo")
print(f"loading {MODEL} (cpu/int8) ...", flush=True)
model = WhisperModel(MODEL, device="cpu", compute_type="int8")
print("model warm.", flush=True)

app = FastAPI(title="strixy-whisper")

@app.get("/health")
def health():
    return {"ok": True, "model": MODEL}

@app.post("/transcribe")
async def transcribe(request: Request, language: str | None = None, beam_size: int = 1):
    data = await request.body()
    segs, info = model.transcribe(io.BytesIO(data), beam_size=beam_size, language=language)
    return {"text": "".join(s.text for s in segs).strip(), "language": info.language}
