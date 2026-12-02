from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import urlparse

import requests

ALLOWED_UPDATE_HOSTS = frozenset({
    "github.com",
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})


def _validate_https_host(url: str, *, label: str, allowed_hosts: frozenset[str] | None = ALLOWED_UPDATE_HOSTS) -> None:
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError(f"{label} must use HTTPS")
    if allowed_hosts is not None:
        host = parsed.hostname.lower()
        if host not in allowed_hosts and not any(host.endswith(f".{allowed}") for allowed in allowed_hosts):
            raise ValueError(f"{label} host '{host}' is not in the trusted update hosts allowlist")


@dataclass(frozen=True)
class UpdateManifest:
    version: str
    url: str
    sha256: str | None = None
    notes: str | None = None


def _parse_version(version: str) -> tuple[int, ...]:
    """Parse a semantic-ish version into a tuple for comparison.

    Accepts things like "1.2.3" or "v1.2.3". Non-numeric parts are ignored.
    """
    v = (version or "").strip()
    if v.lower().startswith("v"):
        v = v[1:]

    parts: list[int] = []
    for part in v.split("."):
        num = "".join(ch for ch in part if ch.isdigit())
        if num == "":
            parts.append(0)
        else:
            try:
                parts.append(int(num))
            except Exception:
                parts.append(0)
    return tuple(parts) if parts else (0,)


def is_newer_version(current: str, candidate: str) -> bool:
    cur = _parse_version(current)
    cand = _parse_version(candidate)

    # Normalize lengths
    max_len = max(len(cur), len(cand))
    cur += (0,) * (max_len - len(cur))
    cand += (0,) * (max_len - len(cand))

    return cand > cur


def fetch_update_manifest(
    url: str,
    timeout: float = 10.0,
    allowed_hosts: frozenset[str] | None = ALLOWED_UPDATE_HOSTS,
) -> UpdateManifest:
    # Enforce HTTPS + trusted host allowlist to prevent untrusted manifest injection
    _validate_https_host(url, label="Update manifest URL", allowed_hosts=allowed_hosts)

    r = requests.get(url, timeout=timeout, verify=True)
    r.raise_for_status()
    _validate_https_host(str(r.url), label="Update manifest redirect URL", allowed_hosts=allowed_hosts)
    data = r.json()

    version = str(data.get("version", "")).strip()
    download_url = str(data.get("url", "")).strip()
    sha256 = data.get("sha256")
    notes = data.get("notes")

    # Require all critical fields including SHA256 for security
    if not version or not download_url:
        raise ValueError("Update manifest must include 'version' and 'url'")

    # Make SHA256 mandatory to prevent serving compromised installers
    if not sha256:
        raise ValueError("Update manifest must include 'sha256' for security verification")

    sha256_s = str(sha256).strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", sha256_s):
        raise ValueError("Update manifest 'sha256' must be a 64-character hexadecimal digest")
    _validate_https_host(download_url, label="Update download URL", allowed_hosts=allowed_hosts)

    notes_s = str(notes) if notes is not None else None
    return UpdateManifest(version=version, url=download_url, sha256=sha256_s, notes=notes_s)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download_verified_update(
    manifest: UpdateManifest,
    filename_hint: str,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> str:
    """Download and verify an installer, removing every untrusted partial file."""
    path = ""
    try:
        path = download_to_temp(
            manifest.url,
            filename_hint,
            progress_cb=progress_cb,
        )
        actual = sha256_file(path)
        if actual.lower() != str(manifest.sha256 or "").lower():
            raise RuntimeError("Downloaded update failed SHA256 verification")
        return path
    except Exception:
        if path:
            try:
                os.remove(path)
            except OSError:
                pass
        raise


def download_to_temp(
    url: str,
    filename_hint: str,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    timeout: float = 120.0,  # Increased from 20s to 120s for large installers on slow connections
) -> str:
    """Download to %TEMP% and return the file path."""
    # Enforce HTTPS for download URL security
    if not url.startswith('https://'):
        raise ValueError("Download URL must use HTTPS")

    safe_name = "".join(ch for ch in filename_hint if ch.isalnum() or ch in ("-", "_", "."))
    if not safe_name.lower().endswith(".exe"):
        safe_name += ".exe"

    # Use an exclusive, per-download path. A deterministic file in the shared
    # temp folder could be stale, overwritten by another update, or replaced
    # between two concurrent app instances.
    file_descriptor, dest = tempfile.mkstemp(
        prefix="ultrabike-update-",
        suffix=f"-{safe_name}",
    )
    os.close(file_descriptor)

    max_download_bytes = 1024 * 1024 * 1024  # 1 GiB safety limit
    try:
        with requests.get(url, stream=True, timeout=timeout, verify=True) as r:
            r.raise_for_status()
            if not str(r.url).lower().startswith("https://"):
                raise ValueError("Update download redirected to a non-HTTPS URL")
            total = int(r.headers.get("Content-Length", "0") or "0")
            if total > max_download_bytes:
                raise ValueError("Update installer exceeds the 1 GiB safety limit")
            downloaded = 0
            with open(dest, "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 256):
                    if not chunk:
                        continue
                    downloaded += len(chunk)
                    if downloaded > max_download_bytes:
                        raise ValueError("Update installer exceeds the 1 GiB safety limit")
                    f.write(chunk)
                    if progress_cb:
                        try:
                            progress_cb(downloaded, total)
                        except Exception:
                            pass
    except Exception:
        try:
            if os.path.isfile(dest):
                os.remove(dest)
        except OSError:
            pass
        raise

    return dest


def run_installer(installer_path: str, silent: bool = True) -> None:
    import sys
    import os

    # Verify installer exists before attempting to run
    if not os.path.exists(installer_path):
        raise FileNotFoundError(f"Installer not found: {installer_path}")

    # Build command-line arguments for Inno Setup
    args = [installer_path]
    if silent:
        args += [
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NOCANCEL",
            "/SP-",
            "/NORESTART",
            "/CLOSEAPPLICATIONS",
            "/RESTARTAPPLICATIONS=no",
        ]

    # Use Windows-specific ShellExecute for proper UAC elevation handling
    # This keeps the process alive through the UAC dialog, preventing orphaning
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes

        # Join arguments for ShellExecuteW (skip first arg which is the exe path)
        params = " ".join(args[1:]) if len(args) > 1 else None

        shell_execute = ctypes.windll.shell32.ShellExecuteW
        shell_execute.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.c_int,
        ]
        # Must be pointer-sized unsigned/void_p on x64 so bit-31 handles are
        # never sign-extended negative and misclassified as <= 32.
        shell_execute.restype = ctypes.c_void_p

        result = shell_execute(
            None,           # hwnd - no parent window
            "open",         # lpOperation - installer manifest handles elevation
            installer_path, # lpFile - path to installer
            params,         # lpParameters - command-line args
            None,           # lpDirectory - use installer's directory
            1               # nShowCmd - SW_SHOWNORMAL (1)
        )
        result_code = int(result or 0)

        # ShellExecuteW returns a value > 32 on success, <= 32 on error
        if result_code <= 32:
            raise RuntimeError(f"Failed to launch installer (error code: {result_code})")
    else:
        # Fallback for non-Windows platforms (shouldn't happen for this app)
        subprocess.Popen(args, close_fds=True)


def build_manifest_dict(version: str, installer_url: str, sha256: str | None = None, notes: str | None = None) -> dict:
    d: dict = {"version": version, "url": installer_url}
    if sha256:
        d["sha256"] = sha256
    if notes is not None:
        d["notes"] = notes
    return d


def write_manifest(path: str, manifest: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
