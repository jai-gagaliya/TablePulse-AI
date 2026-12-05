"""Hardware, runtime dependency version, and process resource telemetry utilities."""

from __future__ import annotations

import os
import platform
import subprocess
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


def get_git_commit_sha() -> Optional[str]:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.0,
        ).strip()
        return out or None
    except Exception:
        return None


def collect_hardware_info() -> Dict[str, Any]:
    """Collect CPU, RAM, OS, and accelerator availability gracefully (None if unavailable)."""
    info: Dict[str, Any] = {
        "os": platform.platform(),
        "machine": platform.machine(),
        "python_version": platform.python_version(),
        "cpu_model": platform.processor() or None,
        "cpu_cores_logical": os.cpu_count(),
        "cpu_cores_physical": None,
        "ram_total_gb": None,
        "cuda_available": False,
        "mps_available": False,
        "gpu_name": None,
        "gpu_vram_gb": None,
        "package_versions": {},
    }

    try:
        import psutil

        info["cpu_cores_physical"] = psutil.cpu_count(logical=False)
        info["cpu_cores_logical"] = psutil.cpu_count(logical=True)
        info["ram_total_gb"] = round(psutil.virtual_memory().total / (1024.0**3), 2)
    except Exception:
        pass

    try:
        import cv2
        info["package_versions"]["opencv"] = cv2.__version__
    except Exception:
        pass

    try:
        import ultralytics
        info["package_versions"]["ultralytics"] = ultralytics.__version__
    except Exception:
        pass

    try:
        import torch

        info["package_versions"]["torch"] = torch.__version__
        info["cuda_available"] = bool(torch.cuda.is_available())
        info["mps_available"] = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
        if info["cuda_available"]:
            props = torch.cuda.get_device_properties(0)
            info["gpu_name"] = props.name
            info["gpu_vram_gb"] = round(props.total_memory / (1024.0**3), 2)
        elif info["mps_available"]:
            info["gpu_name"] = "Apple Silicon MPS"
    except Exception:
        pass

    info["git_commit"] = get_git_commit_sha()
    return info


@dataclass
class ProcessResourceTracker:
    """Tracks per-frame RSS memory (MB) and CPU utilization (%) cleanly via psutil."""

    ram_samples_mb: List[float] = field(default_factory=list)
    cpu_samples_pct: List[float] = field(default_factory=list)
    _proc: Any = field(default=None, init=False, repr=False)

    def start(self) -> None:
        try:
            import psutil

            self._proc = psutil.Process(os.getpid())
            # Prime psutil interval baseline cleanly
            self._proc.cpu_percent(interval=None)
            self.ram_samples_mb.append(self._proc.memory_info().rss / (1024.0 * 1024.0))
        except Exception:
            self._proc = None

    def sample(self) -> None:
        if self._proc is None:
            return
        try:
            rss_mb = self._proc.memory_info().rss / (1024.0 * 1024.0)
            cpu_pct = self._proc.cpu_percent(interval=None)
            self.ram_samples_mb.append(rss_mb)
            self.cpu_samples_pct.append(cpu_pct)
        except Exception:
            pass

    def summary(self) -> Dict[str, Optional[float]]:
        if not self.ram_samples_mb:
            return {
                "ram_avg_mb": None,
                "ram_peak_mb": None,
                "cpu_percent_mean": None,
                "gpu_vram_peak_mb": None,
            }
        vram_peak: Optional[float] = None
        try:
            import torch

            if torch.cuda.is_available():
                vram_peak = round(torch.cuda.max_memory_allocated() / (1024.0 * 1024.0), 2)
        except Exception:
            vram_peak = None

        return {
            "ram_avg_mb": round(sum(self.ram_samples_mb) / len(self.ram_samples_mb), 2),
            "ram_peak_mb": round(max(self.ram_samples_mb), 2),
            "cpu_percent_mean": round(sum(self.cpu_samples_pct) / len(self.cpu_samples_pct), 2)
            if self.cpu_samples_pct
            else None,
            "gpu_vram_peak_mb": vram_peak,
        }
