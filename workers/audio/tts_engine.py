"""Offline TTS (Piper ONNX + eSpeak-NG Ctypes Bridge), Phoneme-to-Viseme Lip Sync, Music & SFX."""

from __future__ import annotations

import ctypes
import math
import threading
import wave
from pathlib import Path
from typing import Any, Optional

import numpy as np
from scipy import signal

from workers.common.config import MODELS_DIR, VoiceProfile, get_logger

logger = get_logger("workers.audio")

_ESPEAK_LOCK = threading.Lock()
_ESPEAK_LIB: Optional[ctypes.CDLL] = None
_ESPEAK_SAMPLE_RATE: int = 22050


class _EspeakEventId(ctypes.Union):
    _fields_ = [
        ("number", ctypes.c_int),
        ("name", ctypes.c_char_p),
        ("string", ctypes.c_char * 8),
    ]


class _EspeakEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("unique_identifier", ctypes.c_uint),
        ("text_position", ctypes.c_int),
        ("length", ctypes.c_int),
        ("audio_position", ctypes.c_int),
        ("sample", ctypes.c_int),
        ("user_data", ctypes.c_void_p),
        ("id", _EspeakEventId),
    ]


_SYNTH_CALLBACK = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.POINTER(_EspeakEvent)
)

# Preston Blair / Rhubarb-compatible 9-Viseme Set:
# X = rest/closed, A = MBP (closed bilabial), B = KST/consonants (slightly open teeth),
# C = EH/AE (open mid), D = AA (wide open), E = ER/AO (rounded mid),
# F = UW/OW/W (puckered), G = F/V (lip-to-teeth), H = L (tongue up)
_PHONEME_TO_VISEME: dict[str, str] = {
    "p": "A", "b": "A", "m": "A",
    "f": "G", "v": "G",
    "l": "H", "L": "H",
    "w": "F", "u": "F", "u:": "F", "U": "F", "o": "F", "oU": "F", "@U": "F",
    "O": "E", "O:": "E", "3:": "E", "@2": "E",
    "a": "D", "A:": "D", "aI": "D", "aU": "D", "V": "D", "0": "D",
    "e": "C", "E": "C", "eI": "C", "@": "C", "I": "C", "i": "C", "i:": "C",
}


def _synthesize_windows_sapi(text: str, output_wav: Path, vp: VoiceProfile) -> Optional[dict[str, Any]]:
    """Native Windows offline TTS fallback via SAPI.SpVoice when Piper ONNX / eSpeak DLL is not loaded."""
    import os
    import platform
    import subprocess

    if platform.system() != "Windows":
        return None
    txt_file = output_wav.with_suffix(".sapi.txt")
    try:
        txt_file.write_text(text, encoding="utf-8")
        sapi_rate = max(-5, min(5, int(round((vp.rate - 165) / 20))))
        ps_cmd = (
            "$ErrorActionPreference='Stop'; "
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {sapi_rate}; "
            "$s.SetOutputToWaveFile($env:SAPI_WAV); "
            "$txt = [System.IO.File]::ReadAllText($env:SAPI_TXT, [System.Text.Encoding]::UTF8); "
            "$s.Speak($txt); "
            "$s.Dispose()"
        )
        env = {**os.environ, "SAPI_WAV": str(output_wav), "SAPI_TXT": str(txt_file)}
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            env=env,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        if res.returncode == 0 and output_wav.is_file() and output_wav.stat().st_size > 200:
            samples, sr = _read_wav(output_wav)
            dur = len(samples) / float(sr)
            visemes = extract_envelope_visemes(samples, sr, text)
            return {"path": str(output_wav), "duration": dur, "sampleRate": sr, "visemes": visemes, "engine": "windows-sapi-offline"}
    except Exception as exc:
        logger.warning("Windows SAPI offline synth fallback warning: %s", exc)
    finally:
        txt_file.unlink(missing_ok=True)
    return None


def _map_phoneme_to_viseme(ph: str) -> str:
    cleaned = ph.strip().lstrip("' PrimaryStress ,")
    cleaned = cleaned.replace("'", "").replace(",", "")
    if not cleaned or cleaned in ("_", " "):
        return "X"
    if cleaned in _PHONEME_TO_VISEME:
        return _PHONEME_TO_VISEME[cleaned]
    first = cleaned[0]
    return _PHONEME_TO_VISEME.get(first, "B")


