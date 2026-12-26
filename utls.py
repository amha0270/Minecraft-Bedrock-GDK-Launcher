import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import requests

BASE_DIR = Path(__file__).resolve().parent
XRES_BIN = str(BASE_DIR / "dist" / "bin" / "xres")

VALID_MARKER_NAME = ".valid"
LEGACY_VALID_MARKER_NAME = ".vaild"
INSTALL_STATE_NAME = ".install_state.json"
INSTALL_LOG_NAME = "install.log"

GAME_INPUT_FILES_DEFAULT = [
    "GameInputBridge.dll",
    "GameInputRawInputProxy.exe",
    "GameInputRedist.dll",
    "GameInputRedistService.exe",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def version_sort_key(ver: str) -> tuple:
    parts = re.split(r"(\d+)", str(ver))
    return tuple(int(p) if p.isdigit() else p.lower() for p in parts)


# ---------------------------------------------------------------------------
# Display Resolution Helpers (dist/bin/xres)
# ---------------------------------------------------------------------------


def GET_DISPLAY_MODE():
    try:
        result = subprocess.run(
            [XRES_BIN], capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            parts = result.stdout.split()
            if len(parts) == 4:
                return tuple(int(p) for p in parts)
    except Exception:
        pass
    return None


def SET_DISPLAY_MODE(WIDTH: int, HEIGHT: int, PIXEL_WIDTH=None, PIXEL_HEIGHT=None):
    args = [XRES_BIN, str(WIDTH), str(HEIGHT)]
    if PIXEL_WIDTH is not None and PIXEL_HEIGHT is not None:
        args.extend([str(PIXEL_WIDTH), str(PIXEL_HEIGHT)])
    try:
        return (
            subprocess.run(args, capture_output=True, text=True, timeout=10).returncode
            == 0
        )
    except Exception:
        return False


def LIST_DISPLAY_MODES(low_res_only: bool = False) -> list[dict]:
    """Query supported display modes from dist/bin/xres --list."""
    modes: list[dict] = []
    try:
        result = subprocess.run(
            [XRES_BIN, "--list"], capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return modes
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) < 5:
                continue
            w, h, pw, ph = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
            hz = float(parts[4])
            is_hidpi = pw != w or ph != h
            if low_res_only and is_hidpi:
                continue
            spec = f"{w}x{h}" if not is_hidpi else f"{w}x{h}@{pw}x{ph}"
            hz_str = f"{hz:.0f}Hz" if hz > 0 else ""
            if is_hidpi:
                label = f"{w}x{h} (HiDPI {pw}x{ph}" + (f" • {hz_str}" if hz_str else "") + ")"
            else:
                label = f"{w}x{h} (1x" + (f" • {hz_str}" if hz_str else "") + ")"
            modes.append(
                {
                    "w": w,
                    "h": h,
                    "pw": pw,
                    "ph": ph,
                    "hz": hz,
                    "hidpi": is_hidpi,
                    "spec": spec,
                    "label": label,
                }
            )
    except Exception:
        pass
    return modes


def parse_resolution_spec(spec: Optional[str]) -> Optional[tuple[int, int, int, int]]:
    """
    Parse a stored DISPLAY_RESOLUTION string:
      - 'native' / '' / None -> None (do not change display mode)
      - '1920x1200' -> (1920, 1200, 1920, 1200)
      - '1512x982@3024x1964' -> (1512, 982, 3024, 1964)
    """
    if not spec:
        return None
    s = str(spec).strip().lower()
    if not s or s in ("native", "default", "none", "auto"):
        return None
    if "@" in s:
        logical, physical = s.split("@", 1)
        m1 = re.fullmatch(r"(\d+)x(\d+)", logical.strip())
        m2 = re.fullmatch(r"(\d+)x(\d+)", physical.strip())
        if m1 and m2:
            return int(m1.group(1)), int(m1.group(2)), int(m2.group(1)), int(m2.group(2))
        return None
    m = re.fullmatch(r"(\d+)x(\d+)", s)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        return w, h, w, h
    return None


# ---------------------------------------------------------------------------
# Wine Bottle DLL Auto-Check & Performance Environment
# ---------------------------------------------------------------------------


def ensure_bottle_dlls(
    wineprefix: str,
    game_input_dir: str,
    dxmt_runtime_dir: str,
    dist_dir: Optional[str] = None,
    game_input_files: Optional[list[str]] = None,
) -> dict:
    """
    Verify on every launch that GameInput redist files and winemetal.dll
    are cloned into <WINEPREFIX>/drive_c/windows/system32.
    Copies any missing files automatically.
    """
    gi_list = game_input_files or GAME_INPUT_FILES_DEFAULT
    sys32 = os.path.join(wineprefix, "drive_c", "windows", "system32")
    os.makedirs(sys32, exist_ok=True)

    copied: list[str] = []
    already_present: list[str] = []
    missing_sources: list[str] = []

    # 1. Check GameInput files
    for name in gi_list:
        dst = os.path.join(sys32, name)
        if os.path.isfile(dst) and os.path.getsize(dst) > 0:
            already_present.append(name)
            continue
        src = os.path.join(game_input_dir, name)
        if os.path.isfile(src):
            shutil.copy2(src, dst)
            copied.append(name)
        else:
            missing_sources.append(name)

    # 2. Check winemetal.dll (required by DXMT dxgi/d3d11)
    wm_name = "winemetal.dll"
    wm_dst = os.path.join(sys32, wm_name)
    if os.path.isfile(wm_dst) and os.path.getsize(wm_dst) > 0:
        already_present.append(wm_name)
    else:
        candidates = [
            os.path.join(dxmt_runtime_dir, "x86_64-windows", wm_name),
        ]
        if dist_dir:
            candidates.append(
                os.path.join(dist_dir, "lib", "wine", "x86_64-windows", wm_name)
            )
        wm_src = next((p for p in candidates if os.path.isfile(p)), None)
        if wm_src:
            shutil.copy2(wm_src, wm_dst)
            copied.append(wm_name)
        else:
            missing_sources.append(wm_name)

    gi_ok = all(os.path.isfile(os.path.join(sys32, f)) for f in gi_list)
    wm_ok = os.path.isfile(wm_dst)

    return {
        "copied": copied,
        "already_present": already_present,
        "missing_sources": missing_sources,
        "gameinput_ok": gi_ok,
        "winemetal_ok": wm_ok,
    }


def build_wine_env(
    settings: dict,
    wineprefix: str,
    d3dmetal_runtime_dir: str,
    dxmt_runtime_dir: str,
    wineserver_bin: Optional[str] = None,
) -> dict[str, str]:
    """Build performance-tuned Wine environment shared by cli.py and gui.py."""
    backend = str(settings.get("GRAPHICS_BACKEND", "d3dmetal")).lower()
    high_res = str(settings.get("WINEMAC_RETINA_MODE", "0"))
    mtl_hud = str(settings.get("MTL_HUD_ENABLED", "0"))
    enable_log = str(settings.get("ENABLE_LOG", "0"))
    wfusync = str(settings.get("WINEWFUSYNC", "1"))
    rosetta_avx = str(settings.get("ROSETTA_ADVERTISE_AVX", "1"))

    env = os.environ.copy()
    common = {
        "WINEMAC_RETINA_MODE": high_res,
        "WINEMAC_MOUSELOOK": "Minecraft.Windows.exe",
        "MTL_HUD_ENABLED": mtl_hud,
        "WINEPREFIX": wineprefix,
        "GRAPHICS_BACKEND": backend,
        "WINEWFUSYNC": wfusync,
        "ROSETTA_ADVERTISE_AVX": rosetta_avx,
    }
    if wineserver_bin:
        common["WINESERVER"] = wineserver_bin

    # Silence heavy Wine fixme/err log spam unless verbose logging is enabled,
    # while keeping gdkc FIXME output so the Xbox sign-in device code still prints.
    if enable_log != "1":
        common["WINEDEBUG"] = "-all,fixme+gdkc"
    else:
        env.pop("WINEDEBUG", None)

    env.update(common)

    if backend == "d3dmetal":
        env.update(
            {
                "D3DMETAL_RUNTIME_DIR": d3dmetal_runtime_dir,
                "D3DMETAL_UPSCALER_PROFILE": "amd",
                "D3DM_VENDOR_ID": "4098",
                "D3DM_DEVICE_ID": "29631",
                "D3DM_DEVICE_DESCRIPTION": "AMD Radeon RX 6800 XT",
                "WINEDLLOVERRIDES": (
                    "dxgi,d3d10,d3d10core,d3d11,d3d12=n,b;"
                    "cryptbase=n,b;vrclient=;vrclient_x64=;"
                    "openvr_api=;wineopenxr=;amd_ags_x64="
                ),
            }
        )
    elif backend == "dxmt":
        env.update(
            {
                "DXMT_RUNTIME_DIR": dxmt_runtime_dir,
                "WINEDLLPATH": dxmt_runtime_dir,
                "WINEDLLOVERRIDES": "dxgi,d3d10,d3d10core,d3d11,d3d12,winemetal=b",
            }
        )
    return env


# ---------------------------------------------------------------------------
# Version Catalog, Update Check & Validation
# ---------------------------------------------------------------------------


def get_versions_list(URL: str, timeout: int = 15):
    try:
        response = requests.get(URL, timeout=timeout)
        if response.status_code == 200:
            return response.json()
    except Exception:
        pass
    return -1


def sort_versions_numbers(DATA: dict, GAME: str):
    try:
        return sorted(list(DATA[GAME].keys()), key=version_sort_key)
    except Exception:
        return -2


def get_version_url(URL: str, VERSION: str, GAME: str, catalog: Optional[dict] = None):
    try:
        data = catalog if isinstance(catalog, dict) else get_versions_list(URL)
        if isinstance(data, dict):
            return data[GAME][VERSION][0]
    except Exception:
        pass
    return -3


def read_install_state(version_dir: str) -> Optional[dict]:
    state_path = os.path.join(version_dir, INSTALL_STATE_NAME)
    if not os.path.isfile(state_path):
        return None
    try:
        with open(state_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def write_install_state(version_dir: str, state: dict) -> None:
    os.makedirs(version_dir, exist_ok=True)
    state["updated_at"] = _utc_now()
    state_path = os.path.join(version_dir, INSTALL_STATE_NAME)
    tmp_path = state_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp_path, state_path)


def append_install_log(version_dir: str, message: str) -> None:
    os.makedirs(version_dir, exist_ok=True)
    log_path = os.path.join(version_dir, INSTALL_LOG_NAME)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"[{_utc_now()}] {message}\n")


def is_version_valid(version_dir: str) -> bool:
    """Return True if version has .valid (or .vaild) marker AND Minecraft.Windows.exe."""
    exe = os.path.join(version_dir, "Minecraft.Windows.exe")
    if not os.path.isfile(exe):
        return False
    return os.path.isfile(
        os.path.join(version_dir, VALID_MARKER_NAME)
    ) or os.path.isfile(os.path.join(version_dir, LEGACY_VALID_MARKER_NAME))


def get_version_status(version_dir: str) -> dict:
    """
    Inspect a version directory and return structured status:
      status: 'valid' | 'legacy_ready' | 'incomplete' | 'missing_exe'
    """
    exe_ok = os.path.isfile(os.path.join(version_dir, "Minecraft.Windows.exe"))
    cfg_ok = os.path.isfile(os.path.join(version_dir, "MicrosoftGame.config"))
    has_marker = os.path.isfile(
        os.path.join(version_dir, VALID_MARKER_NAME)
    ) or os.path.isfile(os.path.join(version_dir, LEGACY_VALID_MARKER_NAME))
    state = read_install_state(version_dir)

    if has_marker and exe_ok:
        return {
            "status": "valid",
            "ready": True,
            "label": "valid",
            "state": state,
        }

    if state and state.get("status") in ("in_progress", "failed", "cancelled"):
        step = state.get("failed_step") or state.get("step") or "unknown"
        err = state.get("error") or ""
        return {
            "status": "incomplete",
            "ready": False,
            "label": f"incomplete ({state.get('status')} at {step})",
            "step": step,
            "error": err,
            "state": state,
        }

    if exe_ok and cfg_ok:
        return {
            "status": "legacy_ready",
            "ready": True,
            "label": "ready (unmarked)",
            "state": state,
        }

    return {
        "status": "missing_exe",
        "ready": False,
        "label": "missing exe",
        "state": state,
    }


def check_versions(VERSIONS_DIR: str, ready_only: bool = False):
    if Path(VERSIONS_DIR).is_dir():
        versions_dir = Path(VERSIONS_DIR)
        dirs = [v.name for v in versions_dir.iterdir() if v.is_dir()]
        if ready_only:
            dirs = [d for d in dirs if get_version_status(os.path.join(VERSIONS_DIR, d))["ready"]]
        return sorted(dirs, key=version_sort_key)
    return None


def check_for_game_update(
    versions_url: str,
    versions_dir: str,
    selected_version: Optional[str] = None,
    channel: str = "release",
    catalog: Optional[dict] = None,
    timeout: int = 8,
) -> Optional[dict]:
    """
    Check remote GDK version catalog for a newer game release.
    Returns dict with update_available, latest_version, current_version, latest_url, catalog.
    Returns None if offline or fetch failed.
    """
    data = catalog if isinstance(catalog, dict) else get_versions_list(versions_url, timeout=timeout)
    if not isinstance(data, dict) or channel not in data or not isinstance(data[channel], dict):
        return None
    remote_versions = sorted(data[channel].keys(), key=version_sort_key)
    if not remote_versions:
        return None
    latest = remote_versions[-1]
    latest_urls = data[channel].get(latest, [])
    latest_url = latest_urls[0] if latest_urls else ""

    installed_ready = check_versions(versions_dir, ready_only=True) or []
    newest_installed = installed_ready[-1] if installed_ready else None

    compare_base = newest_installed or selected_version
    if compare_base:
        update_available = version_sort_key(latest) > version_sort_key(compare_base)
    else:
        update_available = True

    return {
        "update_available": update_available,
        "latest_version": latest,
        "latest_url": latest_url,
        "current_version": selected_version or newest_installed or "",
        "newest_installed": newest_installed or "",
        "channel": channel,
        "catalog": data,
    }


# ---------------------------------------------------------------------------
# Auth Helpers (xodus-cli)
# ---------------------------------------------------------------------------


def check_login(XODUS_CLI_COMMAND: str):
    process = subprocess.run(
        [XODUS_CLI_COMMAND, "status"], capture_output=True, text=True
    )
    return process.stdout


def login(XODUS_CLI_COMMAND: str):
    process = subprocess.run(
        [XODUS_CLI_COMMAND, "login"], capture_output=True, text=True
    )
    if "Didn't log in" in process.stdout or "failed to login" in process.stdout:
        return "login failed, try again"
    return "login"


def logout(XODUS_CLI_COMMAND: str):
    process = subprocess.run(
        [XODUS_CLI_COMMAND, "logout"], capture_output=True, text=True
    )
    return process.stdout


# ---------------------------------------------------------------------------
# Stateful, Crash-Resumable Download / Extract / Decrypt / Validate Pipeline
# ---------------------------------------------------------------------------


def download(XODUS_CLI_COMMAND: str, URL: str, LOC: str):
    process = subprocess.Popen(
        [XODUS_CLI_COMMAND, "streaming", URL, LOC, "--market", "neutral", "--numbers"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    for line in process.stdout:
        line = line.strip()
        if line:
            print(f"\r{line}", end="")
    process.wait()


def extract(XODUS_CLI_COMMAND: str, MSIXVC_FILE_PATH: str, PUT_FOLDER: str):
    try:
        process = subprocess.run(
            [XODUS_CLI_COMMAND, "extract", MSIXVC_FILE_PATH, PUT_FOLDER],
            capture_output=True,
            text=True,
        )
        return "Game extracted" if process.returncode == 0 else "fail to extract game"
    except Exception:
        return "fail to extract game"


def decrypt(XODUS_CLI_COMMAND: str, LOC: str):
    try:
        tmp_dir = os.path.join(LOC, "tmp")
        process = subprocess.run(
            [XODUS_CLI_COMMAND, "decrypt", LOC, tmp_dir],
            capture_output=True,
            text=True,
        )
        if process.returncode != 0:
            return "fail to decrypt game"
        dec_exe = os.path.join(tmp_dir, "Minecraft.Windows.exe")
        dst_exe = os.path.join(LOC, "Minecraft.Windows.exe")
        if os.path.isfile(dec_exe):
            shutil.move(dec_exe, dst_exe)
        if os.path.isdir(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)
        return "Game decrypted"
    except Exception:
        return "fail to decrypt game"


def _fmt_eta(seconds: float) -> str:
    if seconds <= 0 or seconds > 86400:
        return "--:--"
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def download_LFile(
    URL: str,
    FILE_NAME: str,
    resume: bool = True,
    on_progress: Optional[Callable[[int, int, float], None]] = None,
    cancel_event=None,
) -> tuple[int, int]:
    """
    Download a large file with HTTP Range resume support and a clean progress bar.
    Returns (downloaded_bytes, total_bytes).
    """
    existing_size = (
        os.path.getsize(FILE_NAME) if (resume and os.path.isfile(FILE_NAME)) else 0
    )
    headers = {"Range": f"bytes={existing_size}-"} if existing_size > 0 else {}

    with requests.get(URL, stream=True, headers=headers, timeout=30) as r:
        if r.status_code == 416 and existing_size > 0:
            # File already fully downloaded
            if on_progress:
                on_progress(existing_size, existing_size, 0.0)
            return existing_size, existing_size

        r.raise_for_status()

        if r.status_code == 206:
            content_range = r.headers.get("Content-Range", "")
            m = re.search(r"/(\d+)$", content_range)
            total = int(m.group(1)) if m else existing_size + int(r.headers.get("Content-Length", 0))
            mode = "ab"
            done = existing_size
        else:
            total = int(r.headers.get("Content-Length", 0))
            mode = "wb"
            done = 0

        start = time.time()
        session_bytes = 0
        last_print = 0.0

        with open(FILE_NAME, mode) as f:
            for chunk in r.iter_content(1024 * 1024):
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError("Download cancelled by user.")
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                session_bytes += len(chunk)
                now = time.time()
                elapsed = max(now - start, 0.001)
                rate = session_bytes / elapsed
                if now - last_print >= 0.12 or (total and done >= total):
                    last_print = now
                    if on_progress:
                        on_progress(done, total, rate)
                    else:
                        frac = (done / total) if total else 0.0
                        bar_w = 24
                        filled = int(bar_w * min(1.0, frac))
                        bar = "█" * filled + "░" * (bar_w - filled)
                        eta = _fmt_eta((total - done) / rate) if (total and rate > 0) else "--:--"
                        print(
                            f"\r  [{bar}] {frac * 100:5.1f}%  "
                            f"{done / 2**20:6.1f}/{total / 2**20:.1f} MiB  "
                            f"{rate / 2**20:5.1f} MiB/s  ETA {eta}  ",
                            end="",
                            file=sys.stderr,
                            flush=True,
                        )
    if not on_progress:
        print(file=sys.stderr)
    return done, total


def install_game_version(
    xodus_cli: str,
    version: str,
    url: str,
    versions_dir: str,
    delete_archive: bool = True,
    on_step: Optional[Callable[[int, int, str, str], None]] = None,
    on_progress: Optional[Callable[[int, int, float], None]] = None,
    on_log: Optional[Callable[[str, str], None]] = None,
    cancel_event=None,
) -> dict:
    """
    Full 4-step installer saved inside <versions_dir>/<version>/:
      1. download  -> downloads .msixvc into <version_dir>/<filename> (resumable)
      2. extract   -> xodus-cli extract
      3. decrypt   -> xodus-cli decrypt + move Minecraft.Windows.exe
      4. validate  -> verify files, optionally clean archive, write .valid marker

    Records every step in .install_state.json and install.log inside
    <versions_dir>/<version>/ so crashes show the exact failing step and
    re-running resumes from the last completed step.
    """
    dest_dir = os.path.join(versions_dir, version)
    os.makedirs(dest_dir, exist_ok=True)

    filename = url.split("/")[-1]
    archive_path = os.path.join(dest_dir, filename)
    valid_path = os.path.join(dest_dir, VALID_MARKER_NAME)
    tmp_dir = os.path.join(dest_dir, "tmp")

    prev = read_install_state(dest_dir) or {}
    completed_steps = set(prev.get("completed_steps", []))

    state = {
        "version": version,
        "url": url,
        "archive": filename,
        "status": "in_progress",
        "step": "init",
        "completed_steps": sorted(completed_steps),
        "started_at": prev.get("started_at") or _utc_now(),
        "failed_step": None,
        "error": None,
    }

    def _emit_log(msg: str, level: str = "info") -> None:
        append_install_log(dest_dir, f"[{level.upper()}] {msg}")
        if on_log:
            on_log(msg, level)

    def _set_step(step_num: int, step_key: str, label: str) -> None:
        state["step"] = step_key
        state["status"] = "in_progress"
        state["failed_step"] = None
        state["error"] = None
        write_install_state(dest_dir, state)
        _emit_log(f"Step {step_num}/4 ({step_key}): {label}", "info")
        if on_step:
            on_step(step_num, 4, step_key, label)

    def _mark_done(step_key: str) -> None:
        completed_steps.add(step_key)
        state["completed_steps"] = sorted(completed_steps)
        write_install_state(dest_dir, state)

    # Remove stale .valid marker while reinstalling
    if os.path.isfile(valid_path):
        try:
            os.remove(valid_path)
        except OSError:
            pass

    current_step = "init"
    try:
        # ---- Step 1: Download ----
        current_step = "download"
        need_download = (
            "download" not in completed_steps
            or (
                "extract" not in completed_steps
                and not os.path.isfile(archive_path)
            )
        )
        if need_download:
            _set_step(1, "download", f"Downloading {version} ({filename})...")
            done_bytes, total_bytes = download_LFile(
                url,
                archive_path,
                resume=True,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )
            state["downloaded_bytes"] = done_bytes
            state["total_bytes"] = total_bytes
            if total_bytes and done_bytes < total_bytes:
                raise RuntimeError(
                    f"Incomplete download: {done_bytes} / {total_bytes} bytes."
                )
            _mark_done("download")
            _emit_log(
                f"Download complete ({done_bytes / 2**20:.1f} MiB).", "ok"
            )
        else:
            _emit_log("Skipping download (already completed in previous run).", "info")
            if on_step:
                on_step(1, 4, "download", f"Download already completed for {version}")

        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Installation cancelled by user.")

        # ---- Step 2: Extract ----
        current_step = "extract"
        if "extract" not in completed_steps:
            if not os.path.isfile(archive_path):
                raise RuntimeError(f"Archive missing before extraction: {archive_path}")
            _set_step(2, "extract", f"Extracting {version} with xodus-cli...")
            ext = subprocess.run(
                [xodus_cli, "extract", archive_path, dest_dir],
                capture_output=True,
                text=True,
            )
            if ext.stdout.strip():
                _emit_log(f"[extract] {ext.stdout.strip()}", "game")
            if ext.stderr.strip():
                _emit_log(f"[extract] {ext.stderr.strip()}", "warn")
            if ext.returncode != 0:
                raise RuntimeError(
                    f"Extraction failed (exit code {ext.returncode}): "
                    f"{(ext.stderr or ext.stdout).strip()}"
                )
            _mark_done("extract")
            _emit_log("Extraction complete.", "ok")
        else:
            _emit_log("Skipping extract (already completed in previous run).", "info")
            if on_step:
                on_step(2, 4, "extract", f"Extraction already completed for {version}")

        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Installation cancelled by user.")

        # ---- Step 3: Decrypt ----
        current_step = "decrypt"
        if "decrypt" not in completed_steps:
            _set_step(3, "decrypt", f"Decrypting {version} with xodus-cli...")
            if os.path.isdir(tmp_dir):
                shutil.rmtree(tmp_dir, ignore_errors=True)
            dec = subprocess.run(
                [xodus_cli, "decrypt", dest_dir, tmp_dir],
                capture_output=True,
                text=True,
            )
            if dec.stdout.strip():
                _emit_log(f"[decrypt] {dec.stdout.strip()}", "game")
            if dec.stderr.strip():
                _emit_log(f"[decrypt] {dec.stderr.strip()}", "warn")
            if dec.returncode != 0:
                raise RuntimeError(
                    f"Decryption failed (exit code {dec.returncode}): "
                    f"{(dec.stderr or dec.stdout).strip()}"
                )
            decrypted_exe = os.path.join(tmp_dir, "Minecraft.Windows.exe")
            target_exe = os.path.join(dest_dir, "Minecraft.Windows.exe")
            if not os.path.isfile(decrypted_exe):
                raise RuntimeError(
                    "Decryption finished but tmp/Minecraft.Windows.exe was not produced."
                )
            shutil.move(decrypted_exe, target_exe)
            if os.path.isdir(tmp_dir):
                shutil.rmtree(tmp_dir, ignore_errors=True)
            _mark_done("decrypt")
            _emit_log("Decryption complete.", "ok")
        else:
            _emit_log("Skipping decrypt (already completed in previous run).", "info")
            if on_step:
                on_step(3, 4, "decrypt", f"Decryption already completed for {version}")

        # ---- Step 4: Validate & Write .valid ----
        current_step = "validate"
        _set_step(4, "validate", f"Validating {version} and writing {VALID_MARKER_NAME}...")
        exe_path = os.path.join(dest_dir, "Minecraft.Windows.exe")
        cfg_path = os.path.join(dest_dir, "MicrosoftGame.config")
        if not os.path.isfile(exe_path) or os.path.getsize(exe_path) == 0:
            raise RuntimeError("Validation failed: Minecraft.Windows.exe is missing or empty.")
        if not os.path.isfile(cfg_path):
            _emit_log("Warning: MicrosoftGame.config not found in version directory.", "warn")

        if delete_archive and os.path.isfile(archive_path):
            try:
                os.remove(archive_path)
                _emit_log(f"Cleaned up installer archive {filename}.", "info")
            except OSError as exc:
                _emit_log(f"Warning: could not remove {filename}: {exc}", "warn")

        _mark_done("validate")
        state["status"] = "complete"
        state["step"] = "complete"
        state["completed_at"] = _utc_now()
        state["exe_size"] = os.path.getsize(exe_path)
        write_install_state(dest_dir, state)

        valid_payload = {
            "version": version,
            "validated_at": state["completed_at"],
            "exe": "Minecraft.Windows.exe",
            "exe_size": state["exe_size"],
            "steps": state["completed_steps"],
        }
        with open(valid_path, "w", encoding="utf-8") as f:
            json.dump(valid_payload, f, indent=2)

        _emit_log(f"Version {version} validated and ready ({VALID_MARKER_NAME} written).", "ok")
        return state

    except InterruptedError as exc:
        state["status"] = "cancelled"
        state["failed_step"] = current_step
        state["error"] = str(exc)
        write_install_state(dest_dir, state)
        _emit_log(f"Cancelled during step '{current_step}': {exc}", "warn")
        raise
    except Exception as exc:
        state["status"] = "failed"
        state["failed_step"] = current_step
        state["error"] = str(exc)
        write_install_state(dest_dir, state)
        _emit_log(f"FAILED at step '{current_step}': {exc}", "err")
        raise
