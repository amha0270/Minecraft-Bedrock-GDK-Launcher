#!/usr/local/bin/python3
"""
MCPE Launcher GUI (macOS — WineGDK + WineForge D3DMetal / DXMT)

Graphical front-end matching and extending cli.py, sharing settings.txt,
Wine bottle, downloaded versions, and xodus-cli authentication.
"""

from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Callable, Optional

import requests
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from setting import GET_DIR_PATH, READ_SETTINGS, SET_SETTING
from utls import (
    GET_DISPLAY_MODE,
    INSTALL_LOG_NAME,
    INSTALL_STATE_NAME,
    LIST_DISPLAY_MODES,
    SET_DISPLAY_MODE,
    VALID_MARKER_NAME,
    build_wine_env,
    check_for_game_update,
    check_login,
    check_versions,
    ensure_bottle_dlls,
    get_version_status,
    install_game_version,
    parse_resolution_spec,
    read_install_state,
    version_sort_key,
)

# ---------------------------------------------------------------------------
# Paths & Constants (mirrors cli.py)
# ---------------------------------------------------------------------------

DIR_PATH = GET_DIR_PATH()
HOME_DIR = os.environ.get("HOME", str(Path.home()))
DIST_DIR = os.path.join(DIR_PATH, "dist")
BIN_DIR = os.path.join(DIST_DIR, "bin")
WINEPREFIX = os.path.join(DIR_PATH, "bottle")
VERSIONS_DIR = os.path.join(DIR_PATH, "version")
GAME_INPUT_FILES = os.path.join(DIST_DIR, "x64")
MCPE_GDK_DIR = os.path.join(HOME_DIR, ".mcpe-gdk")
DXMT_RUNTIME_DIR = os.path.join(DIR_PATH, "dxmt", "v0.80")
D3DMETAL_RUNTIME_DIR = os.path.join(DIR_PATH, "d3dmetal", "gptk")
REFRESH_TOKEN_PATH = os.path.join(MCPE_GDK_DIR, "RefreshToken.json")
GAME_VERSIONS_URL = (
    "https://raw.githubusercontent.com/MinecraftBedrockArchiver/GdkLinks/master/urls.json"
)
GAME_INPUT_FILES_NAME = [
    "GameInputBridge.dll",
    "GameInputRawInputProxy.exe",
    "GameInputRedist.dll",
    "GameInputRedistService.exe",
]

XODUS_CLI = os.path.join(BIN_DIR, "xodus-cli")
WINE_BIN = os.path.join(BIN_DIR, "wine")
WINEBOOT_BIN = os.path.join(BIN_DIR, "wineboot")
WINESERVER_BIN = os.path.join(BIN_DIR, "wineserver")
LOGS_DIR = os.path.join(DIR_PATH, "logs")
LAST_GAME_LOG_PATH = os.path.join(LOGS_DIR, "last_game.log")

DEFAULT_SETTINGS = {
    "GRAPHICS_BACKEND": "d3dmetal",
    "WINEMAC_RETINA_MODE": "0",
    "DISPLAY_RESOLUTION": "1920x1200",
    "MTL_HUD_ENABLED": "0",
    "ENABLE_LOG": "0",
    "WINEWFUSYNC": "1",
    "ROSETTA_ADVERTISE_AVX": "1",
}

# ---------------------------------------------------------------------------
# Theme Palette
# ---------------------------------------------------------------------------

COLORS = {
    "sidebar": "#0F1115",
    "bg": "#15181E",
    "card": "#1D212A",
    "card_hover": "#242A35",
    "card_alt": "#232833",
    "input": "#12151B",
    "border": "#2B313D",
    "accent": "#3C8527",
    "accent_hover": "#4B9F32",
    "accent_active": "#2F6C1E",
    "accent_soft": "#1F361C",
    "accent_text": "#6CE04D",
    "blue": "#2D6CDF",
    "blue_hover": "#3B7DF2",
    "danger": "#C53A3A",
    "danger_hover": "#DE4949",
    "warn": "#D49523",
    "warn_soft": "#322713",
    "secondary": "#2A303C",
    "secondary_hover": "#353D4C",
    "text": "#F1F5F9",
    "muted": "#94A3B8",
    "dim": "#64748B",
    "switch_off": "#373E4D",
}

FONT_UI = "SF Pro Display" if sys.platform == "darwin" else "Helvetica"
FONT_MONO = "Menlo" if sys.platform == "darwin" else "Courier"


def _version_sort_key(ver: str) -> tuple:
    return version_sort_key(ver)


def load_settings() -> dict[str, str]:
    raw = READ_SETTINGS()
    if not isinstance(raw, dict) or raw.get("status") == -1:
        data: dict[str, str] = {}
    else:
        data = {k: str(v) for k, v in raw.items() if k not in ("status", "error")}
    for key, default_val in DEFAULT_SETTINGS.items():
        if key not in data:
            data[key] = default_val
            SET_SETTING(key, default_val)
    return data


def build_game_env(settings: dict[str, str]) -> dict[str, str]:
    """Build performance-tuned Wine environment matching cli.py."""
    return build_wine_env(
        settings=settings,
        wineprefix=WINEPREFIX,
        d3dmetal_runtime_dir=D3DMETAL_RUNTIME_DIR,
        dxmt_runtime_dir=DXMT_RUNTIME_DIR,
        wineserver_bin=WINESERVER_BIN,
    )


def bottle_is_ready() -> bool:
    return os.path.isfile(os.path.join(WINEPREFIX, "user.reg"))


def count_game_input_files() -> int:
    sys32 = os.path.join(WINEPREFIX, "drive_c", "windows", "system32")
    return sum(1 for f in GAME_INPUT_FILES_NAME if os.path.isfile(os.path.join(sys32, f)))


def winemetal_is_present() -> bool:
    sys32 = os.path.join(WINEPREFIX, "drive_c", "windows", "system32")
    wm = os.path.join(sys32, "winemetal.dll")
    return os.path.isfile(wm) and os.path.getsize(wm) > 0


def sync_bottle_dlls() -> dict:
    return ensure_bottle_dlls(
        wineprefix=WINEPREFIX,
        game_input_dir=GAME_INPUT_FILES,
        dxmt_runtime_dir=DXMT_RUNTIME_DIR,
        dist_dir=DIST_DIR,
        game_input_files=GAME_INPUT_FILES_NAME,
    )


# ---------------------------------------------------------------------------
# Custom macOS-Friendly Dark Widgets
# ---------------------------------------------------------------------------


def _draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    r: float,
    **kwargs,
) -> int:
    r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


