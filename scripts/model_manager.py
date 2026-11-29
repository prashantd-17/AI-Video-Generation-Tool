"""Optional Local Open-Source Model Helper (Piper Voices & Ollama Check)."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = REPO_ROOT / "models"


def main() -> int:
    parser = argparse.ArgumentParser(description="Local AI Video Studio — Open-Source Model Helper")
    parser.add_argument("--piper-voice", default="", help="Download an MIT-licensed Piper ONNX voice (e.g., en_US-amy-low)")
    parser.add_argument("--audit", action="store_true", help="Print hardware & local runtime compatibility report")
    args = parser.parse_args()

    sys.path.insert(0, str(REPO_ROOT))
    from workers.hardware import detect_hardware_and_runtimes

    if args.audit or not args.piper_voice:
        import json

        report = detect_hardware_and_runtimes()
        print(json.dumps(report, indent=2))

    if args.piper_voice:
        piper_dir = MODELS_DIR / "piper"
        piper_dir.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, "-m", "piper.download_voices", args.piper_voice, "--download-dir", str(piper_dir)]
        print(f"Downloading Piper voice '{args.piper_voice}' into {piper_dir} ...")
        return subprocess.call(cmd)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
