"""OpenCV stream capture, connectivity probing, and privacy-safe snapshot helpers."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np


@dataclass
class StreamProbeResult:
    connected: bool
    message: str
    width: int = 0
    height: int = 0
    fps: float = 0.0


def open_camera_capture(
    stream_url: str,
    source_type: str = "rtsp",
    open_timeout_ms: int = 5000,
    read_timeout_ms: int = 5000,
) -> cv2.VideoCapture:
    """
    Open an RTSP, HTTP MJPEG, or video-file stream with low-latency buffering
    and FFmpeg timeouts so dead streams fail cleanly without hanging.
    """
    is_network = source_type != "video_file" and (
        stream_url.startswith("rtsp://")
        or stream_url.startswith("rtsps://")
        or stream_url.startswith("http://")
        or stream_url.startswith("https://")
    )
    if is_network:
        os.environ.setdefault(
            "OPENCV_FFMPEG_CAPTURE_OPTIONS",
            f"rtsp_transport;tcp|stimeout;{open_timeout_ms * 1000}|rw_timeout;{read_timeout_ms * 1000}",
        )
        cap = cv2.VideoCapture(stream_url, cv2.CAP_FFMPEG)
    else:
        cap = cv2.VideoCapture(stream_url)

    try:
        if hasattr(cv2, "CAP_PROP_BUFFERSIZE"):
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if is_network and hasattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC"):
            cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, float(open_timeout_ms))
        if is_network and hasattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC"):
            cap.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, float(read_timeout_ms))
    except Exception:
        pass
    return cap


def _open_capture(stream_url: str) -> cv2.VideoCapture:
    source_type = "rtsp" if "://" in stream_url else "video_file"
    return open_camera_capture(stream_url, source_type=source_type)


def probe_camera_stream(stream_url: str) -> StreamProbeResult:
    """Test whether an RTSP stream or video file can be opened and decoded."""
    if not stream_url:
        return StreamProbeResult(connected=False, message="Stream URL is empty")
    if stream_url.startswith("demo://"):
        return StreamProbeResult(connected=False, message="Demo pseudo-URL cannot be probed as live RTSP")

    cap = _open_capture(stream_url)
    try:
        if not cap.isOpened():
            return StreamProbeResult(
                connected=False,
                message="Failed to open stream. Verify network reachability, RTSP path, and credentials.",
            )
        ok, frame = cap.read()
        if not ok or frame is None:
            return StreamProbeResult(
                connected=False,
                message="Stream opened but no video frame could be decoded.",
            )
        h, w = frame.shape[:2]
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        return StreamProbeResult(
            connected=True,
            message=f"Connected ({w}x{h})",
            width=w,
            height=h,
            fps=fps,
        )
    finally:
        cap.release()


def grab_snapshot_jpeg(stream_url: str, max_width: int = 1280) -> Optional[bytes]:
    """Capture a single frame in memory as JPEG bytes (never written to disk)."""
    cap = _open_capture(stream_url)
    try:
        if not cap.isOpened():
            return None
        ok, frame = cap.read()
        if not ok or frame is None:
            return None
        h, w = frame.shape[:2]
        if w > max_width and w > 0:
            scale = max_width / float(w)
            frame = cv2.resize(frame, (max_width, int(h * scale)), interpolation=cv2.INTER_AREA)
        ok_enc, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not ok_enc:
            return None
        return bytes(buf)
    finally:
        cap.release()


def decode_jpeg_bytes(data: bytes) -> Optional[np.ndarray]:
    arr = np.frombuffer(data, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)