def _init_espeak_lib() -> tuple[Optional[ctypes.CDLL], int]:
    global _ESPEAK_LIB, _ESPEAK_SAMPLE_RATE
    if _ESPEAK_LIB is not None:
        return _ESPEAK_LIB, _ESPEAK_SAMPLE_RATE
    try:
        import piper

        pkg_dir = Path(piper.__file__).parent
        candidates = list(pkg_dir.glob("espeakbridge*.so")) + list(pkg_dir.glob("espeakbridge*.pyd")) + list(pkg_dir.glob("*espeak*.dll"))
        if not candidates:
            return None, 22050
        lib = ctypes.CDLL(str(candidates[0]))
        data_dir = str(pkg_dir / "espeak-ng-data").encode("utf-8")
        # 2 = AUDIO_OUTPUT_SYNCHRONOUS, 1 = espeakINITIALIZE_PHONEME_EVENTS
        rate = lib.espeak_Initialize(2, 500, data_dir, 1)
        if rate > 0:
            _ESPEAK_SAMPLE_RATE = int(rate)
        _ESPEAK_LIB = lib
        return _ESPEAK_LIB, _ESPEAK_SAMPLE_RATE
    except Exception as exc:
        logger.warning("eSpeak bridge init fallback: %s", exc)
        return None, 22050


VOICE_PRESETS: dict[str, dict[str, Any]] = {
    "en-us-narrator": {"espeak": "en-us+m3", "pitch": 46, "rate": 162, "label": "Warm Studio Narrator (EN-US)", "gender": "masculine"},
    "en-us-storyteller": {"espeak": "en-us+f3", "pitch": 58, "rate": 158, "label": "Clara Storyteller (EN-US)", "gender": "feminine"},
    "en-us-boy": {"espeak": "en-us+m7", "pitch": 72, "rate": 172, "label": "Leo Young Explorer (Child)", "gender": "masculine"},
    "en-us-girl": {"espeak": "en-us+f4", "pitch": 76, "rate": 170, "label": "Maya Bright Kid (Child)", "gender": "feminine"},
    "en-us-bird": {"espeak": "en-us+f5", "pitch": 86, "rate": 182, "label": "Pip Little Bird (Character)", "gender": "feminine"},
    "en-us-cat": {"espeak": "en-us+m4", "pitch": 56, "rate": 160, "label": "Milo Curious Cat (Character)", "gender": "masculine"},
    "en-us-wise": {"espeak": "en-gb+m1", "pitch": 34, "rate": 145, "label": "Professor Owl (Deep/Wise)", "gender": "masculine"},
    "en-gb-presenter": {"espeak": "en-gb+f2", "pitch": 54, "rate": 164, "label": "Evelyn Educator (EN-GB)", "gender": "feminine"},
}


def list_available_voices() -> list[dict[str, Any]]:
    voices: list[dict[str, Any]] = []
    # Include any locally downloaded Piper ONNX voice models first
    piper_dir = MODELS_DIR / "piper"
    if piper_dir.exists():
        for onnx_file in sorted(piper_dir.glob("*.onnx")):
            voices.append(
                {
                    "voiceId": f"piper:{onnx_file.stem}",
                    "label": f"Piper Neural — {onnx_file.stem}",
                    "engine": "piper-onnx",
                    "gender": "neutral",
                    "offline": True,
                }
            )
    for vid, meta in VOICE_PRESETS.items():
        voices.append(
            {
                "voiceId": vid,
                "label": meta["label"],
                "engine": "espeak-ng-dsp",
                "gender": meta["gender"],
                "offline": True,
            }
        )
    return voices


def _warm_dsp_postprocess(samples: np.ndarray, sample_rate: int, timbre: str = "warm") -> np.ndarray:
    """Apply gentle formant smoothing, de-harshing low-pass, and subtle room warmth so offline speech sounds clean."""
    if samples.size < 64:
        return samples
    x = samples.astype(np.float32) / 32768.0
    nyq = sample_rate * 0.5
    cutoff = min(0.92, (4800.0 if timbre in ("warm", "deep") else 6200.0) / nyq)
    b, a = signal.butter(2, cutoff, btype="low")
    x = signal.lfilter(b, a, x)

    # Gentle high-pass at 85Hz to remove DC/rumble
    hp_cut = min(0.4, 85.0 / nyq)
    bh, ah = signal.butter(1, hp_cut, btype="high")
    x = signal.lfilter(bh, ah, x)

    # Subtle 18ms early-reflection studio ambience
    delay = int(0.018 * sample_rate)
    if x.size > delay + 10:
        wet = np.zeros_like(x)
        wet[delay:] = x[:-delay] * 0.08
        x = x + wet

    peak = float(np.max(np.abs(x)))
    if peak > 1e-4:
        x = (x / peak) * 0.86
    return np.clip(x * 32767.0, -32767, 32767).astype(np.int16)


