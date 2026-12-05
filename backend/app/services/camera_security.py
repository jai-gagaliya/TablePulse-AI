"""Camera stream URL SSRF & local file path security validation."""

from __future__ import annotations

import ipaddress
import socket
from pathlib import Path
from urllib.parse import urlparse

from fastapi import HTTPException, status

from ..config import DATA_DIR

ALLOWED_NETWORK_SCHEMES = {"rtsp", "rtsps", "http", "https"}
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
FORBIDDEN_METADATA_HOSTS = {"metadata.google.internal", "metadata", "169.254.169.254"}
ALLOWED_VIDEO_BASE = (DATA_DIR / "test_videos").resolve()


def _is_forbidden_metadata_or_link_local(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified


def validate_camera_stream_url(source_type: str, stream_url: str, app_env: str = "development") -> str:
    """Validate camera URLs against SSRF, cloud metadata access, and arbitrary local file reads."""
    cleaned = (stream_url or "").strip()
    if not cleaned or any(ch in cleaned for ch in ("\r", "\n", "\x00")):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Camera stream URL is invalid or contains disallowed control characters.",
        )

    st = (source_type or "").lower()
    if st == "demo":
        if not cleaned.startswith("demo://"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Demo cameras must use a demo:// simulated stream identifier.",
            )
        return cleaned

    if st == "video_file":
        if "://" in cleaned or cleaned.startswith("file:"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Local video_file sources must specify a file path, not a URI scheme.",
            )
        if ".." in Path(cleaned).parts:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Path traversal segments ('..') are not allowed in video_file paths.",
            )
        resolved = Path(cleaned).expanduser().resolve()
        if resolved.suffix.lower() not in ALLOWED_VIDEO_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"video_file must point to a valid video extension ({sorted(ALLOWED_VIDEO_EXTENSIONS)}).",
            )
        # In production, restrict video_file sources strictly to data/test_videos/
        if app_env.lower() == "production":
            try:
                resolved.relative_to(ALLOWED_VIDEO_BASE)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="In production, video_file paths must reside inside data/test_videos/.",
                ) from exc
        return cleaned

    # Live network stream ("rtsp")
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_NETWORK_SCHEMES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported stream protocol '{scheme}'. Allowed: {sorted(ALLOWED_NETWORK_SCHEMES)}.",
        )
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Camera stream URL must specify a valid hostname or IP address.",
        )
    if host in FORBIDDEN_METADATA_HOSTS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Access to cloud instance metadata endpoints is strictly prohibited.",
        )

    is_http = scheme in {"http", "https"}
    is_prod = app_env.lower() == "production"

    # Parse literal IP or resolve hostname cleanly
    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (554 if scheme.startswith("rtsp") else 80))
            for info in infos:
                addr_str = info[4][0].split("%")[0]
                ips.append(ipaddress.ip_address(addr_str))
        except OSError:
            # Unresolvable DNS name allowed cleanly at registration unless it explicitly names localhost
            if host in {"localhost", "localhost.localdomain"} and (is_http or is_prod):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Loopback camera targets are disabled for HTTP streams and in production.",
                )
            return cleaned

    for raw_ip in ips:
        # Unwrap IPv4-mapped IPv6 (e.g., ::ffff:127.0.0.1 or ::ffff:169.254.169.254)
        ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address = raw_ip
        while isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        if _is_forbidden_metadata_or_link_local(ip_obj):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Link-local, metadata, multicast, and unspecified IP addresses are forbidden.",
            )
        if ip_obj.is_loopback and (is_http or is_prod):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Loopback camera addresses (127.0.0.1 / ::1) are forbidden on HTTP/HTTPS or in production.",
            )
        if is_http and ip_obj.is_private and is_prod:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="HTTP/HTTPS camera streams cannot target private internal network addresses in production.",
            )

    return cleaned
