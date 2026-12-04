#!/usr/bin/env python3
"""Small JSON bridge for the Node Faster-Whisper provider."""
import json
import sys
from faster_whisper import WhisperModel

def main() -> None:
    if len(sys.argv) != 6:
        raise SystemExit("usage: faster_whisper_transcribe.py INPUT OUTPUT_JSON MODEL COMPUTE_TYPE LANGUAGE")
    input_path, output_path, model_name, compute_type, language = sys.argv[1:]
    model = WhisperModel(model_name, device="cpu", compute_type=compute_type, cpu_threads=4)
    segments, _info = model.transcribe(
        input_path,
        language=None if language == "auto" else language,
        beam_size=5,
        vad_filter=True,
        word_timestamps=False,
    )
    result = {
        "segments": [
            {"start": float(segment.start), "end": float(segment.end), "text": segment.text.strip()}
            for segment in segments
            if segment.text and segment.text.strip()
        ]
    }
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False)

if __name__ == "__main__":
    main()