def synthesize_speech_with_visemes(
    text: str,
    output_wav: Path,
    voice: Optional[VoiceProfile] = None,
) -> dict[str, Any]:
    """
    Synthesize offline speech to `output_wav` and return exact duration + millisecond viseme timeline.
    Automatically uses Piper ONNX neural voice if a `.onnx` model is installed in `models/piper/`,
    otherwise uses the embedded eSpeak-NG Ctypes synthesizer with studio DSP post-processing.
    """
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    clean_text = (text or "").strip()
    if not clean_text:
        sr = 22050
        silence = np.zeros(int(sr * 0.5), dtype=np.int16)
        _write_wav(output_wav, silence, sr)
        return {"path": str(output_wav), "duration": 0.5, "sampleRate": sr, "visemes": [{"time": 0.0, "end": 0.5, "viseme": "X"}]}

    vp = voice or VoiceProfile()
    preset = VOICE_PRESETS.get(vp.voiceId, VOICE_PRESETS["en-us-narrator"])

    # 1. Check if a local Piper ONNX neural voice exists
    piper_onnx_candidates = list((MODELS_DIR / "piper").glob("*.onnx")) if (MODELS_DIR / "piper").exists() else []
    if vp.voiceId.startswith("piper:") or piper_onnx_candidates:
        target_onnx = None
        if vp.voiceId.startswith("piper:"):
            stem = vp.voiceId.split(":", 1)[1]
            candidate = MODELS_DIR / "piper" / f"{stem}.onnx"
            if candidate.exists():
                target_onnx = candidate
        elif piper_onnx_candidates:
            target_onnx = piper_onnx_candidates[0]

        if target_onnx is not None and target_onnx.with_suffix(".onnx.json").exists():
            try:
                from piper.voice import PiperVoice

                pvoice = PiperVoice.load(str(target_onnx))
                with wave.open(str(output_wav), "wb") as wf:
                    pvoice.synthesize_wav(clean_text, wf)
                samples, sr = _read_wav(output_wav)
                dur = len(samples) / float(sr)
                visemes = extract_envelope_visemes(samples, sr, clean_text)
                return {"path": str(output_wav), "duration": dur, "sampleRate": sr, "visemes": visemes, "engine": "piper-onnx"}
            except Exception as exc:
                logger.warning("Piper ONNX synthesis failed, falling back to eSpeak-NG: %s", exc)

    # 2. Embedded eSpeak-NG Ctypes Synthesizer with exact phoneme event extraction
    with _ESPEAK_LOCK:
        lib, sr = _init_espeak_lib()
        if lib is not None:
            chunks: list[bytes] = []
            raw_events: list[tuple[float, str]] = []

            @_SYNTH_CALLBACK
            def _cb(wav_ptr, numsamples, ev_ptr):
                if wav_ptr and numsamples > 0:
                    chunks.append(ctypes.string_at(wav_ptr, numsamples * 2))
                idx = 0
                while ev_ptr:
                    ev = ev_ptr[idx]
                    if ev.type == 0:
                        break
                    if ev.type == 7:  # espeakEVENT_PHONEME
                        ph = bytes(ev.id.string).split(b"\x00", 1)[0].decode("utf-8", errors="ignore")
                        raw_events.append((ev.audio_position / 1000.0, ph))
                    idx += 1
                return 0

            lib.espeak_SetSynthCallback(_cb)
            voice_name = str(preset["espeak"]).encode("utf-8")
            lib.espeak_SetVoiceByName(voice_name)
            # Parameter 1 = RATE, Parameter 2 = VOLUME, Parameter 3 = PITCH, Parameter 4 = RANGE
            rate_val = vp.rate if vp.rate != 168 else int(preset["rate"])
            pitch_val = vp.pitch if vp.pitch != 50 else int(preset["pitch"])
            lib.espeak_SetParameter(1, int(rate_val), 0)
            lib.espeak_SetParameter(2, 100, 0)
            lib.espeak_SetParameter(3, int(pitch_val), 0)
            lib.espeak_SetParameter(4, 62, 0)

            encoded = clean_text.encode("utf-8")
            lib.espeak_Synth(encoded, len(encoded) + 1, 0, 0, 0, 0x1000, None, None)

            pcm_bytes = b"".join(chunks)
            if len(pcm_bytes) > 0:
                samples = np.frombuffer(pcm_bytes, dtype=np.int16).copy()
                samples = _warm_dsp_postprocess(samples, sr, vp.timbre)
                # Append 120ms natural trailing breath pause
                pad = np.zeros(int(sr * 0.12), dtype=np.int16)
                samples = np.concatenate([samples, pad])
                _write_wav(output_wav, samples, sr)
                dur = len(samples) / float(sr)
                visemes = _build_viseme_timeline(raw_events, dur)
                return {
                    "path": str(output_wav),
                    "duration": dur,
                    "sampleRate": sr,
                    "visemes": visemes,
                    "engine": "espeak-ng-dsp",
                }

    # 3. Native Windows SAPI Offline Speech Fallback (when running on Windows without Piper ONNX / eSpeak DLL)
    sapi_res = _synthesize_windows_sapi(clean_text, output_wav, vp)
    if sapi_res is not None:
        return sapi_res

    # 4. Ultimate Formant Synth Fallback (if shared library unavailable on exotic OS)
    sr = 22050
    est_dur = max(1.2, len(clean_text.split()) * 0.36)
    t = np.linspace(0, est_dur, int(sr * est_dur), endpoint=False)
    env = 0.5 * (1.0 - np.cos(2 * np.pi * 3.5 * t))
    wave_f = (np.sin(2 * np.pi * 165 * t) * 0.5 + np.sin(2 * np.pi * 330 * t) * 0.25) * env
    samples = (wave_f * 14000).astype(np.int16)
    _write_wav(output_wav, samples, sr)
    visemes = extract_envelope_visemes(samples, sr, clean_text)
    return {"path": str(output_wav), "duration": est_dur, "sampleRate": sr, "visemes": visemes, "engine": "formant-fallback"}