class RoundedButton(tk.Canvas):
    """Crisp rounded button that renders custom colors properly on macOS Tk."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        command: Optional[Callable[[], None]] = None,
        bg: str = COLORS["accent"],
        hover_bg: str = COLORS["accent_hover"],
        fg: str = COLORS["text"],
        disabled_bg: str = "#262B35",
        disabled_fg: str = COLORS["dim"],
        width: int = 140,
        height: int = 38,
        radius: int = 8,
        font: tuple = (FONT_UI, 13, "bold"),
        border_color: str = "",
        parent_bg: Optional[str] = None,
    ) -> None:
        pbg = parent_bg or parent.cget("bg")
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=pbg,
            highlightthickness=0,
            bd=0,
            cursor="pointinghand",
        )
        self._text = text
        self._command = command
        self._bg = bg
        self._hover_bg = hover_bg
        self._fg = fg
        self._disabled_bg = disabled_bg
        self._disabled_fg = disabled_fg
        self._radius = radius
        self._font = font
        self._border_color = border_color
        self._enabled = True
        self._hovered = False

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<Configure>", lambda _e: self._redraw())
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(self.cget("width")))
        h = max(self.winfo_height(), int(self.cget("height")))
        if not self._enabled:
            fill = self._disabled_bg
            fg = self._disabled_fg
        elif self._hovered:
            fill = self._hover_bg
            fg = self._fg
        else:
            fill = self._bg
            fg = self._fg

        outline = self._border_color if self._border_color else fill
        _draw_rounded_rect(
            self, 1, 1, w - 1, h - 1, self._radius, fill=fill, outline=outline, width=1
        )
        self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font)

    def _on_enter(self, _e) -> None:
        if self._enabled:
            self._hovered = True
            self._redraw()

    def _on_leave(self, _e) -> None:
        self._hovered = False
        self._redraw()

    def _on_click(self, event) -> None:
        if not self._enabled or not self._command:
            return
        w = self.winfo_width()
        h = self.winfo_height()
        if 0 <= event.x <= w and 0 <= event.y <= h:
            self._command()

    def set_text(self, text: str) -> None:
        self._text = text
        self._redraw()

    def set_colors(self, bg: str, hover_bg: str, fg: str = COLORS["text"]) -> None:
        self._bg = bg
        self._hover_bg = hover_bg
        self._fg = fg
        self._redraw()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.configure(cursor="pointinghand" if enabled else "arrow")
        if not enabled:
            self._hovered = False
        self._redraw()


class ToggleSwitch(tk.Canvas):
    """macOS-style pill toggle switch."""

    def __init__(
        self,
        parent: tk.Widget,
        value: bool = False,
        on_change: Optional[Callable[[bool], None]] = None,
        parent_bg: Optional[str] = None,
    ) -> None:
        pbg = parent_bg or parent.cget("bg")
        super().__init__(
            parent,
            width=46,
            height=26,
            bg=pbg,
            highlightthickness=0,
            bd=0,
            cursor="pointinghand",
        )
        self._value = value
        self._on_change = on_change
        self.bind("<ButtonRelease-1>", self._toggle)
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        track_color = COLORS["accent"] if self._value else COLORS["switch_off"]
        _draw_rounded_rect(self, 1, 2, 45, 24, 11, fill=track_color, outline=track_color)
        knob_x = 24 if self._value else 4
        self.create_oval(knob_x, 5, knob_x + 16, 21, fill="#FFFFFF", outline="")

    def _toggle(self, _e) -> None:
        self._value = not self._value
        self._redraw()
        if self._on_change:
            self._on_change(self._value)

    def set(self, value: bool) -> None:
        self._value = bool(value)
        self._redraw()

    def get(self) -> bool:
        return self._value


class ProgressBar(tk.Canvas):
    """Smooth rounded progress bar."""

    def __init__(
        self,
        parent: tk.Widget,
        height: int = 10,
        parent_bg: Optional[str] = None,
    ) -> None:
        pbg = parent_bg or parent.cget("bg")
        super().__init__(
            parent,
            height=height,
            bg=pbg,
            highlightthickness=0,
            bd=0,
        )
        self._fraction = 0.0
        self.bind("<Configure>", lambda _e: self._redraw())
        self._redraw()

    def set(self, fraction: float) -> None:
        self._fraction = max(0.0, min(1.0, fraction))
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 20)
        h = max(self.winfo_height(), 8)
        r = h / 2
        _draw_rounded_rect(
            self, 0, 0, w, h, r, fill=COLORS["input"], outline=COLORS["border"]
        )
        fill_w = int(w * self._fraction)
        if fill_w >= h:
            _draw_rounded_rect(
                self, 0, 0, fill_w, h, r, fill=COLORS["accent_hover"], outline=""
            )
        elif fill_w > 0:
            self.create_oval(0, 0, h, h, fill=COLORS["accent_hover"], outline="")


class SidebarNavItem(tk.Frame):
    """Clickable sidebar navigation button with active indicator bar."""

    def __init__(
        self,
        parent: tk.Widget,
        icon: str,
        label: str,
        command: Callable[[], None],
    ) -> None:
        super().__init__(parent, bg=COLORS["sidebar"], cursor="pointinghand")
        self._command = command
        self._active = False

        self._indicator = tk.Frame(self, width=4, bg=COLORS["sidebar"])
        self._indicator.pack(side="left", fill="y", pady=4)

        self._inner = tk.Frame(self, bg=COLORS["sidebar"])
        self._inner.pack(side="left", fill="both", expand=True, padx=(8, 10), pady=2)

        self._icon_lbl = tk.Label(
            self._inner,
            text=icon,
            bg=COLORS["sidebar"],
            fg=COLORS["muted"],
            font=(FONT_UI, 14),
            width=2,
        )
        self._icon_lbl.pack(side="left", pady=8)

        self._text_lbl = tk.Label(
            self._inner,
            text=label,
            bg=COLORS["sidebar"],
            fg=COLORS["muted"],
            font=(FONT_UI, 13, "bold"),
            anchor="w",
        )
        self._text_lbl.pack(side="left", fill="x", expand=True, padx=(6, 0), pady=8)

        for widget in (self, self._indicator, self._inner, self._icon_lbl, self._text_lbl):
            widget.bind("<ButtonRelease-1>", lambda _e: self._command())
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)

    def _apply_bg(self, bg: str, fg: str, ind: str) -> None:
        self.configure(bg=bg)
        self._inner.configure(bg=bg)
        self._icon_lbl.configure(bg=bg, fg=fg)
        self._text_lbl.configure(bg=bg, fg=fg)
        self._indicator.configure(bg=ind)

    def set_active(self, active: bool) -> None:
        self._active = active
        if active:
            self._apply_bg(COLORS["card"], COLORS["text"], COLORS["accent_text"])
        else:
            self._apply_bg(COLORS["sidebar"], COLORS["muted"], COLORS["sidebar"])

    def _on_enter(self, _e) -> None:
        if not self._active:
            self._apply_bg("#171A21", COLORS["text"], "#171A21")

    def _on_leave(self, _e) -> None:
        self.set_active(self._active)


def draw_grass_block_icon(canvas: tk.Canvas, size: int = 36) -> None:
    """Draw a stylized pixel-art Minecraft grass block logo."""
    canvas.delete("all")
    u = size / 6
    # Dirt base
    canvas.create_rectangle(0, 0, size, size, fill="#6E4B2A", outline="#2E2012", width=1)
    # Grass top
    canvas.create_rectangle(1, 1, size - 1, u * 2.1, fill="#4E9E33", outline="")
    # Jagged grass overhang
    overhang = [0, 1, 0, 2, 1, 0]
    for i, depth in enumerate(overhang):
        if depth:
            canvas.create_rectangle(
                i * u, u * 2, (i + 1) * u, u * (2 + depth * 0.7), fill="#3C8527", outline=""
            )
    # Subtle pixel highlights
    canvas.create_rectangle(u, u * 0.4, u * 2.2, u * 1.1, fill="#6CE04D", outline="")
    canvas.create_rectangle(u * 4, u * 0.6, u * 5, u * 1.3, fill="#6CE04D", outline="")
    canvas.create_rectangle(u * 1.2, u * 3.6, u * 2.2, u * 4.5, fill="#56391F", outline="")
    canvas.create_rectangle(u * 3.8, u * 4.2, u * 4.9, u * 5.1, fill="#855E3A", outline="")


# ---------------------------------------------------------------------------
# Main Application
# ---------------------------------------------------------------------------


class MCPELauncherApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("MCPE Launcher — WineGDK")
        self.root.configure(bg=COLORS["bg"])
        self.root.minsize(880, 580)
        self._center_window(1000, 660)

        self._ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self.settings: dict[str, str] = load_settings()

        # Runtime state
        self.signed_in: bool = False
        self.signed_account: str = ""
        self.installed_versions: list[str] = []
        self.remote_versions_data: dict[str, dict[str, list[str]]] = {}
        self.remote_channel: str = "release"
        self.filtered_remote_versions: list[str] = []

        self.game_process: Optional[subprocess.Popen] = None
        self.bottle_busy: bool = False
        self.download_busy: bool = False
        self.download_cancel_event = threading.Event()
        self.auth_busy: bool = False
        self.current_device_code: Optional[str] = None
        self.auto_scroll_logs: bool = True
        self.delete_msixvc_after_install: bool = True
        self.last_game_version: str = ""
        self.last_game_started_at: str = ""
        self.update_info: Optional[dict] = None
        self.available_modes: list[dict] = []
        self._res_label_to_spec: dict[str, str] = {}
        self._res_spec_to_label: dict[str, str] = {}

        self._configure_ttk_styles()
        self._build_layout()
        self._refresh_all_state()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(50, self._drain_ui_queue)

    # -----------------------------------------------------------------------
    # Thread-safe UI Dispatch
    # -----------------------------------------------------------------------

    def _post(self, fn: Callable[[], None]) -> None:
        self._ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        try:
            while True:
                fn = self._ui_queue.get_nowait()
                try:
                    fn()
                except Exception as exc:
                    print(f"[UI callback error] {exc}", file=sys.stderr)
        except queue.Empty:
            pass
        self.root.after(50, self._drain_ui_queue)

    def _center_window(self, w: int, h: int) -> None:
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _configure_ttk_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Dark.TCombobox",
            fieldbackground=COLORS["input"],
            background=COLORS["card_alt"],
            foreground=COLORS["text"],
            arrowcolor=COLORS["text"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["border"],
            darkcolor=COLORS["border"],
            selectbackground=COLORS["accent"],
            selectforeground=COLORS["text"],
            padding=6,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", COLORS["input"])],
            foreground=[("readonly", COLORS["text"])],
        )
        style.configure(
            "Dark.Vertical.TScrollbar",
            background=COLORS["secondary"],
            troughcolor=COLORS["input"],
            bordercolor=COLORS["input"],
            arrowcolor=COLORS["muted"],
            relief="flat",
        )

    # -----------------------------------------------------------------------
    # Layout Construction
    # -----------------------------------------------------------------------

    def _build_layout(self) -> None:
        # Left Sidebar
        self.sidebar = tk.Frame(self.root, bg=COLORS["sidebar"], width=230)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        # Logo Header
        header = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        header.pack(fill="x", padx=18, pady=(20, 18))

        logo_canvas = tk.Canvas(
            header, width=38, height=38, bg=COLORS["sidebar"], highlightthickness=0
        )
        logo_canvas.pack(side="left")
        draw_grass_block_icon(logo_canvas, 38)

        title_box = tk.Frame(header, bg=COLORS["sidebar"])
        title_box.pack(side="left", padx=(12, 0))
        tk.Label(
            title_box,
            text="MCPE Launcher",
            bg=COLORS["sidebar"],
            fg=COLORS["text"],
            font=(FONT_UI, 15, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="WineGDK • WineForge",
            bg=COLORS["sidebar"],
            fg=COLORS["dim"],
            font=(FONT_UI, 11),
            anchor="w",
        ).pack(anchor="w")

        tk.Frame(self.sidebar, height=1, bg=COLORS["border"]).pack(fill="x", padx=16, pady=(0, 12))

        # Navigation items
        self.nav_items: dict[str, SidebarNavItem] = {}
        nav_defs = [
            ("play", "▶", "Play"),
            ("versions", "⬇", "Versions"),
            ("graphics", "⚙", "Graphics & Wine"),
            ("account", "●", "Account"),
            ("console", ">_", "Console"),
        ]
        for key, icon, label in nav_defs:
            item = SidebarNavItem(self.sidebar, icon, label, lambda k=key: self.show_tab(k))
            item.pack(fill="x", pady=2)
            self.nav_items[key] = item

        # Bottom sidebar status summary
        status_wrap = tk.Frame(self.sidebar, bg=COLORS["card"], highlightbackground=COLORS["border"], highlightthickness=1)
        status_wrap.pack(side="bottom", fill="x", padx=14, pady=14)

        self.sb_account_dot = tk.Label(
            status_wrap, text="●", bg=COLORS["card"], fg=COLORS["warn"], font=(FONT_UI, 10)
        )
        self.sb_account_dot.grid(row=0, column=0, padx=(10, 4), pady=(8, 2), sticky="w")
        self.sb_account_lbl = tk.Label(
            status_wrap,
            text="Checking account...",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_UI, 11),
            anchor="w",
        )
        self.sb_account_lbl.grid(row=0, column=1, padx=(0, 10), pady=(8, 2), sticky="ew")

        self.sb_bottle_dot = tk.Label(
            status_wrap, text="●", bg=COLORS["card"], fg=COLORS["dim"], font=(FONT_UI, 10)
        )
        self.sb_bottle_dot.grid(row=1, column=0, padx=(10, 4), pady=(2, 8), sticky="w")
        self.sb_bottle_lbl = tk.Label(
            status_wrap,
            text="Bottle: checking...",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_UI, 11),
            anchor="w",
        )
        self.sb_bottle_lbl.grid(row=1, column=1, padx=(0, 10), pady=(2, 8), sticky="ew")
        status_wrap.grid_columnconfigure(1, weight=1)

        # Divider
        tk.Frame(self.root, width=1, bg=COLORS["border"]).pack(side="left", fill="y")

        # Main Content Area
        self.content_area = tk.Frame(self.root, bg=COLORS["bg"])
        self.content_area.pack(side="left", fill="both", expand=True)

        self.pages: dict[str, tk.Frame] = {
            "play": self._build_play_page(),
            "versions": self._build_versions_page(),
            "graphics": self._build_graphics_page(),
            "account": self._build_account_page(),
            "console": self._build_console_page(),
        }

        self.show_tab("play")

    def show_tab(self, name: str) -> None:
        for key, frame in self.pages.items():
            if key == name:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
            self.nav_items[key].set_active(key == name)

    # -----------------------------------------------------------------------
    # Page 1: PLAY
    # -----------------------------------------------------------------------

    def _build_play_page(self) -> tk.Frame:
        page = tk.Frame(self.content_area, bg=COLORS["bg"])

        # Hero Card
        hero = tk.Frame(
            page,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        hero.pack(fill="x", padx=28, pady=(26, 16))

        # Emerald top accent strip
        tk.Frame(hero, height=4, bg=COLORS["accent"]).pack(fill="x")

        hero_body = tk.Frame(hero, bg=COLORS["card"])
        hero_body.pack(fill="x", padx=24, pady=22)

        tk.Label(
            hero_body,
            text="MINECRAFT: BEDROCK EDITION",
            bg=COLORS["card"],
            fg=COLORS["accent_text"],
            font=(FONT_UI, 11, "bold"),
        ).pack(anchor="w")

        tk.Label(
            hero_body,
            text="Ready to Launch on macOS",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 24, "bold"),
        ).pack(anchor="w", pady=(4, 12))

        # Status pills row
        pills = tk.Frame(hero_body, bg=COLORS["card"])
        pills.pack(fill="x", pady=(0, 6))

        self.play_backend_badge = self._make_badge(pills, "Backend: D3DMetal", COLORS["card_alt"], COLORS["text"])
        self.play_backend_badge.pack(side="left", padx=(0, 8))

        self.play_retina_badge = self._make_badge(pills, "Res: 1920x1200", COLORS["card_alt"], COLORS["muted"])
        self.play_retina_badge.pack(side="left", padx=(0, 8))

        self.play_wfusync_badge = self._make_badge(pills, "WFUSync: On", COLORS["accent_soft"], COLORS["accent_text"])
        self.play_wfusync_badge.pack(side="left", padx=(0, 8))

        self.play_hud_badge = self._make_badge(pills, "Metal HUD: Off", COLORS["card_alt"], COLORS["muted"])
        self.play_hud_badge.pack(side="left", padx=(0, 8))

        self.play_bottle_badge = self._make_badge(pills, "Bottle: Checking", COLORS["card_alt"], COLORS["muted"])
        self.play_bottle_badge.pack(side="left")

        # Game Update Available Banner (hidden until update check detects a newer release)
        self.update_banner = tk.Frame(
            page,
            bg="#15263B",
            highlightbackground=COLORS["blue"],
            highlightthickness=1,
        )
        ub_inner = tk.Frame(self.update_banner, bg="#15263B")
        ub_inner.pack(fill="x", padx=18, pady=12)

        ub_left = tk.Frame(ub_inner, bg="#15263B")
        ub_left.pack(side="left", fill="x", expand=True)
        tk.Label(
            ub_left,
            text="New Minecraft Update Available",
            bg="#15263B",
            fg="#93C5FD",
            font=(FONT_UI, 13, "bold"),
        ).pack(anchor="w")
        self.update_banner_lbl = tk.Label(
            ub_left,
            text="",
            bg="#15263B",
            fg=COLORS["text"],
            font=(FONT_UI, 12),
        )
        self.update_banner_lbl.pack(anchor="w", pady=(2, 0))

        ub_btns = tk.Frame(ub_inner, bg="#15263B")
        ub_btns.pack(side="right")
        RoundedButton(
            ub_btns,
            text="Update Now",
            command=self._start_update_from_banner,
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
            width=115,
            height=34,
            font=(FONT_UI, 12, "bold"),
            parent_bg="#15263B",
        ).pack(side="left", padx=(0, 8))
        RoundedButton(
            ub_btns,
            text="Dismiss",
            command=self._hide_update_banner,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=82,
            height=34,
            font=(FONT_UI, 12),
            parent_bg="#15263B",
        ).pack(side="left")

        # Microsoft Device Sign-In Alert Banner (hidden until triggered by game output)
        self.device_code_banner = tk.Frame(
            page,
            bg=COLORS["warn_soft"],
            highlightbackground=COLORS["warn"],
            highlightthickness=1,
        )
        dc_inner = tk.Frame(self.device_code_banner, bg=COLORS["warn_soft"])
        dc_inner.pack(fill="x", padx=18, pady=14)

        dc_left = tk.Frame(dc_inner, bg=COLORS["warn_soft"])
        dc_left.pack(side="left", fill="x", expand=True)
        tk.Label(
            dc_left,
            text="Microsoft In-Game Sign-In Required",
            bg=COLORS["warn_soft"],
            fg="#FDE68A",
            font=(FONT_UI, 13, "bold"),
        ).pack(anchor="w")
        self.device_code_lbl = tk.Label(
            dc_left,
            text="Visit https://www.microsoft.com/link and enter code: --------",
            bg=COLORS["warn_soft"],
            fg=COLORS["text"],
            font=(FONT_MONO, 13, "bold"),
        )
        self.device_code_lbl.pack(anchor="w", pady=(4, 0))

        dc_btns = tk.Frame(dc_inner, bg=COLORS["warn_soft"])
        dc_btns.pack(side="right")
        RoundedButton(
            dc_btns,
            text="Copy Code",
            command=self._copy_device_code,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=105,
            height=34,
            font=(FONT_UI, 12, "bold"),
            parent_bg=COLORS["warn_soft"],
        ).pack(side="left", padx=(0, 8))
        RoundedButton(
            dc_btns,
            text="Open Link",
            command=lambda: webbrowser.open("https://www.microsoft.com/link"),
            bg=COLORS["blue"],
            hover_bg=COLORS["blue_hover"],
            width=105,
            height=34,
            font=(FONT_UI, 12, "bold"),
            parent_bg=COLORS["warn_soft"],
        ).pack(side="left")

        # Launch Controls Card
        self.launch_card = tk.Frame(
            page,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        self.launch_card.pack(fill="x", padx=28, pady=(0, 16))

        lc_body = tk.Frame(self.launch_card, bg=COLORS["card"])
        lc_body.pack(fill="x", padx=24, pady=20)

        # Version Picker Row
        ver_row = tk.Frame(lc_body, bg=COLORS["card"])
        ver_row.pack(fill="x", pady=(0, 18))

        tk.Label(
            ver_row,
            text="Game Version",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_UI, 12, "bold"),
        ).pack(anchor="w", pady=(0, 6))

        ver_ctrl = tk.Frame(ver_row, bg=COLORS["card"])
        ver_ctrl.pack(fill="x")

        self.play_version_var = tk.StringVar(value="")
        self.play_version_combo = ttk.Combobox(
            ver_ctrl,
            textvariable=self.play_version_var,
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 13),
            width=28,
        )
        self.play_version_combo.pack(side="left", padx=(0, 12))
        self.play_version_combo.bind("<<ComboboxSelected>>", self._on_play_version_selected)

        RoundedButton(
            ver_ctrl,
            text="Manage / Download Versions",
            command=lambda: self.show_tab("versions"),
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=210,
            height=34,
            font=(FONT_UI, 12),
            parent_bg=COLORS["card"],
        ).pack(side="left")

        # Action Buttons Row
        act_row = tk.Frame(lc_body, bg=COLORS["card"])
        act_row.pack(fill="x")

        self.play_btn = RoundedButton(
            act_row,
            text="▶   PLAY MINECRAFT",
            command=self._on_play_clicked,
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
            width=240,
            height=50,
            radius=10,
            font=(FONT_UI, 15, "bold"),
            parent_bg=COLORS["card"],
        )
        self.play_btn.pack(side="left", padx=(0, 12))

        self.stop_btn = RoundedButton(
            act_row,
            text="■  Stop Game",
            command=self._stop_game,
            bg=COLORS["danger"],
            hover_bg=COLORS["danger_hover"],
            width=135,
            height=50,
            radius=10,
            font=(FONT_UI, 13, "bold"),
            parent_bg=COLORS["card"],
        )
        self.stop_btn.set_enabled(False)
        self.stop_btn.pack(side="left", padx=(0, 12))

        self.quick_auth_btn = RoundedButton(
            act_row,
            text="Sign In",
            command=self._start_login,
            bg=COLORS["blue"],
            hover_bg=COLORS["blue_hover"],
            width=120,
            height=50,
            radius=10,
            font=(FONT_UI, 13, "bold"),
            parent_bg=COLORS["card"],
        )

        # Status & Quick Info Card
        status_card = tk.Frame(
            page,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        status_card.pack(fill="both", expand=True, padx=28, pady=(0, 24))

        sc_head = tk.Frame(status_card, bg=COLORS["card"])
        sc_head.pack(fill="x", padx=20, pady=(14, 6))
        tk.Label(
            sc_head,
            text="ACTIVITY",
            bg=COLORS["card"],
            fg=COLORS["dim"],
            font=(FONT_UI, 11, "bold"),
        ).pack(side="left")

        view_logs_lbl = tk.Label(
            sc_head,
            text="Open Full Console →",
            bg=COLORS["card"],
            fg=COLORS["accent_text"],
            font=(FONT_UI, 11, "bold"),
            cursor="pointinghand",
        )
        view_logs_lbl.pack(side="right")
        view_logs_lbl.bind("<ButtonRelease-1>", lambda _e: self.show_tab("console"))

        self.play_save_log_btn = RoundedButton(
            sc_head,
            text="Save Last Game Log",
            command=self._save_last_game_log,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=145,
            height=26,
            radius=6,
            font=(FONT_UI, 11, "bold"),
            parent_bg=COLORS["card"],
        )
        self.play_save_log_btn.pack(side="right", padx=(0, 12))

        self.activity_lbl = tk.Label(
            status_card,
            text="Ready.",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 13),
            anchor="w",
            justify="left",
        )
        self.activity_lbl.pack(fill="x", padx=20, pady=(2, 10))

        self.mini_log = tk.Text(
            status_card,
            bg=COLORS["input"],
            fg=COLORS["muted"],
            font=(FONT_MONO, 11),
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["border"],
            state="disabled",
            wrap="word",
            height=6,
            padx=10,
            pady=8,
        )
        self.mini_log.pack(fill="both", expand=True, padx=20, pady=(0, 16))

        return page

    def _make_badge(self, parent: tk.Widget, text: str, bg: str, fg: str) -> tk.Label:
        return tk.Label(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=(FONT_UI, 11, "bold"),
            padx=10,
            pady=5,
        )

    # -----------------------------------------------------------------------
    # Page 2: VERSIONS & DOWNLOADER
    # -----------------------------------------------------------------------

    def _build_versions_page(self) -> tk.Frame:
        page = tk.Frame(self.content_area, bg=COLORS["bg"])

        top = tk.Frame(page, bg=COLORS["bg"])
        top.pack(fill="x", padx=28, pady=(22, 12))
        tk.Label(
            top,
            text="Versions & Downloads",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=(FONT_UI, 20, "bold"),
        ).pack(side="left")

        # Two-column layout: Installed (left) | Available to Download (right)
        columns = tk.Frame(page, bg=COLORS["bg"])
        columns.pack(fill="both", expand=True, padx=28, pady=(0, 14))
        columns.grid_columnconfigure(0, weight=1, uniform="col")
        columns.grid_columnconfigure(1, weight=1, uniform="col")
        columns.grid_rowconfigure(0, weight=1)

        # --- Installed Card ---
        inst_card = tk.Frame(
            columns,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        inst_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        ih = tk.Frame(inst_card, bg=COLORS["card"])
        ih.pack(fill="x", padx=16, pady=(14, 10))
        tk.Label(
            ih,
            text="Installed Versions",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 14, "bold"),
        ).pack(side="left")
        RoundedButton(
            ih,
            text="Refresh",
            command=self._refresh_installed_versions,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=76,
            height=28,
            font=(FONT_UI, 11),
            parent_bg=COLORS["card"],
        ).pack(side="right")

        inst_list_wrap = tk.Frame(inst_card, bg=COLORS["input"], highlightbackground=COLORS["border"], highlightthickness=1)
        inst_list_wrap.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        self.installed_listbox = tk.Listbox(
            inst_list_wrap,
            bg=COLORS["input"],
            fg=COLORS["text"],
            selectbackground=COLORS["accent"],
            selectforeground=COLORS["text"],
            font=(FONT_MONO, 12),
            relief="flat",
            highlightthickness=0,
            bd=0,
            activestyle="none",
        )
        inst_sb = ttk.Scrollbar(
            inst_list_wrap, orient="vertical", command=self.installed_listbox.yview, style="Dark.Vertical.TScrollbar"
        )
        self.installed_listbox.configure(yscrollcommand=inst_sb.set)
        self.installed_listbox.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        inst_sb.pack(side="right", fill="y")
        self.installed_listbox.bind("<Double-Button-1>", lambda _e: self._select_installed_version())

        inst_btns = tk.Frame(inst_card, bg=COLORS["card"])
        inst_btns.pack(fill="x", padx=16, pady=(0, 14))
        RoundedButton(
            inst_btns,
            text="Set Active",
            command=self._select_installed_version,
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
            width=96,
            height=34,
            font=(FONT_UI, 12, "bold"),
            parent_bg=COLORS["card"],
        ).pack(side="left", padx=(0, 8))
        RoundedButton(
            inst_btns,
            text="Finder",
            command=self._open_versions_dir,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=76,
            height=34,
            font=(FONT_UI, 12),
            parent_bg=COLORS["card"],
        ).pack(side="left", padx=(0, 8))
        RoundedButton(
            inst_btns,
            text="Delete",
            command=self._delete_installed_version,
            bg=COLORS["danger"],
            hover_bg=COLORS["danger_hover"],
            width=76,
            height=34,
            font=(FONT_UI, 12),
            parent_bg=COLORS["card"],
        ).pack(side="right")

        # --- Remote Download Card ---
        dl_card = tk.Frame(
            columns,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        dl_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        dh = tk.Frame(dl_card, bg=COLORS["card"])
        dh.pack(fill="x", padx=16, pady=(14, 10))
        tk.Label(
            dh,
            text="Downloadable Versions",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 14, "bold"),
        ).pack(side="left")

        self.fetch_versions_btn = RoundedButton(
            dh,
            text="Fetch List",
            command=self._fetch_remote_versions,
            bg=COLORS["blue"],
            hover_bg=COLORS["blue_hover"],
            width=86,
            height=28,
            font=(FONT_UI, 11, "bold"),
            parent_bg=COLORS["card"],
        )
        self.fetch_versions_btn.pack(side="right")

        # Search + channel filter
        search_row = tk.Frame(dl_card, bg=COLORS["card"])
        search_row.pack(fill="x", padx=16, pady=(0, 10))

        self.version_search_var = tk.StringVar()
        self.version_search_var.trace_add("write", lambda *_: self._apply_remote_filter())
        search_entry = tk.Entry(
            search_row,
            textvariable=self.version_search_var,
            bg=COLORS["input"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            font=(FONT_UI, 12),
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"],
        )
        search_entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))

        self.channel_var = tk.StringVar(value="release")
        self.channel_combo = ttk.Combobox(
            search_row,
            textvariable=self.channel_var,
            values=["release"],
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 11),
            width=9,
        )
        self.channel_combo.pack(side="right")
        self.channel_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_remote_filter())

        rem_list_wrap = tk.Frame(dl_card, bg=COLORS["input"], highlightbackground=COLORS["border"], highlightthickness=1)
        rem_list_wrap.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        self.remote_listbox = tk.Listbox(
            rem_list_wrap,
            bg=COLORS["input"],
            fg=COLORS["text"],
            selectbackground=COLORS["blue"],
            selectforeground=COLORS["text"],
            font=(FONT_MONO, 12),
            relief="flat",
            highlightthickness=0,
            bd=0,
            activestyle="none",
        )
        rem_sb = ttk.Scrollbar(
            rem_list_wrap, orient="vertical", command=self.remote_listbox.yview, style="Dark.Vertical.TScrollbar"
        )
        self.remote_listbox.configure(yscrollcommand=rem_sb.set)
        self.remote_listbox.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        rem_sb.pack(side="right", fill="y")

        # Cleanup toggle + download button
        dl_opts = tk.Frame(dl_card, bg=COLORS["card"])
        dl_opts.pack(fill="x", padx=16, pady=(0, 10))

        self.cleanup_switch = ToggleSwitch(
            dl_opts,
            value=self.delete_msixvc_after_install,
            on_change=lambda v: setattr(self, "delete_msixvc_after_install", v),
            parent_bg=COLORS["card"],
        )
        self.cleanup_switch.pack(side="left")
        tk.Label(
            dl_opts,
            text="Delete .msixvc archive after install",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_UI, 11),
        ).pack(side="left", padx=(8, 0))

        dl_btns = tk.Frame(dl_card, bg=COLORS["card"])
        dl_btns.pack(fill="x", padx=16, pady=(0, 14))
        self.download_btn = RoundedButton(
            dl_btns,
            text="Download & Install",
            command=self._start_download_selected,
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
            width=165,
            height=34,
            font=(FONT_UI, 12, "bold"),
            parent_bg=COLORS["card"],
        )
        self.download_btn.pack(side="left", padx=(0, 8))

        self.cancel_dl_btn = RoundedButton(
            dl_btns,
            text="Cancel",
            command=self._cancel_download,
            bg=COLORS["danger"],
            hover_bg=COLORS["danger_hover"],
            width=84,
            height=34,
            font=(FONT_UI, 12),
            parent_bg=COLORS["card"],
        )
        self.cancel_dl_btn.set_enabled(False)
        self.cancel_dl_btn.pack(side="left")

        # Bottom Progress Bar Card
        prog_card = tk.Frame(
            page,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        prog_card.pack(fill="x", padx=28, pady=(0, 22))

        self.dl_status_lbl = tk.Label(
            prog_card,
            text="Click 'Fetch List' to browse official Minecraft Bedrock GDK packages.",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_UI, 12),
            anchor="w",
        )
        self.dl_status_lbl.pack(fill="x", padx=18, pady=(12, 8))

        self.dl_progress = ProgressBar(prog_card, height=10, parent_bg=COLORS["card"])
        self.dl_progress.pack(fill="x", padx=18, pady=(0, 14))

        return page

    # -----------------------------------------------------------------------
    # Page 3: GRAPHICS & WINE
    # -----------------------------------------------------------------------

    def _build_graphics_page(self) -> tk.Frame:
        outer = tk.Frame(self.content_area, bg=COLORS["bg"])

        canvas = tk.Canvas(outer, bg=COLORS["bg"], highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(
            outer, orient="vertical", command=canvas.yview, style="Dark.Vertical.TScrollbar"
        )
        page = tk.Frame(canvas, bg=COLORS["bg"])

        win_id = canvas.create_window((0, 0), window=page, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)

        page.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfigure(win_id, width=e.width),
        )

        def _on_wheel(event) -> None:
            if outer.winfo_ismapped():
                delta = -event.delta if sys.platform == "darwin" else int(-event.delta / 120)
                if delta:
                    canvas.yview_scroll(delta, "units")

        canvas.bind_all("<MouseWheel>", _on_wheel)

        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        tk.Label(
            page,
            text="Graphics, Resolution & Performance",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=(FONT_UI, 20, "bold"),
        ).pack(anchor="w", padx=28, pady=(22, 14))

        # Graphics Backend Card
        be_card = tk.Frame(
            page,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        be_card.pack(fill="x", padx=28, pady=(0, 14))

        tk.Label(
            be_card,
            text="Graphics Translation Backend",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 14, "bold"),
        ).pack(anchor="w", padx=20, pady=(16, 4))
        tk.Label(
            be_card,
            text="Select the DirectX-to-Metal translation layer managed by WineForge.",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_UI, 12),
        ).pack(anchor="w", padx=20, pady=(0, 12))

        be_row = tk.Frame(be_card, bg=COLORS["card"])
        be_row.pack(fill="x", padx=20, pady=(0, 16))

        self.btn_d3dmetal = RoundedButton(
            be_row,
            text="D3DMetal (GPTK)",
            command=lambda: self._set_backend("d3dmetal"),
            width=185,
            height=42,
            font=(FONT_UI, 13, "bold"),
            parent_bg=COLORS["card"],
        )
        self.btn_d3dmetal.pack(side="left", padx=(0, 12))

        self.btn_dxmt = RoundedButton(
            be_row,
            text="DXMT (v0.80)",
            command=lambda: self._set_backend("dxmt"),
            width=185,
            height=42,
            font=(FONT_UI, 13, "bold"),
            parent_bg=COLORS["card"],
        )
        self.btn_dxmt.pack(side="left")

        self.backend_desc_lbl = tk.Label(
            be_card,
            text="",
            bg=COLORS["card"],
            fg=COLORS["dim"],
            font=(FONT_MONO, 11),
            anchor="w",
        )
        self.backend_desc_lbl.pack(fill="x", padx=20, pady=(0, 16))

        # Display Resolution & Performance Toggles Card
        tog_card = tk.Frame(
            page,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        tog_card.pack(fill="x", padx=28, pady=(0, 14))

        tk.Label(
            tog_card,
            text="Display, Resolution & Performance",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 14, "bold"),
        ).pack(anchor="w", padx=20, pady=(16, 8))

        self.retina_switch = self._build_setting_row(
            tog_card,
            "High Resolution Mode (Retina)",
            "Sets WINEMAC_RETINA_MODE=1 (4x pixels). Keep OFF for best FPS with custom resolution below.",
            self.settings.get("WINEMAC_RETINA_MODE") == "1",
            lambda v: self._set_bool_setting("WINEMAC_RETINA_MODE", v),
        )
        self._add_divider(tog_card)

        # Custom Resolution Selector Row (powered by dist/bin/xres --list)
        res_row = tk.Frame(tog_card, bg=COLORS["card"])
        res_row.pack(fill="x", padx=20, pady=12)

        tk.Label(
            res_row,
            text="Display Resolution (when Retina is OFF)",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            res_row,
            text="Switches display via dist/bin/xres (preserving highest refresh rate) and restores on exit.",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_UI, 11),
        ).pack(anchor="w", pady=(2, 8))

        res_ctrl = tk.Frame(res_row, bg=COLORS["card"])
        res_ctrl.pack(fill="x")

        self.res_combo_var = tk.StringVar(value="")
        self.res_combo = ttk.Combobox(
            res_ctrl,
            textvariable=self.res_combo_var,
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_MONO, 11),
            width=34,
        )
        self.res_combo.pack(side="left", padx=(0, 10))
        self.res_combo.bind("<<ComboboxSelected>>", self._on_resolution_selected)

        self.custom_res_var = tk.StringVar(value="")
        custom_entry = tk.Entry(
            res_ctrl,
            textvariable=self.custom_res_var,
            bg=COLORS["input"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            font=(FONT_MONO, 11),
            width=14,
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"],
        )
        custom_entry.pack(side="left", ipady=5, padx=(0, 8))

        RoundedButton(
            res_ctrl,
            text="Set Custom",
            command=self._apply_custom_resolution,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=102,
            height=32,
            font=(FONT_UI, 11, "bold"),
            parent_bg=COLORS["card"],
        ).pack(side="left", padx=(0, 8))

        RoundedButton(
            res_ctrl,
            text="Reload Modes",
            command=self._populate_resolution_modes,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=108,
            height=32,
            font=(FONT_UI, 11),
            parent_bg=COLORS["card"],
        ).pack(side="left")

        self._add_divider(tog_card)
        self.wfusync_switch = self._build_setting_row(
            tog_card,
            "WFUSync Userspace Sync (Recommended)",
            "Sets WINEWFUSYNC=1 for faster multithreaded waits (restarts wineserver on toggle).",
            self.settings.get("WINEWFUSYNC", "1") == "1",
            self._on_wfusync_toggled,
        )
        self._add_divider(tog_card)
        self.avx_switch = self._build_setting_row(
            tog_card,
            "Rosetta Advertise AVX (Recommended)",
            "Sets ROSETTA_ADVERTISE_AVX=1 for both D3DMetal and DXMT backends.",
            self.settings.get("ROSETTA_ADVERTISE_AVX", "1") == "1",
            lambda v: self._set_bool_setting("ROSETTA_ADVERTISE_AVX", v),
        )
        self._add_divider(tog_card)
        self.hud_switch = self._build_setting_row(
            tog_card,
            "Metal Performance HUD",
            "Sets MTL_HUD_ENABLED=1 to overlay FPS, frame time, and GPU usage.",
            self.settings.get("MTL_HUD_ENABLED") == "1",
            lambda v: self._set_bool_setting("MTL_HUD_ENABLED", v),
        )
        self._add_divider(tog_card)
        self.log_switch = self._build_setting_row(
            tog_card,
            "Verbose Game Logs",
            "OFF uses WINEDEBUG=-all,fixme+gdkc for better FPS while keeping Xbox sign-in codes.",
            self.settings.get("ENABLE_LOG") == "1",
            lambda v: self._set_bool_setting("ENABLE_LOG", v),
        )

        # Wine Bottle Card
        bottle_card = tk.Frame(
            page,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        bottle_card.pack(fill="x", padx=28, pady=(0, 22))

        tk.Label(
            bottle_card,
            text="Wine Bottle (Prefix)",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 14, "bold"),
        ).pack(anchor="w", padx=20, pady=(16, 4))

        self.bottle_info_lbl = tk.Label(
            bottle_card,
            text="",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_MONO, 11),
            anchor="w",
            justify="left",
        )
        self.bottle_info_lbl.pack(fill="x", padx=20, pady=(0, 14))

        b_btns = tk.Frame(bottle_card, bg=COLORS["card"])
        b_btns.pack(fill="x", padx=20, pady=(0, 16))

        self.update_bottle_btn = RoundedButton(
            b_btns,
            text="Initialize / Update Bottle",
            command=lambda: self._run_bottle_update(then_launch=False),
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
            width=195,
            height=36,
            font=(FONT_UI, 12, "bold"),
            parent_bg=COLORS["card"],
        )
        self.update_bottle_btn.pack(side="left", padx=(0, 10))

        RoundedButton(
            b_btns,
            text="Verify / Clone DLLs",
            command=self._reinstall_game_input,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=165,
            height=36,
            font=(FONT_UI, 12),
            parent_bg=COLORS["card"],
        ).pack(side="left", padx=(0, 10))

        RoundedButton(
            b_btns,
            text="Kill WineServer",
            command=self._kill_wineserver,
            bg=COLORS["danger"],
            hover_bg=COLORS["danger_hover"],
            width=130,
            height=36,
            font=(FONT_UI, 12),
            parent_bg=COLORS["card"],
        ).pack(side="left", padx=(0, 10))

        RoundedButton(
            b_btns,
            text="Open Folder",
            command=self._open_bottle_dir,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=108,
            height=36,
            font=(FONT_UI, 12),
            parent_bg=COLORS["card"],
        ).pack(side="left")

        self._populate_resolution_modes()
        return outer

    def _build_setting_row(
        self,
        parent: tk.Widget,
        title: str,
        subtitle: str,
        initial: bool,
        callback: Callable[[bool], None],
    ) -> ToggleSwitch:
        row = tk.Frame(parent, bg=COLORS["card"])
        row.pack(fill="x", padx=20, pady=12)

        left = tk.Frame(row, bg=COLORS["card"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(
            left, text=title, bg=COLORS["card"], fg=COLORS["text"], font=(FONT_UI, 13, "bold")
        ).pack(anchor="w")
        tk.Label(
            left, text=subtitle, bg=COLORS["card"], fg=COLORS["muted"], font=(FONT_UI, 11)
        ).pack(anchor="w", pady=(2, 0))

        switch = ToggleSwitch(row, value=initial, on_change=callback, parent_bg=COLORS["card"])
        switch.pack(side="right", padx=(12, 0))
        return switch

    def _add_divider(self, parent: tk.Widget) -> None:
        tk.Frame(parent, height=1, bg=COLORS["border"]).pack(fill="x", padx=20)

    # -----------------------------------------------------------------------
    # Page 4: ACCOUNT
    # -----------------------------------------------------------------------

    def _build_account_page(self) -> tk.Frame:
        page = tk.Frame(self.content_area, bg=COLORS["bg"])

        tk.Label(
            page,
            text="Account & Sign-In",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=(FONT_UI, 20, "bold"),
        ).pack(anchor="w", padx=28, pady=(22, 14))

        # Xodus CLI Account Card
        acc_card = tk.Frame(
            page,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        acc_card.pack(fill="x", padx=28, pady=(0, 14))

        tk.Label(
            acc_card,
            text="Xodus CLI Account (Download & Decrypt)",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 14, "bold"),
        ).pack(anchor="w", padx=20, pady=(16, 4))

        self.acc_status_lbl = tk.Label(
            acc_card,
            text="Checking login status...",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_UI, 13),
        )
        self.acc_status_lbl.pack(anchor="w", padx=20, pady=(4, 14))

        acc_btns = tk.Frame(acc_card, bg=COLORS["card"])
        acc_btns.pack(fill="x", padx=20, pady=(0, 18))

        self.login_btn = RoundedButton(
            acc_btns,
            text="Sign In with Microsoft",
            command=self._start_login,
            bg=COLORS["accent"],
            hover_bg=COLORS["accent_hover"],
            width=185,
            height=38,
            font=(FONT_UI, 12, "bold"),
            parent_bg=COLORS["card"],
        )
        self.login_btn.pack(side="left", padx=(0, 10))

        self.logout_btn = RoundedButton(
            acc_btns,
            text="Sign Out",
            command=self._start_logout,
            bg=COLORS["danger"],
            hover_bg=COLORS["danger_hover"],
            width=110,
            height=38,
            font=(FONT_UI, 12, "bold"),
            parent_bg=COLORS["card"],
        )
        self.logout_btn.pack(side="left", padx=(0, 10))

        RoundedButton(
            acc_btns,
            text="Refresh",
            command=self._refresh_account_status,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=95,
            height=38,
            font=(FONT_UI, 12),
            parent_bg=COLORS["card"],
        ).pack(side="left")

        # In-Game GDK RefreshToken Card
        tok_card = tk.Frame(
            page,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        tok_card.pack(fill="x", padx=28, pady=(0, 14))

        tk.Label(
            tok_card,
            text="In-Game GDK Session Token",
            bg=COLORS["card"],
            fg=COLORS["text"],
            font=(FONT_UI, 14, "bold"),
        ).pack(anchor="w", padx=20, pady=(16, 4))

        self.token_status_lbl = tk.Label(
            tok_card,
            text="",
            bg=COLORS["card"],
            fg=COLORS["muted"],
            font=(FONT_MONO, 11),
            anchor="w",
            justify="left",
        )
        self.token_status_lbl.pack(fill="x", padx=20, pady=(4, 14))

        tok_btns = tk.Frame(tok_card, bg=COLORS["card"])
        tok_btns.pack(fill="x", padx=20, pady=(0, 18))

        self.remove_token_btn = RoundedButton(
            tok_btns,
            text="Remove In-Game Sign-In",
            command=self._remove_refresh_token,
            bg=COLORS["danger"],
            hover_bg=COLORS["danger_hover"],
            width=195,
            height=36,
            font=(FONT_UI, 12, "bold"),
            parent_bg=COLORS["card"],
        )
        self.remove_token_btn.pack(side="left")

        return page

    # -----------------------------------------------------------------------
    # Page 5: CONSOLE
    # -----------------------------------------------------------------------

    def _build_console_page(self) -> tk.Frame:
        page = tk.Frame(self.content_area, bg=COLORS["bg"])

        head = tk.Frame(page, bg=COLORS["bg"])
        head.pack(fill="x", padx=28, pady=(22, 12))

        tk.Label(
            head,
            text="Console Output",
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=(FONT_UI, 20, "bold"),
        ).pack(side="left")

        ctrl = tk.Frame(head, bg=COLORS["bg"])
        ctrl.pack(side="right")

        self.console_save_log_btn = RoundedButton(
            ctrl,
            text="Save Last Game Log",
            command=self._save_last_game_log,
            bg=COLORS["blue"],
            hover_bg=COLORS["blue_hover"],
            width=155,
            height=32,
            font=(FONT_UI, 12, "bold"),
            parent_bg=COLORS["bg"],
        )
        self.console_save_log_btn.pack(side="left", padx=(0, 8))

        RoundedButton(
            ctrl,
            text="Copy Logs",
            command=self._copy_logs,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=96,
            height=32,
            font=(FONT_UI, 12),
            parent_bg=COLORS["bg"],
        ).pack(side="left", padx=(0, 8))

        RoundedButton(
            ctrl,
            text="Clear",
            command=self._clear_logs,
            bg=COLORS["secondary"],
            hover_bg=COLORS["secondary_hover"],
            width=76,
            height=32,
            font=(FONT_UI, 12),
            parent_bg=COLORS["bg"],
        ).pack(side="left")

        log_wrap = tk.Frame(
            page,
            bg=COLORS["input"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        log_wrap.pack(fill="both", expand=True, padx=28, pady=(0, 22))

        self.console_text = tk.Text(
            log_wrap,
            bg=COLORS["input"],
            fg="#CBD5E1",
            font=(FONT_MONO, 11),
            relief="flat",
            highlightthickness=0,
            bd=0,
            state="disabled",
            wrap="word",
            padx=12,
            pady=10,
        )
        csb = ttk.Scrollbar(
            log_wrap, orient="vertical", command=self.console_text.yview, style="Dark.Vertical.TScrollbar"
        )
        self.console_text.configure(yscrollcommand=csb.set)
        self.console_text.pack(side="left", fill="both", expand=True)
        csb.pack(side="right", fill="y")

        self.console_text.tag_configure("info", foreground="#93C5FD")
        self.console_text.tag_configure("ok", foreground="#6CE04D")
        self.console_text.tag_configure("warn", foreground="#FBBF24")
        self.console_text.tag_configure("err", foreground="#F87171")
        self.console_text.tag_configure("game", foreground="#CBD5E1")

        return page

    # -----------------------------------------------------------------------
    # Logging Helpers
    # -----------------------------------------------------------------------

    def log(self, message: str, tag: str = "info") -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {message}\n"

        def _append() -> None:
            for widget in (self.console_text, self.mini_log):
                widget.configure(state="normal")
                if widget is self.console_text:
                    widget.insert("end", line, tag)
                else:
                    widget.insert("end", line)
                # Keep memory bounded
                lines = int(widget.index("end-1c").split(".")[0])
                max_lines = 4000 if widget is self.console_text else 150
                if lines > max_lines:
                    widget.delete("1.0", f"{lines - max_lines}.0")
                if self.auto_scroll_logs:
                    widget.see("end")
                widget.configure(state="disabled")

        self._post(_append)

    def set_activity(self, text: str) -> None:
        self._post(lambda: self.activity_lbl.configure(text=text))

    def _clear_logs(self) -> None:
        for widget in (self.console_text, self.mini_log):
            widget.configure(state="normal")
            widget.delete("1.0", "end")
            widget.configure(state="disabled")

    def _copy_logs(self) -> None:
        text = self.console_text.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.set_activity("Copied console logs to clipboard.")

    def _refresh_last_log_ui(self) -> None:
        has_log = os.path.isfile(LAST_GAME_LOG_PATH) and os.path.getsize(LAST_GAME_LOG_PATH) > 0
        self.play_save_log_btn.set_enabled(has_log)
        self.console_save_log_btn.set_enabled(has_log)

    def _save_last_game_log(self) -> None:
        if not os.path.isfile(LAST_GAME_LOG_PATH):
            messagebox.showinfo(
                "No Game Log Yet",
                "No game log has been recorded yet. Launch Minecraft first.",
            )
            return

        stamp = self.last_game_started_at or time.strftime("%Y%m%d-%H%M%S")
        ver_part = f"-{self.last_game_version}" if self.last_game_version else ""
        default_name = f"mcpe-game-log{ver_part}-{stamp}.log"

        dest = filedialog.asksaveasfilename(
            title="Save Last Game Log",
            initialdir=os.path.join(HOME_DIR, "Desktop"),
            initialfile=default_name,
            defaultextension=".log",
            filetypes=[
                ("Log files", "*.log"),
                ("Text files", "*.txt"),
                ("All files", "*.*"),
            ],
        )
        if not dest:
            return
        try:
            shutil.copyfile(LAST_GAME_LOG_PATH, dest)
            self.log(f"Saved last game log to {dest}", "ok")
            self.set_activity(f"Saved last game log to {os.path.basename(dest)}.")
        except Exception as exc:
            messagebox.showerror("Save Failed", f"Could not save log file:\n{exc}")
            self.log(f"Failed to save last game log: {exc}", "err")

    # -----------------------------------------------------------------------
    # State Refresh
    # -----------------------------------------------------------------------

    def _refresh_all_state(self) -> None:
        self._refresh_settings_ui()
        self._refresh_bottle_ui()
        self._refresh_installed_versions()
        self._refresh_token_ui()
        self._refresh_last_log_ui()
        self._refresh_account_status()
        self._check_for_updates_async()

    def _populate_resolution_modes(self) -> None:
        self.available_modes = LIST_DISPLAY_MODES(low_res_only=False)
        self._res_label_to_spec = {"Native (No Change)": "native"}
        self._res_spec_to_label = {"native": "Native (No Change)"}

        labels = ["Native (No Change)"]
        low_res = [m for m in self.available_modes if not m["hidpi"]]
        hidpi = [m for m in self.available_modes if m["hidpi"]]
        for m in low_res + hidpi:
            labels.append(m["label"])
            self._res_label_to_spec[m["label"]] = m["spec"]
            self._res_spec_to_label[m["spec"]] = m["label"]

        saved_spec = self.settings.get("DISPLAY_RESOLUTION", "1920x1200")
        if saved_spec not in self._res_spec_to_label:
            custom_label = f"{saved_spec} (Custom)"
            labels.append(custom_label)
            self._res_label_to_spec[custom_label] = saved_spec
            self._res_spec_to_label[saved_spec] = custom_label

        self.res_combo.configure(values=labels)
        self.res_combo_var.set(self._res_spec_to_label.get(saved_spec, "Native (No Change)"))
        self.custom_res_var.set("" if saved_spec == "native" else saved_spec)

    def _on_resolution_selected(self, _event=None) -> None:
        label = self.res_combo_var.get()
        spec = self._res_label_to_spec.get(label, "native")
        self.settings["DISPLAY_RESOLUTION"] = spec
        SET_SETTING("DISPLAY_RESOLUTION", spec)
        self.custom_res_var.set("" if spec == "native" else spec)
        self._refresh_settings_ui()
        self.log(f"Display resolution set to {spec}", "ok")

    def _apply_custom_resolution(self) -> None:
        raw = self.custom_res_var.get().strip()
        if not raw or raw.lower() == "native":
            self.settings["DISPLAY_RESOLUTION"] = "native"
            SET_SETTING("DISPLAY_RESOLUTION", "native")
            self._populate_resolution_modes()
            self._refresh_settings_ui()
            self.log("Display resolution set to native (no change).", "ok")
            return

        parsed = parse_resolution_spec(raw)
        if not parsed:
            messagebox.showerror(
                "Invalid Resolution",
                f"'{raw}' is not valid.\nUse WxH (e.g. 1920x1200 or 2048x1280) or WxH@PWxPH.",
            )
            return

        w, h, pw, ph = parsed
        normalized = f"{w}x{h}" if (w == pw and h == ph) else f"{w}x{h}@{pw}x{ph}"
        known_specs = {m["spec"] for m in self.available_modes}
        if known_specs and normalized not in known_specs:
            if not messagebox.askyesno(
                "Unlisted Display Mode",
                f"macOS CoreGraphics does not advertise '{normalized}' for your current display.\n"
                "xres may not be able to switch to it.\n\nSave anyway?",
            ):
                return

        self.settings["DISPLAY_RESOLUTION"] = normalized
        SET_SETTING("DISPLAY_RESOLUTION", normalized)
        self._populate_resolution_modes()
        self._refresh_settings_ui()
        self.log(f"Custom display resolution set to {normalized}", "ok")

    def _on_wfusync_toggled(self, value: bool) -> None:
        self._set_bool_setting("WINEWFUSYNC", value)
        # Restart wineserver so WFUSync change takes effect cleanly
        if not (self.game_process and self.game_process.poll() is None):
            self._kill_wineserver()

    def _check_for_updates_async(self) -> None:
        selected = self.settings.get("VERSION", "")

        def worker() -> None:
            info = check_for_game_update(
                versions_url=GAME_VERSIONS_URL,
                versions_dir=VERSIONS_DIR,
                selected_version=selected or None,
                channel="release",
                timeout=8,
            )
            if not info:
                return

            def apply_update_info() -> None:
                self.update_info = info
                if info.get("catalog") and not self.remote_versions_data:
                    self.remote_versions_data = info["catalog"]
                    channels = [
                        k for k in self.remote_versions_data.keys()
                        if isinstance(self.remote_versions_data[k], dict)
                    ]
                    if "release" in channels:
                        channels.remove("release")
                        channels.insert(0, "release")
                    self.channel_combo.configure(values=channels or ["release"])
                    self.channel_var.set(channels[0] if channels else "release")
                    self._apply_remote_filter()
                if info.get("update_available"):
                    self._show_update_banner(info)
                else:
                    self._hide_update_banner()

            self._post(apply_update_info)

        threading.Thread(target=worker, daemon=True).start()

    def _show_update_banner(self, info: dict) -> None:
        latest = info.get("latest_version", "")
        current = info.get("newest_installed") or info.get("current_version") or "none"
        self.update_banner_lbl.configure(
            text=f"Version {latest} is available (installed: {current})."
        )
        if not self.update_banner.winfo_ismapped():
            self.update_banner.pack(
                fill="x", padx=28, pady=(0, 14), before=self.launch_card
            )
        self.log(f"Update available: Minecraft {latest} (installed: {current})", "warn")

    def _hide_update_banner(self) -> None:
        self.update_banner.pack_forget()

    def _start_update_from_banner(self) -> None:
        if not self.update_info:
            return
        latest = self.update_info.get("latest_version", "")
        url = self.update_info.get("latest_url", "")
        channel = self.update_info.get("channel", "release")
        if not latest or not url:
            self.show_tab("versions")
            self._fetch_remote_versions()
            return
        self._hide_update_banner()
        self.show_tab("versions")
        self._start_download_version(latest, channel, url)

    def _refresh_settings_ui(self) -> None:
        backend = self.settings.get("GRAPHICS_BACKEND", "d3dmetal")
        retina = self.settings.get("WINEMAC_RETINA_MODE", "0") == "1"
        hud = self.settings.get("MTL_HUD_ENABLED", "0") == "1"
        logs = self.settings.get("ENABLE_LOG", "0") == "1"
        wfusync = self.settings.get("WINEWFUSYNC", "1") == "1"
        avx = self.settings.get("ROSETTA_ADVERTISE_AVX", "1") == "1"
        res_spec = self.settings.get("DISPLAY_RESOLUTION", "1920x1200")

        if backend == "d3dmetal":
            self.btn_d3dmetal.set_colors(COLORS["accent"], COLORS["accent_hover"])
            self.btn_dxmt.set_colors(COLORS["secondary"], COLORS["secondary_hover"])
            self.backend_desc_lbl.configure(
                text=f"Runtime: {D3DMETAL_RUNTIME_DIR}  |  Upscaler: AMD  |  Spoofed GPU: RX 6800 XT"
            )
            self.play_backend_badge.configure(
                text="Backend: D3DMetal", bg=COLORS["accent_soft"], fg=COLORS["accent_text"]
            )
        else:
            self.btn_d3dmetal.set_colors(COLORS["secondary"], COLORS["secondary_hover"])
            self.btn_dxmt.set_colors(COLORS["accent"], COLORS["accent_hover"])
            self.backend_desc_lbl.configure(
                text=f"Runtime: {DXMT_RUNTIME_DIR}  |  DLL Overrides: dxgi,d3d10,d3d11,d3d12,winemetal=b"
            )
            self.play_backend_badge.configure(
                text="Backend: DXMT v0.80", bg="#1C2C46", fg="#93C5FD"
            )

        self.retina_switch.set(retina)
        self.wfusync_switch.set(wfusync)
        self.avx_switch.set(avx)
        self.hud_switch.set(hud)
        self.log_switch.set(logs)
        if res_spec in self._res_spec_to_label:
            self.res_combo_var.set(self._res_spec_to_label[res_spec])

        self.play_retina_badge.configure(
            text="Res: Retina" if retina else f"Res: {res_spec}",
            fg=COLORS["text"] if retina else COLORS["muted"],
        )
        self.play_wfusync_badge.configure(
            text=f"WFUSync: {'On' if wfusync else 'Off'}",
            bg=COLORS["accent_soft"] if wfusync else COLORS["card_alt"],
            fg=COLORS["accent_text"] if wfusync else COLORS["muted"],
        )
        self.play_hud_badge.configure(
            text=f"Metal HUD: {'On' if hud else 'Off'}",
            fg=COLORS["text"] if hud else COLORS["muted"],
        )

    def _refresh_bottle_ui(self) -> None:
        ready = bottle_is_ready()
        gi_count = count_game_input_files()
        total_gi = len(GAME_INPUT_FILES_NAME)
        wm_ok = winemetal_is_present()

        if self.bottle_busy:
            self.sb_bottle_dot.configure(fg=COLORS["warn"])
            self.sb_bottle_lbl.configure(text="Bottle: Updating...")
            self.play_bottle_badge.configure(text="Bottle: Updating...", fg=COLORS["warn"])
        elif ready:
            all_dlls = gi_count == total_gi and wm_ok
            self.sb_bottle_dot.configure(fg=COLORS["accent_text"] if all_dlls else COLORS["warn"])
            self.sb_bottle_lbl.configure(
                text=f"Bottle: Ready ({gi_count}/{total_gi} GI, WM {'OK' if wm_ok else 'Missing'})"
            )
            self.play_bottle_badge.configure(
                text="Bottle: Ready" if all_dlls else "Bottle: DLLs Auto-Fix",
                fg=COLORS["accent_text"] if all_dlls else COLORS["warn"],
            )
        else:
            self.sb_bottle_dot.configure(fg=COLORS["warn"])
            self.sb_bottle_lbl.configure(text="Bottle: Not initialized")
            self.play_bottle_badge.configure(
                text="Bottle: Will auto-init", fg=COLORS["warn"]
            )

        status_str = "Initialized" if ready else "Not initialized (will boot on first Play)"
        self.bottle_info_lbl.configure(
            text=(
                f"Prefix:        {WINEPREFIX}\n"
                f"Status:        {status_str}\n"
                f"GameInput:     {gi_count}/{total_gi} files in system32\n"
                f"winemetal.dll: {'Present' if wm_ok else 'Missing (auto-cloned on launch)'}"
            )
        )

    def _refresh_token_ui(self) -> None:
        exists = os.path.isfile(REFRESH_TOKEN_PATH)
        if exists:
            self.token_status_lbl.configure(
                text=f"Active token found at:\n{REFRESH_TOKEN_PATH}",
                fg=COLORS["accent_text"],
            )
            self.remove_token_btn.set_enabled(True)
        else:
            self.token_status_lbl.configure(
                text=f"No cached in-game token found ({REFRESH_TOKEN_PATH}).",
                fg=COLORS["muted"],
            )
            self.remove_token_btn.set_enabled(False)

    def _refresh_installed_versions(self) -> None:
        found = check_versions(VERSIONS_DIR) or []
        # Sort newest first using numeric version sorting
        found = sorted(found, key=_version_sort_key, reverse=True)
        self.installed_versions = found

        saved = self.settings.get("VERSION", "")
        if saved not in found:
            saved = found[0] if found else ""
            if saved:
                self.settings["VERSION"] = saved
                SET_SETTING("VERSION", saved)

        self.play_version_combo.configure(values=found if found else ["No versions installed"])
        self.play_version_var.set(saved if saved else "No versions installed")

        self.installed_listbox.delete(0, "end")
        for ver in found:
            st = get_version_status(os.path.join(VERSIONS_DIR, ver))
            marker = "★ " if ver == saved else "  "
            suffix = f"  [{st['label']}]"
            self.installed_listbox.insert("end", f"{marker}{ver}{suffix}")

        self._update_play_button_state()
        self._apply_remote_filter()

    def _refresh_account_status(self) -> None:
        def worker() -> None:
            try:
                output = check_login(XODUS_CLI)
            except Exception as exc:
                output = f"Error: {exc}"
            self._post(lambda: self._apply_account_status(output))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_account_status(self, output: str) -> None:
        if "Signed in as" in output:
            parts = output.split()
            account = parts[3] if len(parts) > 3 else output.strip()
            self.signed_in = True
            self.signed_account = account
            self.sb_account_dot.configure(fg=COLORS["accent_text"])
            self.sb_account_lbl.configure(text=account)
            self.acc_status_lbl.configure(
                text=f"Signed in as {account}", fg=COLORS["accent_text"]
            )
            self.login_btn.set_enabled(False)
            self.logout_btn.set_enabled(not self.auth_busy)
            self.quick_auth_btn.pack_forget()
        else:
            self.signed_in = False
            self.signed_account = ""
            self.sb_account_dot.configure(fg=COLORS["warn"])
            self.sb_account_lbl.configure(text="Not signed in")
            self.acc_status_lbl.configure(
                text="Not signed in (sign in to download & decrypt packages)",
                fg=COLORS["warn"],
            )
            self.login_btn.set_enabled(not self.auth_busy)
            self.logout_btn.set_enabled(False)
            self.quick_auth_btn.pack(side="left")

    def _update_play_button_state(self) -> None:
        running = self.game_process is not None and self.game_process.poll() is None
        if running:
            self.play_btn.set_text("●   RUNNING...")
            self.play_btn.set_enabled(False)
            self.stop_btn.set_enabled(True)
        elif self.bottle_busy:
            self.play_btn.set_text("BOOTING WINE...")
            self.play_btn.set_enabled(False)
            self.stop_btn.set_enabled(False)
        elif not self.installed_versions:
            self.play_btn.set_text("⬇   DOWNLOAD GAME")
            self.play_btn.set_colors(COLORS["blue"], COLORS["blue_hover"])
            self.play_btn.set_enabled(True)
            self.stop_btn.set_enabled(False)
        else:
            self.play_btn.set_text("▶   PLAY MINECRAFT")
            self.play_btn.set_colors(COLORS["accent"], COLORS["accent_hover"])
            self.play_btn.set_enabled(True)
            self.stop_btn.set_enabled(False)

    # -----------------------------------------------------------------------
    # Settings Actions
    # -----------------------------------------------------------------------

    def _set_backend(self, backend: str) -> None:
        self.settings["GRAPHICS_BACKEND"] = backend
        SET_SETTING("GRAPHICS_BACKEND", backend)
        self._refresh_settings_ui()
        self.log(f"Graphics backend set to {backend.upper()}", "ok")

    def _set_bool_setting(self, key: str, value: bool) -> None:
        val_str = "1" if value else "0"
        self.settings[key] = val_str
        SET_SETTING(key, val_str)
        self._refresh_settings_ui()
        self.log(f"Setting {key} = {val_str}", "info")

    def _on_play_version_selected(self, _event) -> None:
        ver = self.play_version_var.get()
        if ver in self.installed_versions:
            self.settings["VERSION"] = ver
            SET_SETTING("VERSION", ver)
            self._refresh_installed_versions()
            self.log(f"Selected version {ver}", "ok")

    # -----------------------------------------------------------------------
    # Wine Bottle Actions
    # -----------------------------------------------------------------------

    def _run_bottle_update(self, then_launch: bool = False) -> None:
        if self.bottle_busy:
            return
        self.bottle_busy = True
        self._refresh_bottle_ui()
        self._update_play_button_state()
        self.update_bottle_btn.set_enabled(False)
        self.set_activity("Initializing / updating Wine bottle (wineboot -u)...")
        self.log("Running wineboot -u...", "info")

        def worker() -> None:
            env = os.environ.copy()
            env["WINEPREFIX"] = WINEPREFIX
            try:
                proc = subprocess.Popen(
                    [WINEBOOT_BIN, "-u"],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                assert proc.stdout is not None
                for line in proc.stdout:
                    line = line.strip()
                    if line:
                        self.log(f"[wineboot] {line}", "game")
                rc = proc.wait()
                dll_res = sync_bottle_dlls()
                self.log(
                    f"wineboot finished (rc={rc}); cloned {len(dll_res['copied'])} missing DLLs "
                    f"(GameInput={'OK' if dll_res['gameinput_ok'] else 'MISSING'}, "
                    f"winemetal={'OK' if dll_res['winemetal_ok'] else 'MISSING'}).",
                    "ok" if rc == 0 else "warn",
                )
                if dll_res["missing_sources"]:
                    self.log(
                        f"Missing source DLLs: {', '.join(dll_res['missing_sources'])}",
                        "warn",
                    )
                ok = rc == 0 or bottle_is_ready()
            except Exception as exc:
                self.log(f"Failed to boot Wine prefix: {exc}", "err")
                ok = False

            def done() -> None:
                self.bottle_busy = False
                self.update_bottle_btn.set_enabled(True)
                self._refresh_bottle_ui()
                self._update_play_button_state()
                if ok:
                    self.set_activity("Wine bottle is ready.")
                    if then_launch:
                        self._launch_game()
                else:
                    self.set_activity("Wine bottle initialization failed. Check Console.")

            self._post(done)

        threading.Thread(target=worker, daemon=True).start()

    def _reinstall_game_input(self) -> None:
        if not bottle_is_ready():
            messagebox.showwarning(
                "Bottle Not Initialized",
                "Initialize the Wine bottle first before verifying DLLs.",
            )
            return
        res = sync_bottle_dlls()
        self._refresh_bottle_ui()
        if res["copied"]:
            self.log(f"Cloned missing DLLs into system32: {', '.join(res['copied'])}", "ok")
        else:
            self.log("All GameInput files and winemetal.dll are already present in system32.", "ok")
        if res["missing_sources"]:
            self.log(f"Missing source DLLs: {', '.join(res['missing_sources'])}", "warn")
        self.set_activity(
            f"DLL check: GameInput {'OK' if res['gameinput_ok'] else 'Missing'}, "
            f"winemetal.dll {'OK' if res['winemetal_ok'] else 'Missing'}."
        )

    def _kill_wineserver(self) -> None:
        env = os.environ.copy()
        env["WINEPREFIX"] = WINEPREFIX
        try:
            subprocess.run([WINESERVER_BIN, "-k"], env=env, capture_output=True, text=True)
            self.log("Sent kill signal to wineserver (-k).", "warn")
            self.set_activity("WineServer stopped.")
        except Exception as exc:
            self.log(f"Failed to kill wineserver: {exc}", "err")

    def _open_bottle_dir(self) -> None:
        target = WINEPREFIX if os.path.exists(WINEPREFIX) else DIR_PATH
        subprocess.Popen(["open", target])

    def _open_versions_dir(self) -> None:
        os.makedirs(VERSIONS_DIR, exist_ok=True)
        subprocess.Popen(["open", VERSIONS_DIR])

    # -----------------------------------------------------------------------
    # Game Launch & Process Monitoring
    # -----------------------------------------------------------------------

    def _on_play_clicked(self) -> None:
        if not self.installed_versions:
            self.show_tab("versions")
            if not self.remote_versions_data:
                self._fetch_remote_versions()
            return

        if not bottle_is_ready():
            self._run_bottle_update(then_launch=True)
            return

        # Verify GameInput + winemetal.dll on EVERY launch and clone if missing
        dll_res = sync_bottle_dlls()
        if dll_res["copied"]:
            self.log(
                f"Auto-cloned missing DLLs before launch: {', '.join(dll_res['copied'])}",
                "ok",
            )
        if dll_res["missing_sources"]:
            self.log(
                f"Warning: missing source DLLs: {', '.join(dll_res['missing_sources'])}",
                "warn",
            )
        self._refresh_bottle_ui()

        self._launch_game()

    def _launch_game(self) -> None:
        version = self.play_version_var.get()
        version_dir = os.path.join(VERSIONS_DIR, version)
        exe_path = os.path.join(version_dir, "Minecraft.Windows.exe")
        ver_status = get_version_status(version_dir)
        if not ver_status["ready"] or not os.path.isfile(exe_path):
            detail = ver_status.get("error") or ver_status["label"]
            messagebox.showerror(
                "Version Not Ready",
                f"Version {version} is not valid/ready ({ver_status['label']}).\n"
                f"Details: {detail}\n\n"
                "Open the Versions tab to re-download or resume installation.",
            )
            return

        # Belt-and-suspenders: ensure winemetal.dll & GameInput exist even on direct launch
        dll_res = sync_bottle_dlls()
        if dll_res["copied"]:
            self.log(f"Cloned missing DLLs: {', '.join(dll_res['copied'])}", "ok")
            self._refresh_bottle_ui()

        self._hide_device_code_banner()
        env = build_game_env(self.settings)
        backend = self.settings.get("GRAPHICS_BACKEND", "d3dmetal").upper()
        retina = self.settings.get("WINEMAC_RETINA_MODE", "0")
        mtl_hud = self.settings.get("MTL_HUD_ENABLED", "0")
        wfusync = self.settings.get("WINEWFUSYNC", "1")
        avx = self.settings.get("ROSETTA_ADVERTISE_AVX", "1")
        res_spec = self.settings.get("DISPLAY_RESOLUTION", "1920x1200")
        self.last_game_version = version
        self.last_game_started_at = time.strftime("%Y%m%d-%H%M%S")
        self.log(
            f"Launching Minecraft {version} via {backend} "
            f"(WFUSync={wfusync}, AVX={avx}, Res={'Retina' if retina == '1' else res_spec})...",
            "ok",
        )
        self.set_activity(f"Running Minecraft {version} ({backend})...")

        def worker() -> None:
            log_file = None
            try:
                os.makedirs(LOGS_DIR, exist_ok=True)
                log_file = open(LAST_GAME_LOG_PATH, "w", encoding="utf-8", errors="replace")
                log_file.write(
                    "=== MCPE Launcher — Game Log ===\n"
                    f"Started:    {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"Version:    {version}\n"
                    f"Backend:    {backend}\n"
                    f"Retina:     {retina}\n"
                    f"Resolution: {res_spec}\n"
                    f"WFUSync:    {wfusync}\n"
                    f"AVX:        {avx}\n"
                    f"Metal HUD:  {mtl_hud}\n"
                    f"Executable: {exe_path}\n"
                    "========================================\n"
                )
                log_file.flush()
                self._post(self._refresh_last_log_ui)
            except Exception as exc:
                self.log(f"Warning: could not open game log file: {exc}", "warn")
                log_file = None

            display_saved = None
            target_res = parse_resolution_spec(res_spec)
            if retina != "1" and target_res is not None:
                display_saved = GET_DISPLAY_MODE()
                if display_saved:
                    if not SET_DISPLAY_MODE(*target_res):
                        self.log(
                            f"Could not switch display to {res_spec}; keeping current resolution.",
                            "warn",
                        )
                        display_saved = None

            try:
                proc = subprocess.Popen(
                    [WINE_BIN, exe_path],
                    env=env,
                    cwd=version_dir,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                    bufsize=1,
                )
            except Exception as exc:
                if display_saved:
                    SET_DISPLAY_MODE(*display_saved)
                if log_file:
                    log_file.write(f"[LAUNCHER ERROR] Failed to start Wine: {exc}\n")
                    log_file.close()
                self.log(f"Failed to start Wine: {exc}", "err")
                self._post(lambda: self.set_activity(f"Launch error: {exc}"))
                return

            self.game_process = proc
            self._post(self._update_play_button_state)

            assert proc.stdout is not None
            try:
                for raw_line in proc.stdout:
                    line = raw_line.strip()
                    if not line:
                        continue
                    if log_file:
                        log_file.write(f"[{time.strftime('%H:%M:%S')}] {line}\n")
                        log_file.flush()
                    if self.settings.get("ENABLE_LOG", "0") == "1":
                        self.log(line, "game")
                    # Detect Microsoft in-game device sign-in link & code (same rule as cli.py)
                    if "https://www.microsoft.com/link" in line and "enter code" in line:
                        tokens = line.split()
                        code = tokens[-1].strip(".,;:'\"()[]") if tokens else ""
                        self.log(
                            f"Sign in to Play: https://www.microsoft.com/link  |  code: {code}",
                            "warn",
                        )
                        self._post(lambda c=code: self._show_device_code_banner(c))

                rc = proc.wait()
            finally:
                self.game_process = None
                if display_saved:
                    SET_DISPLAY_MODE(*display_saved)
                if log_file:
                    try:
                        log_file.write(
                            "========================================\n"
                            f"Ended:      {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                            f"Exit Code:  {proc.returncode}\n"
                        )
                        log_file.flush()
                        log_file.close()
                    except Exception:
                        pass

            self.log(f"Minecraft exited with code {rc}.", "info" if rc == 0 else "warn")

            def on_exit() -> None:
                self._update_play_button_state()
                self._refresh_token_ui()
                self._refresh_last_log_ui()
                self.set_activity(f"Game closed (exit code {rc}).")

            self._post(on_exit)

        threading.Thread(target=worker, daemon=True).start()

    def _stop_game(self) -> None:
        proc = self.game_process
        if proc and proc.poll() is None:
            self.log("Stopping Minecraft process...", "warn")
            try:
                proc.terminate()
            except Exception:
                pass
            self._kill_wineserver()

    def _show_device_code_banner(self, code: str) -> None:
        self.current_device_code = code
        self.device_code_lbl.configure(
            text=f"Go to https://www.microsoft.com/link   •   Code: {code}"
        )
        self.device_code_banner.pack(
            fill="x", padx=28, pady=(0, 16), before=self.launch_card
        )
        self.set_activity(f"In-game sign-in required — code: {code}")

    def _hide_device_code_banner(self) -> None:
        self.current_device_code = None
        self.device_code_banner.pack_forget()

    def _copy_device_code(self) -> None:
        if not self.current_device_code:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.current_device_code)
        self.set_activity(f"Copied sign-in code {self.current_device_code} to clipboard.")

    # -----------------------------------------------------------------------
    # Account Actions
    # -----------------------------------------------------------------------

    def _start_login(self) -> None:
        if self.auth_busy:
            return
        self.auth_busy = True
        self.login_btn.set_enabled(False)
        self.quick_auth_btn.set_enabled(False)
        self.set_activity("Signing in via xodus-cli (follow browser/prompt)...")
        self.log("Running xodus-cli login...", "info")

        def worker() -> None:
            try:
                proc = subprocess.Popen(
                    [XODUS_CLI, "login"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                assert proc.stdout is not None
                out_lines: list[str] = []
                for line in proc.stdout:
                    line = line.strip()
                    if line:
                        out_lines.append(line)
                        self.log(f"[xodus-cli] {line}", "info")
                proc.wait()
                combined = "\n".join(out_lines)
                failed = "Didn't log in" in combined or "failed to login" in combined
            except Exception as exc:
                self.log(f"Login error: {exc}", "err")
                failed = True

            def done() -> None:
                self.auth_busy = False
                self.quick_auth_btn.set_enabled(True)
                self._refresh_account_status()
                if failed:
                    self.set_activity("Login failed — try again.")
                else:
                    self.set_activity("Account status updated.")

            self._post(done)

        threading.Thread(target=worker, daemon=True).start()

    def _start_logout(self) -> None:
        if self.auth_busy:
            return
        self.auth_busy = True
        self.logout_btn.set_enabled(False)
        self.log("Running xodus-cli logout...", "info")

        def worker() -> None:
            try:
                res = subprocess.run([XODUS_CLI, "logout"], capture_output=True, text=True)
                if res.stdout.strip():
                    self.log(f"[xodus-cli] {res.stdout.strip()}", "info")
            except Exception as exc:
                self.log(f"Logout error: {exc}", "err")

            def done() -> None:
                self.auth_busy = False
                self._refresh_account_status()
                self.set_activity("Signed out.")

            self._post(done)

        threading.Thread(target=worker, daemon=True).start()

    def _remove_refresh_token(self) -> None:
        if not os.path.isfile(REFRESH_TOKEN_PATH):
            return
        if not messagebox.askyesno(
            "Remove In-Game Sign-In",
            "Delete the cached in-game Microsoft refresh token?\nYou will be asked to sign in again next time you launch Minecraft.",
        ):
            return
        try:
            os.remove(REFRESH_TOKEN_PATH)
            self.log("Removed in-game RefreshToken.json.", "ok")
            self.set_activity("Removed in-game sign-in token.")
        except Exception as exc:
            self.log(f"Failed to remove RefreshToken.json: {exc}", "err")
        self._refresh_token_ui()

    # -----------------------------------------------------------------------
    # Versions & Download Pipeline
    # -----------------------------------------------------------------------

    def _get_selected_installed_version(self) -> Optional[str]:
        sel = self.installed_listbox.curselection()
        if not sel:
            return None
        idx = sel[0]
        if 0 <= idx < len(self.installed_versions):
            return self.installed_versions[idx]
        return None

    def _select_installed_version(self) -> None:
        ver = self._get_selected_installed_version()
        if not ver:
            return
        self.settings["VERSION"] = ver
        SET_SETTING("VERSION", ver)
        self._refresh_installed_versions()
        self.log(f"Active game version set to {ver}.", "ok")
        self.set_activity(f"Selected version {ver}.")

    def _delete_installed_version(self) -> None:
        ver = self._get_selected_installed_version()
        if not ver:
            return
        if not messagebox.askyesno(
            "Delete Version",
            f"Permanently delete version {ver} from disk?",
        ):
            return
        target = os.path.join(VERSIONS_DIR, ver)
        try:
            shutil.rmtree(target)
            self.log(f"Deleted version {ver}.", "warn")
            self._refresh_installed_versions()
        except Exception as exc:
            messagebox.showerror("Delete Failed", str(exc))
            self.log(f"Failed to delete {ver}: {exc}", "err")

    def _fetch_remote_versions(self) -> None:
        self.fetch_versions_btn.set_enabled(False)
        self.dl_status_lbl.configure(text="Fetching version catalog from GitHub...")
        self.log(f"Fetching version catalog from {GAME_VERSIONS_URL}...", "info")

        def worker() -> None:
            try:
                resp = requests.get(GAME_VERSIONS_URL, timeout=15)
                resp.raise_for_status()
                data = resp.json()
                err = None
            except Exception as exc:
                data = {}
                err = str(exc)

            def done() -> None:
                self.fetch_versions_btn.set_enabled(True)
                if err:
                    self.dl_status_lbl.configure(text=f"Failed to fetch versions: {err}")
                    self.log(f"Failed to fetch version list: {err}", "err")
                    return
                self.remote_versions_data = data
                channels = [k for k in data.keys() if isinstance(data[k], dict)]
                if "release" in channels:
                    channels.remove("release")
                    channels.insert(0, "release")
                self.channel_combo.configure(values=channels or ["release"])
                self.channel_var.set(channels[0] if channels else "release")
                self._apply_remote_filter()
                count = len(data.get(self.channel_var.get(), {}))
                self.dl_status_lbl.configure(
                    text=f"Loaded {count} versions ({self.channel_var.get()}). Select one and click Download & Install."
                )
                self.log(f"Loaded {count} remote versions.", "ok")

            self._post(done)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_remote_filter(self) -> None:
        channel = self.channel_var.get()
        ver_dict = self.remote_versions_data.get(channel, {})
        query = self.version_search_var.get().strip().lower()
        versions = sorted(ver_dict.keys(), key=_version_sort_key, reverse=True)
        if query:
            versions = [v for v in versions if query in v.lower()]
        self.filtered_remote_versions = versions

        self.remote_listbox.delete(0, "end")
        installed_set = set(self.installed_versions)
        for v in versions:
            tag = "  [installed]" if v in installed_set else ""
            self.remote_listbox.insert("end", f"{v}{tag}")

    def _start_download_selected(self) -> None:
        if self.download_busy:
            return
        sel = self.remote_listbox.curselection()
        if not sel:
            messagebox.showinfo("No Version Selected", "Select a version from the list first.")
            return
        idx = sel[0]
        if idx >= len(self.filtered_remote_versions):
            return
        version = self.filtered_remote_versions[idx]
        channel = self.channel_var.get()
        urls = self.remote_versions_data.get(channel, {}).get(version, [])
        if not urls:
            messagebox.showerror("No URL", f"No download URL found for {version}.")
            return
        self._start_download_version(version, channel, urls[0])

    def _start_download_version(self, version: str, channel: str, url: str) -> None:
        if self.download_busy:
            return

        if not self.signed_in:
            if not messagebox.askyesno(
                "Not Signed In",
                "You are not signed in to xodus-cli. Decryption after download requires a signed-in account.\n\nContinue anyway?",
            ):
                return

        self.download_busy = True
        self.download_cancel_event.clear()
        self.download_btn.set_enabled(False)
        self.cancel_dl_btn.set_enabled(True)
        self.dl_progress.set(0.0)

        dest_dir = os.path.join(VERSIONS_DIR, version)
        prev_state = read_install_state(dest_dir)
        if prev_state and prev_state.get("status") != "complete":
            self.log(
                f"Resuming {version} from previous run (last: {prev_state.get('status')} at {prev_state.get('failed_step') or prev_state.get('step')})...",
                "warn",
            )
        else:
            self.log(f"Starting download for {version} ({channel})...", "info")

        def worker() -> None:
            def on_step(step_num: int, total_steps: int, step_key: str, label: str) -> None:
                step_base = {
                    "download": 0.0,
                    "extract": 0.80,
                    "decrypt": 0.90,
                    "validate": 0.96,
                }.get(step_key, 0.0)
                self._post(
                    lambda: (
                        self.dl_status_lbl.configure(
                            text=f"[{step_num}/{total_steps}] {label}"
                        ),
                        self.dl_progress.set(step_base),
                    )
                )

            def on_progress(done_bytes: int, total_bytes: int, rate: float) -> None:
                frac = (done_bytes / total_bytes) if total_bytes else 0.0
                # Map download progress into 0..80% of the overall install bar
                overall = frac * 0.80
                msg = (
                    f"[1/4] Downloading {version}: {frac * 100:5.1f}%  •  "
                    f"{done_bytes / 2**20:.1f} / {total_bytes / 2**20:.1f} MiB  •  "
                    f"{rate / 2**20:.1f} MiB/s"
                )
                self._post(
                    lambda m=msg, fr=overall: (
                        self.dl_status_lbl.configure(text=m),
                        self.dl_progress.set(fr),
                    )
                )

            def on_log(msg: str, level: str) -> None:
                self.log(msg, level)

            try:
                install_game_version(
                    xodus_cli=XODUS_CLI,
                    version=version,
                    url=url,
                    versions_dir=VERSIONS_DIR,
                    delete_archive=self.delete_msixvc_after_install,
                    on_step=on_step,
                    on_progress=on_progress,
                    on_log=on_log,
                    cancel_event=self.download_cancel_event,
                )
                SET_SETTING("VERSION", version)
                self.settings["VERSION"] = version

                def on_success() -> None:
                    self.dl_progress.set(1.0)
                    self.dl_status_lbl.configure(
                        text=f"Installed {version} successfully! ({VALID_MARKER_NAME} written, set as active)"
                    )
                    self.set_activity(f"Installed Minecraft {version}.")
                    self._refresh_installed_versions()
                    self._check_for_updates_async()

                self._post(on_success)

            except InterruptedError as exc:
                self.log(str(exc), "warn")
                self._post(
                    lambda: (
                        self.dl_progress.set(0.0),
                        self.dl_status_lbl.configure(
                            text=f"Cancelled (state saved in {INSTALL_STATE_NAME} — click Download again to resume)."
                        ),
                        self._refresh_installed_versions(),
                    )
                )
            except Exception as exc:
                self.log(
                    f"Install failed: {exc} (details in {os.path.join(dest_dir, INSTALL_LOG_NAME)})",
                    "err",
                )
                self._post(
                    lambda e=str(exc): (
                        self.dl_status_lbl.configure(
                            text=f"Error: {e} (resume supported via {INSTALL_STATE_NAME})"
                        ),
                        self._refresh_installed_versions(),
                    )
                )
            finally:

                def cleanup() -> None:
                    self.download_busy = False
                    self.download_btn.set_enabled(True)
                    self.cancel_dl_btn.set_enabled(False)

                self._post(cleanup)

        threading.Thread(target=worker, daemon=True).start()

    def _cancel_download(self) -> None:
        self.download_cancel_event.set()
        self.dl_status_lbl.configure(text="Cancelling download...")

    # -----------------------------------------------------------------------
    # App Shutdown
    # -----------------------------------------------------------------------

    def _on_close(self) -> None:
        if self.download_busy:
            if not messagebox.askyesno(
                "Download In Progress",
                "A download/install is currently running. Cancel and quit?",
            ):
                return
            self.download_cancel_event.set()
        if self.game_process and self.game_process.poll() is None:
            if not messagebox.askyesno(
                "Game Running",
                "Minecraft is still running. Close the launcher anyway? (The game will stay open unless stopped.)",
            ):
                return
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    app = MCPELauncherApp(root)
    app.log(f"MCPE Launcher initialized ({DIR_PATH})", "ok")
    root.mainloop()


if __name__ == "__main__":
    main()
