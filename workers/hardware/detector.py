"""Hardware audit & adaptive execution profile detector (Windows AMD/NVIDIA/Intel + Linux)."""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import psutil

from workers.common.config import REPO_ROOT, get_logger, resolve_ffmpeg_path

logger = get_logger("workers.hardware")

_CACHE_LOCK = threading.Lock()
_STATIC_HW_CACHE: Optional[dict[str, Any]] = None
_REPORT_CACHE: Optional[dict[str, Any]] = None
_REPORT_CACHE_TS: float = 0.0
_REPORT_TTL_SECONDS: float = 12.0


def _run_cmd(cmd: list[str], timeout: float = 4.0) -> str:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return (res.stdout or "").strip()
    except Exception:
        return ""


def _detect_windows_gpus() -> list[dict[str, Any]]:
    """Query Win32_VideoController once for GPU vendor, model & VRAM on Windows."""
    ps_script = (
        "Get-CimInstance Win32_VideoController | "
        "Select-Object Name, AdapterCompatibility, DriverVersion, AdapterRAM | ConvertTo-Json -Compress"
    )
    raw = _run_cmd(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script], timeout=6.0)
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        items = parsed if isinstance(parsed, list) else [parsed]
        gpus = []
        for item in items:
            name = str(item.get("Name") or "Unknown GPU")
            compat = str(item.get("AdapterCompatibility") or "")
            adapter_ram = int(item.get("AdapterRAM") or 0)
            vram_mb = round(adapter_ram / (1024 * 1024)) if adapter_ram > 0 else 0
            vendor = "Unknown"
            upper = f"{name} {compat}".upper()
            if "AMD" in upper or "RADEON" in upper or "ADVANCED MICRO" in upper:
                vendor = "AMD"
            elif "NVIDIA" in upper or "GEFORCE" in upper or "RTX" in upper or "GTX" in upper:
                vendor = "NVIDIA"
            elif "INTEL" in upper:
                vendor = "Intel"
            gpus.append(
                {
                    "vendor": vendor,
                    "model": name,
                    "vramMb": vram_mb,
                    "driverVersion": str(item.get("DriverVersion") or "unknown"),
                }
            )
        return gpus
    except Exception:
        return []


def _detect_linux_gpus() -> list[dict[str, Any]]:
    gpus: list[dict[str, Any]] = []
    if shutil.which("nvidia-smi"):
        out = _run_cmd(
            ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"]
        )
        for line in out.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 3:
                gpus.append(
                    {
                        "vendor": "NVIDIA",
                        "model": parts[0],
                        "vramMb": int(float(parts[1])),
                        "driverVersion": parts[2],
                    }
                )
    drm_root = Path("/sys/class/drm")
    if not gpus and drm_root.exists():
        for card in sorted(drm_root.glob("card[0-9]")):
            vram_file = card / "device" / "mem_info_vram_total"
            vendor_file = card / "device" / "vendor"
            if vendor_file.exists():
                vid = vendor_file.read_text(errors="ignore").strip().lower()
                vram_mb = 0
                if vram_file.exists():
                    try:
                        vram_mb = int(vram_file.read_text().strip()) // (1024 * 1024)
                    except Exception:
                        vram_mb = 0
                vendor = (
                    "AMD"
                    if "1002" in vid
                    else ("NVIDIA" if "10de" in vid else ("Intel" if "8086" in vid else "Virtual/CPU"))
                )
                if vendor in ("AMD", "NVIDIA", "Intel"):
                    gpus.append(
                        {
                            "vendor": vendor,
                            "model": f"{vendor} Graphics ({card.name})",
                            "vramMb": vram_mb,
                            "driverVersion": "kernel-drm",
                        }
                    )
    return gpus


def _detect_cpu_model() -> str:
    sys_name = platform.system()
    if sys_name == "Windows":
        reg_cpu = os.environ.get("PROCESSOR_IDENTIFIER", "")
        out = _run_cmd(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "(Get-CimInstance Win32_Processor | Select-Object -First 1).Name",
            ],
            timeout=5.0,
        )
        if out:
            return out
        if reg_cpu:
            return reg_cpu
    elif sys_name == "Linux":
        try:
            for line in Path("/proc/cpuinfo").read_text(errors="ignore").splitlines():
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
        except Exception:
            pass
    return platform.processor() or "x86_64 Processor"