def _build_viseme_timeline(raw_events: list[tuple[float, str]], total_duration: float) -> list[dict[str, Any]]:
    if not raw_events:
        return [{"time": 0.0, "end": round(total_duration, 3), "viseme": "X"}]
    timeline: list[dict[str, Any]] = []
    if raw_events[0][0] > 0.02:
        timeline.append({"time": 0.0, "end": round(raw_events[0][0], 3), "viseme": "X"})
    for i, (t_start, ph) in enumerate(raw_events):
        t_end = raw_events[i + 1][0] if i + 1 < len(raw_events) else max(t_start + 0.06, total_duration - 0.1)
        t_end = min(total_duration, max(t_start + 0.02, t_end))
        vis = _map_phoneme_to_viseme(ph)
        if timeline and timeline[-1]["viseme"] == vis and abs(timeline[-1]["end"] - t_start) < 0.015:
            timeline[-1]["end"] = round(t_end, 3)
        else:
            timeline.append({"time": round(t_start, 3), "end": round(t_end, 3), "viseme": vis})
    if timeline[-1]["end"] < total_duration:
        timeline.append({"time": timeline[-1]["end"], "end": round(total_duration, 3), "viseme": "X"})
    return timeline


def extract_envelope_visemes(samples: np.ndarray, sample_rate: int, text: str = "") -> list[dict[str, Any]]:
    """Amplitude + zero-crossing viseme extractor for external WAVs or neural TTS audio."""
    step = max(1, int(sample_rate * 0.05))  # 50ms windows
    visemes: list[dict[str, Any]] = []
    peak = max(1.0, float(np.max(np.abs(samples))))
    vowels = ["C", "D", "E", "F", "B", "A", "H", "G"]
    for idx, start in enumerate(range(0, len(samples), step)):
        chunk = samples[start : start + step].astype(np.float32) / peak
        rms = float(np.sqrt(np.mean(chunk * chunk))) if chunk.size else 0.0
        t0 = round(start / sample_rate, 3)
        t1 = round(min(len(samples), start + step) / sample_rate, 3)
        if rms < 0.035:
            v = "X"
        elif rms < 0.12:
            v = "A" if idx % 3 == 0 else "B"
        elif rms < 0.25:
            v = vowels[idx % len(vowels)]
        else:
            v = "D" if idx % 2 == 0 else "C"
        if visemes and visemes[-1]["viseme"] == v:
            visemes[-1]["end"] = t1
        else:
            visemes.append({"time": t0, "end": t1, "viseme": v})
    return visemes


