# Minecraft Bedrock GDK Launcher (BETA)

macOS launcher for **Minecraft for Windows (Bedrock GDK)** built on WineForge, WineGDK, D3DMetal (GPTK), and DXMT.

You must own **Minecraft for Windows** on your Microsoft account to download and decrypt the game with `xodus-cli`.

## Features

- **CLI (`cli.py`) & Dark-Mode GUI (`gui.py`)** sharing the same settings, bottle, and versions
- **Graphics Backends:** D3DMetal (GPTK) and DXMT (`v0.80`)
- **Performance Defaults:**
  - `WINEWFUSYNC=1` userspace sync (toggleable, automatically restarts `wineserver`)
  - `ROSETTA_ADVERTISE_AVX=1` enabled for both D3DMetal and DXMT
  - `WINEDEBUG=-all,fixme+gdkc` when verbose logs are off (eliminates Wine log overhead while preserving Xbox sign-in device codes)
- **Custom Display Resolutions (`dist/bin/xres`):**
  - Lists valid CoreGraphics display modes via `xres --list`, prefers the highest refresh rate (e.g., 120 Hz ProMotion), and restores your original display mode on exit
- **Every-Launch DLL Verification:**
  - Automatically checks `bottle/drive_c/windows/system32` on every launch and clones `winemetal.dll` and `GameInput` redist files if missing
- **Automatic Game Update Notice:**
  - Checks for newer Minecraft Bedrock GDK releases on startup and lets you update directly from the CLI or GUI
- **Crash-Resumable 4-Step Installer & `.valid` Verification:**
  - Tracks every step (`download` → `extract` → `decrypt` → `validate`) in `version/<ver>/.install_state.json` and `version/<ver>/install.log`
  - Resumes from the last completed step (including HTTP `Range` resume) if interrupted or crashed
  - Writes `version/<ver>/.valid` once a version is downloaded, extracted, decrypted, and ready to play
- **Controller, Mouse & Keyboard, Online Realms / Servers, and In-Game Marketplace**

## Prerequisites

- macOS (Apple Silicon recommended)
- Python 3 (official python.org installer recommended for Tkinter GUI support)
- Python dependencies:

```bash
pip install -r requirements.txt
```

## Installation

1. Download the runtime bundle (`dist/`, `d3dmetal/`, `dxmt/`) from [Releases](https://github.com/amha0270/Minecraft-Bedrock-GDK-Launcher/releases) and unzip it.
2. Remove macOS quarantine attributes on the launcher folder:
   ```bash
   xattr -dr com.apple.quarantine <Launcher Folder>
   ```
3. *(Optional)* Copy the latest source files from this repository into the launcher folder, and build `xres` into `dist/bin/xres`:
   ```bash
   clang -O2 -framework CoreGraphics -framework CoreFoundation xres.c -o dist/bin/xres
   ```

## Usage

- **GUI Launcher:**
  ```bash
  python3 gui.py
  ```
- **CLI Launcher:**
  ```bash
  python3 cli.py
  ```

## Project Files

- `cli.py` — Terminal interactive launcher
- `gui.py` — Tkinter graphical launcher
- `utls.py` — Shared Wine env builder, DLL verification, update checker, resolution helpers, and stateful 4-step installer
- `setting.py` — `settings.txt` persistence
- `xres.c` — Native macOS CoreGraphics resolution switcher (compile to `dist/bin/xres`)