def fast_tcp_port_open(url: str, timeout: float = 0.15) -> bool:
    """
    Fast non-blocking TCP socket pre-check (150ms max) so closed local ports on Windows
    never trigger 2-second SYN retransmission delays inside HTTP clients!
    """
    try:
        parsed = urlparse(url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def probe_http_json(url: str, timeout: float = 0.6) -> tuple[bool, Any]:
    if not fast_tcp_port_open(url, timeout=0.15):
        return False, None
    try:
        import httpx

        with httpx.Client(timeout=timeout) as client:
            resp = client.get(url)
            if resp.status_code < 400:
                return True, resp.json()
    except Exception:
        pass
    return False, None


def _get_static_hardware_info() -> dict[str, Any]:
    """Detect static CPU, GPU, OS, ONNX & PyTorch providers ONCE per worker lifetime."""
    global _STATIC_HW_CACHE
    if _STATIC_HW_CACHE is not None:
        return _STATIC_HW_CACHE

    sys_name = platform.system()
    cpu_model = _detect_cpu_model()
    physical_cores = psutil.cpu_count(logical=False) or 1
    logical_threads = psutil.cpu_count(logical=True) or 1
    gpus = _detect_windows_gpus() if sys_name == "Windows" else _detect_linux_gpus()
    primary_gpu = gpus[0] if gpus else {
        "vendor": "None (CPU Mode)",
        "model": "No Dedicated GPU Detected",
        "vramMb": 0,
        "driverVersion": "N/A",
    }

    ort_providers: list[str] = ["CPUExecutionProvider"]
    try:
        import onnxruntime as ort

        ort_providers = [p for p in ort.get_available_providers() if p != "AzureExecutionProvider"]
    except Exception:
        pass

    backends: list[str] = ["cpu"]
    if "DmlExecutionProvider" in ort_providers:
        backends.append("directml")
    if "ROCMExecutionProvider" in ort_providers:
        backends.append("rocm")
    if "CUDAExecutionProvider" in ort_providers:
        backends.append("cuda")
    if primary_gpu["vendor"] == "AMD" and sys_name == "Windows" and "directml" not in backends:
        backends.append("vulkan-candidate")

    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            if getattr(torch.version, "hip", None):
                if "rocm" not in backends:
                    backends.append("rocm")
            elif "cuda" not in backends:
                backends.append("cuda")
    except Exception:
        pass

    piper_available = False
    try:
        import piper  # noqa: F401

        piper_available = True
    except Exception:
        pass

    _STATIC_HW_CACHE = {
        "os": {
            "platform": sys_name,
            "release": platform.release(),
            "version": platform.version(),
            "arch": platform.machine(),
        },
        "cpu": {
            "model": cpu_model,
            "physicalCores": physical_cores,
            "logicalThreads": logical_threads,
        },
        "gpu": primary_gpu,
        "allGpus": gpus,
        "acceleration": {
            "supportedBackends": backends,
            "onnxProviders": ort_providers,
            "cudaAvailable": "cuda" in backends,
            "rocmAvailable": "rocm" in backends,
            "directmlAvailable": "directml" in backends,
        },
        "piperAvailable": piper_available,
    }
    return _STATIC_HW_CACHE


def detect_hardware_and_runtimes(force_refresh: bool = False) -> dict[str, Any]:
    """Produce a comprehensive, fast, cached hardware and local AI runtime compatibility report."""
    global _REPORT_CACHE, _REPORT_CACHE_TS
    now = time.monotonic()
    with _CACHE_LOCK:
        if not force_refresh and _REPORT_CACHE is not None and (now - _REPORT_CACHE_TS) < _REPORT_TTL_SECONDS:
            return _REPORT_CACHE

        static_hw = _get_static_hardware_info()
        vm = psutil.virtual_memory()
        total_ram_mb = round(vm.total / (1024 * 1024))
        avail_ram_mb = round(vm.available / (1024 * 1024))

        disk = psutil.disk_usage(str(REPO_ROOT))
        free_disk_gb = round(disk.free / (1024**3), 2)
        total_disk_gb = round(disk.total / (1024**3), 2)

        ffmpeg_path = resolve_ffmpeg_path()
        blender_env = os.environ.get("BLENDER_PATH")
        blender_path = blender_env if (blender_env and Path(blender_env).is_file()) else shutil.which("blender")
        rhubarb_path = shutil.which("rhubarb")

        ollama_url = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
        ollama_online, ollama_data = probe_http_json(f"{ollama_url}/api/tags")
        ollama_models = (
            [m.get("name") for m in (ollama_data or {}).get("models", []) if m.get("name")] if ollama_online else []
        )

        comfy_url = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
        comfy_online, comfy_stats = probe_http_json(f"{comfy_url}/system_stats")

        primary_gpu = static_hw["gpu"]
        logical_threads = int(static_hw["cpu"]["logicalThreads"])
        vram_mb = int(primary_gpu.get("vramMb") or 0)

        if vram_mb >= 8192 and total_ram_mb >= 16000:
            recommended_profile = "quality"
            execution_mode = f"gpu-{primary_gpu['vendor'].lower()}"
        elif (vram_mb >= 3500 and total_ram_mb >= 8000) or (logical_threads >= 6 and total_ram_mb >= 8000):
            recommended_profile = "balanced"
            execution_mode = "hybrid-low-vram" if vram_mb >= 3500 else "cpu-multithread"
        else:
            recommended_profile = "low-resource"
            execution_mode = "cpu-sequential"

        warnings: list[str] = []
        if primary_gpu["vendor"] == "AMD" and 0 < vram_mb <= 4096:
            warnings.append(
                "AMD GPU with <=4 GB VRAM detected: CUDA is unavailable. Use DirectML/CPU workflows; "
                "heavy unquantized video diffusion models are gated to prevent VRAM crashes."
            )
        elif vram_mb == 0:
            warnings.append(
                "No dedicated GPU detected: Running in pure CPU adaptive mode. Procedural 2D Cartoon, "
                "Explainer, Talking Avatar, and 2.5D Image-to-Video engines remain 100% operational."
            )
        if total_ram_mb < 6000:
            warnings.append(
                f"Limited System RAM ({total_ram_mb} MB): Sequential single-scene streaming to FFmpeg is enforced."
            )

        report = {
            "os": static_hw["os"],
            "cpu": static_hw["cpu"],
            "memory": {
                "totalMb": total_ram_mb,
                "availableMb": avail_ram_mb,
                "usedPercent": vm.percent,
            },
            "gpu": primary_gpu,
            "allGpus": static_hw["allGpus"],
            "storage": {
                "totalGb": total_disk_gb,
                "freeGb": free_disk_gb,
                "workspacePath": str(REPO_ROOT),
            },
            "acceleration": static_hw["acceleration"],
            "runtimes": {
                "ffmpeg": {"available": bool(ffmpeg_path), "path": ffmpeg_path},
                "piperEspeakTts": {"available": static_hw["piperAvailable"]},
                "ollama": {"available": ollama_online, "endpoint": ollama_url, "models": ollama_models},
                "comfyui": {"available": comfy_online, "endpoint": comfy_url, "stats": comfy_stats},
                "blender": {"available": bool(blender_path), "path": blender_path},
                "rhubarbLipSync": {"available": bool(rhubarb_path), "path": rhubarb_path},
            },
            "adaptiveProfile": {
                "recommendedProfile": recommended_profile,
                "executionMode": execution_mode,
                "sequentialSceneRendering": True,
                "maxSafeDiffusionResolution": "512x512" if vram_mb >= 3800 else "unavailable",
            },
            "warnings": warnings,
        }
        _REPORT_CACHE = report
        _REPORT_CACHE_TS = now
        return report