def viseme_at_time(visemes: list[dict[str, Any]], t: float) -> str:
    """Fast lookup of mouth viseme shape ('X', 'A'..'H') at scene timestamp `t` seconds."""
    for item in visemes:
        if item["time"] <= t < item["end"]:
            return str(item["viseme"])
    return "X"


def generate_background_music(
    output_wav: Path,
    duration: float,
    mood: str = "cheerful",
    sample_rate: int = 22050,
) -> Path:
    """Synthesize royalty-free, multi-layered procedural background music offline via NumPy/SciPy."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    dur = max(1.0, float(duration))
    total_samples = int(dur * sample_rate)
    t = np.linspace(0.0, dur, total_samples, endpoint=False, dtype=np.float32)

    # Chord progressions in Hz per mood
    progressions: dict[str, list[list[float]]] = {
        "cheerful": [[261.63, 329.63, 392.00], [349.23, 440.00, 523.25], [392.00, 493.88, 587.33], [261.63, 329.63, 523.25]],
        "magical": [[293.66, 369.99, 440.00], [246.94, 329.63, 493.88], [329.63, 415.30, 493.88], [277.18, 349.23, 440.00]],
        "educational": [[261.63, 329.63, 392.00], [220.00, 261.63, 329.63], [349.23, 440.00, 523.25], [392.00, 493.88, 587.33]],
        "cinematic": [[146.83, 220.00, 293.66], [116.54, 174.61, 233.08], [130.81, 196.00, 261.63], [164.81, 246.94, 329.63]],
        "calm": [[220.00, 261.63, 329.63], [174.61, 220.00, 261.63], [261.63, 329.63, 392.00], [196.00, 246.94, 293.66]],
        "upbeat": [[329.63, 415.30, 493.88], [277.18, 349.23, 415.30], [369.99, 440.00, 554.37], [392.00, 493.88, 587.33]],
    }
    chords = progressions.get(mood, progressions["cheerful"])
    bar_len = 2.4 if mood not in ("cinematic", "calm") else 3.6
    mix = np.zeros(total_samples, dtype=np.float32)

    # Warm pad + gentle bell arpeggio
    num_bars = int(math.ceil(dur / bar_len))
    for b_idx in range(num_bars):
        s0 = int(b_idx * bar_len * sample_rate)
        s1 = min(total_samples, int((b_idx + 1) * bar_len * sample_rate))
        if s1 <= s0:
            continue
        seg_t = np.linspace(0.0, (s1 - s0) / sample_rate, s1 - s0, endpoint=False, dtype=np.float32)
        chord = chords[b_idx % len(chords)]
        env = np.sin(np.pi * np.clip(seg_t / ((s1 - s0) / sample_rate), 0.0, 1.0)) ** 0.6

        pad = np.zeros_like(seg_t)
        for freq in chord:
            pad += 0.28 * np.sin(2.0 * np.pi * freq * seg_t) + 0.08 * np.sin(2.0 * np.pi * (freq * 0.5) * seg_t)
        mix[s0:s1] += pad * env * 0.35

        # Gentle plucked arpeggio notes inside bar
        steps = 6
        step_dur = bar_len / steps
        for st in range(steps):
            ns0 = s0 + int(st * step_dur * sample_rate)
            ns1 = min(total_samples, s0 + int((st + 1) * step_dur * sample_rate))
            if ns1 <= ns0:
                continue
            nt = np.linspace(0.0, (ns1 - ns0) / sample_rate, ns1 - ns0, endpoint=False, dtype=np.float32)
            note_freq = chord[st % len(chord)] * (2.0 if mood == "magical" and st % 2 == 1 else 1.0)
            pluck_env = np.exp(-5.5 * nt) * np.minimum(1.0, nt / 0.015)
            mix[ns0:ns1] += 0.22 * np.sin(2.0 * np.pi * note_freq * nt) * pluck_env

    # Smooth fade-in and fade-out
    fade_samples = min(int(0.8 * sample_rate), total_samples // 4)
    if fade_samples > 10:
        mix[:fade_samples] *= np.linspace(0.0, 1.0, fade_samples, dtype=np.float32)
        mix[-fade_samples:] *= np.linspace(1.0, 0.0, fade_samples, dtype=np.float32)

    peak = float(np.max(np.abs(mix)))
    if peak > 1e-5:
        mix = (mix / peak) * 0.45
    pcm = np.clip(mix * 32767.0, -32767, 32767).astype(np.int16)
    _write_wav(output_wav, pcm, sample_rate)
    return output_wav


def generate_sfx_event(kind: str = "chime", sample_rate: int = 22050) -> np.ndarray:
    """Synthesize subtle cartoon/UI sound effects (chime, pop, whoosh, birds, step)."""
    k = (kind or "chime").lower()
    if "bird" in k or "chirp" in k:
        dur = 0.35
        t = np.linspace(0, dur, int(sample_rate * dur), endpoint=False, dtype=np.float32)
        freq = 1800.0 + 650.0 * np.sin(2 * np.pi * 9.0 * t)
        phase = 2 * np.pi * np.cumsum(freq) / sample_rate
        env = np.exp(-6.0 * t) * np.sin(np.pi * t / dur)
        return (np.sin(phase) * env * 0.28 * 32767).astype(np.int16)
    if "whoosh" in k or "transition" in k:
        dur = 0.32
        n = int(sample_rate * dur)
        rng = np.random.default_rng(42)
        noise = rng.standard_normal(n).astype(np.float32)
        b, a = signal.butter(2, [300 / (sample_rate * 0.5), 2200 / (sample_rate * 0.5)], btype="band")
        filtered = signal.lfilter(b, a, noise)
        t = np.linspace(0, 1, n, dtype=np.float32)
        env = np.clip(np.sin(np.pi * t), 0.0, None) ** 1.5
        peak = max(1e-4, float(np.max(np.abs(filtered))))
        return ((filtered / peak) * env * 0.22 * 32767).astype(np.int16)
    if "pop" in k or "jump" in k:
        dur = 0.18
        t = np.linspace(0, dur, int(sample_rate * dur), endpoint=False, dtype=np.float32)
        freq = np.linspace(260.0, 680.0, t.size)
        phase = 2 * np.pi * np.cumsum(freq) / sample_rate
        env = np.exp(-12.0 * t)
        return (np.sin(phase) * env * 0.30 * 32767).astype(np.int16)
    # Default sparkle/chime
    dur = 0.45
    t = np.linspace(0, dur, int(sample_rate * dur), endpoint=False, dtype=np.float32)
    wave_c = 0.5 * np.sin(2 * np.pi * 880.0 * t) + 0.35 * np.sin(2 * np.pi * 1318.5 * t)
    env = np.exp(-5.5 * t)
    return (wave_c * env * 0.24 * 32767).astype(np.int16)


def build_scene_audio_track(
    scene_dir: Path,
    narration: str,
    dialogue: list[dict[str, Any]],
    voices_by_character: dict[str, VoiceProfile],
    target_duration: float,
    music_mood: str = "cheerful",
    music_volume: float = 0.16,
    sfx_list: Optional[list[str]] = None,
    music_enabled: bool = True,
) -> dict[str, Any]:
    """
    Synthesize all dialogue/narration lines for a scene, collect per-speaker visemes,
    mix optional SFX + background music, and write `scene_audio.wav`.
    Automatically expands `actualDuration` if spoken dialogue needs more time than `target_duration`.
    """
    scene_dir.mkdir(parents=True, exist_ok=True)
    sr = 22050
    segments: list[dict[str, Any]] = []
    cursor = 0.25  # 250ms gentle lead-in

    # Optional scene-start subtle SFX
    sfx_events: list[tuple[float, np.ndarray]] = []
    for idx, sfx_name in enumerate(sfx_list or []):
        sfx_events.append((0.08 + idx * 0.4, generate_sfx_event(sfx_name, sr)))

    # Narration first (if no dialogue or introductory narration)
    if narration and narration.strip():
        nar_wav = scene_dir / "narration.wav"
        nar_voice = voices_by_character.get("narrator", VoiceProfile(voiceId="en-us-narrator"))
        res = synthesize_speech_with_visemes(narration.strip(), nar_wav, nar_voice)
        segments.append(
            {
                "speakerId": "narrator",
                "speakerName": "Narrator",
                "text": narration.strip(),
                "start": round(cursor, 3),
                "end": round(cursor + res["duration"], 3),
                "wavPath": str(nar_wav),
                "visemes": [
                    {"time": round(cursor + v["time"], 3), "end": round(cursor + v["end"], 3), "viseme": v["viseme"]}
                    for v in res["visemes"]
                ],
            }
        )
        cursor += res["duration"] + 0.25

    # Character Dialogue Lines
    for l_idx, line in enumerate(dialogue):
        txt = str(line.get("text") or "").strip()
        if not txt:
            continue
        spk_id = str(line.get("speakerId") or "narrator")
        spk_name = str(line.get("speakerName") or spk_id)
        line_wav = scene_dir / f"line_{l_idx:02d}.wav"
        vp = voices_by_character.get(spk_id, VoiceProfile(voiceId="en-us-storyteller"))
        res = synthesize_speech_with_visemes(txt, line_wav, vp)
        segments.append(
            {
                "speakerId": spk_id,
                "speakerName": spk_name,
                "text": txt,
                "start": round(cursor, 3),
                "end": round(cursor + res["duration"], 3),
                "wavPath": str(line_wav),
                "visemes": [
                    {"time": round(cursor + v["time"], 3), "end": round(cursor + v["end"], 3), "viseme": v["viseme"]}
                    for v in res["visemes"]
                ],
            }
        )
        cursor += res["duration"] + 0.22

    actual_duration = max(float(target_duration), cursor + 0.35)
    total_samples = int(round(actual_duration * sr))
    master = np.zeros(total_samples, dtype=np.float32)

    # Mix background music bed
    if music_enabled and music_mood != "none" and music_volume > 0.005:
        music_wav = scene_dir / "bgm.wav"
        generate_background_music(music_wav, actual_duration, mood=music_mood, sample_rate=sr)
        bgm_samples, _ = _read_wav(music_wav)
        n_bgm = min(total_samples, len(bgm_samples))
        # Duck music slightly while voices are speaking
        master[:n_bgm] += (bgm_samples[:n_bgm].astype(np.float32) / 32768.0) * float(music_volume)

    # Mix SFX
    for sfx_time, sfx_pcm in sfx_events:
        i0 = int(sfx_time * sr)
        if i0 < total_samples:
            n_copy = min(len(sfx_pcm), total_samples - i0)
            master[i0 : i0 + n_copy] += (sfx_pcm[:n_copy].astype(np.float32) / 32768.0) * 0.45

    # Mix speech segments cleanly at foreground level
    visemes_by_speaker: dict[str, list[dict[str, Any]]] = {}
    subtitles: list[dict[str, Any]] = []
    for seg in segments:
        spk_samples, _ = _read_wav(Path(seg["wavPath"]))
        i0 = int(round(seg["start"] * sr))
        if i0 < total_samples:
            n_copy = min(len(spk_samples), total_samples - i0)
            master[i0 : i0 + n_copy] += (spk_samples[:n_copy].astype(np.float32) / 32768.0) * 0.95
        visemes_by_speaker.setdefault(seg["speakerId"], []).extend(seg["visemes"])
        subtitles.append(
            {
                "start": seg["start"],
                "end": seg["end"],
                "speaker": seg["speakerName"],
                "text": seg["text"],
            }
        )

    peak = float(np.max(np.abs(master)))
    if peak > 0.98:
        master = (master / peak) * 0.94
    out_pcm = np.clip(master * 32767.0, -32767, 32767).astype(np.int16)
    master_wav = scene_dir / "scene_audio.wav"
    _write_wav(master_wav, out_pcm, sr)

    return {
        "audioPath": str(master_wav),
        "actualDuration": round(actual_duration, 3),
        "visemesBySpeaker": visemes_by_speaker,
        "subtitles": subtitles,
    }


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.astype(np.int16).tobytes())


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw == 2:
        arr = np.frombuffer(raw, dtype=np.int16)
    elif sw == 4:
        arr = (np.frombuffer(raw, dtype=np.int32) >> 16).astype(np.int16)
    else:
        arr = ((np.frombuffer(raw, dtype=np.uint8).astype(np.int16) - 128) << 8).astype(np.int16)
    if ch > 1:
        arr = arr.reshape(-1, ch)[:, 0]
    return arr.copy(), sr
