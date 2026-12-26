#!/usr/local/bin/python3
from pick import pick
from setting import *
from utls import *
import os
import subprocess

DIR_PATH = GET_DIR_PATH()

HOME_DIR = os.environ["HOME"]
DIST_DIR = os.path.join(DIR_PATH, "dist")
BIN_DIR = os.path.join(DIST_DIR, "bin")
WINEPREFIX = os.path.join(DIR_PATH, "bottle")
VERSIONS_DIR = os.path.join(DIR_PATH, "version")
GAME_INPUT_FILES = os.path.join(DIST_DIR, "x64")
MCPE_GDK_DIR = os.path.join(HOME_DIR, ".mcpe-gdk")
DXMT_RUNTIME_DIR = os.path.join(DIR_PATH, "dxmt", "v0.80")
D3DMETAL_RUNTIME_DIR = os.path.join(DIR_PATH, "d3dmetal", "gptk")
REFRESH_TOKEN_PATH = os.path.join(MCPE_GDK_DIR, "RefreshToken.json")
GAME_VERSIONS_URL = "https://raw.githubusercontent.com/MinecraftBedrockArchiver/GdkLinks/master/urls.json"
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

DEFAULT_SETTINGS = {
    "GRAPHICS_BACKEND": "d3dmetal",
    "WINEMAC_RETINA_MODE": "0",
    "DISPLAY_RESOLUTION": "1920x1200",
    "MTL_HUD_ENABLED": "0",
    "ENABLE_LOG": "0",
    "WINEWFUSYNC": "1",
    "ROSETTA_ADVERTISE_AVX": "1",
}

_UPDATE_INFO_CACHE = None
_UPDATE_CHECKED = False


def get_settings() -> dict:
    raw = READ_SETTINGS()
    if not isinstance(raw, dict) or raw.get("status") == -1:
        data = {}
    else:
        data = {k: str(v) for k, v in raw.items() if k not in ("status", "error")}
    for key, default_val in DEFAULT_SETTINGS.items():
        if key not in data:
            data[key] = default_val
            SET_SETTING(key, default_val)
    return data


def ensure_bottle_ready(verbose: bool = True) -> dict:
    """Initialize bottle if missing, and verify GameInput + winemetal.dll on EVERY launch."""
    user_reg = os.path.join(WINEPREFIX, "user.reg")
    if not os.path.isfile(user_reg):
        if verbose:
            print("Initializing Wine bottle (wineboot -u)...")
        env = os.environ.copy()
        env["WINEPREFIX"] = WINEPREFIX
        subprocess.run([WINEBOOT_BIN, "-u"], env=env)

    res = ensure_bottle_dlls(
        wineprefix=WINEPREFIX,
        game_input_dir=GAME_INPUT_FILES,
        dxmt_runtime_dir=DXMT_RUNTIME_DIR,
        dist_dir=DIST_DIR,
        game_input_files=GAME_INPUT_FILES_NAME,
    )
    if verbose:
        if res["copied"]:
            print(f"[Bottle] Cloned missing DLLs into system32: {', '.join(res['copied'])}")
        if res["missing_sources"]:
            print(f"[Bottle] Warning: missing source DLLs: {', '.join(res['missing_sources'])}")
    return res


def get_update_info(selected_version: str = "", force: bool = False):
    global _UPDATE_INFO_CACHE, _UPDATE_CHECKED
    if not _UPDATE_CHECKED or force:
        _UPDATE_CHECKED = True
        _UPDATE_INFO_CACHE = check_for_game_update(
            versions_url=GAME_VERSIONS_URL,
            versions_dir=VERSIONS_DIR,
            selected_version=selected_version or None,
            channel="release",
            timeout=6,
        )
    return _UPDATE_INFO_CACHE


def Play(WINEPREFIX_PATH: str, WINE_COMMAND: str, GAME_EXE_PATH: str):
    settings = get_settings()

    # Check & clone GameInput + winemetal.dll on every launch
    ensure_bottle_ready(verbose=True)

    version_dir = os.path.dirname(GAME_EXE_PATH)
    ver_status = get_version_status(version_dir)
    if not ver_status["ready"]:
        print(f"Warning: Selected version is not ready ({ver_status['label']}).")
        if ver_status.get("error"):
            print(f"  Last error: {ver_status['error']}")
        input("Press Enter to return to menu...")
        cli()
        return

    env = build_wine_env(
        settings=settings,
        wineprefix=WINEPREFIX_PATH,
        d3dmetal_runtime_dir=D3DMETAL_RUNTIME_DIR,
        dxmt_runtime_dir=DXMT_RUNTIME_DIR,
        wineserver_bin=WINESERVER_BIN,
    )

    high_res = settings.get("WINEMAC_RETINA_MODE", "0")
    enable_log = settings.get("ENABLE_LOG", "0")
    res_spec = settings.get("DISPLAY_RESOLUTION", "1920x1200")

    display_mode = None
    target_res = parse_resolution_spec(res_spec)
    if high_res != "1" and target_res is not None:
        display_mode = GET_DISPLAY_MODE()
        if display_mode:
            ok = SET_DISPLAY_MODE(*target_res)
            if not ok:
                print(f"[Display] Could not switch to {res_spec}; keeping current display mode.")
                display_mode = None

    print(
        f"Launching {os.path.basename(version_dir)} "
        f"[{settings['GRAPHICS_BACKEND'].upper()} | WFUSync={settings['WINEWFUSYNC']} | "
        f"AVX={settings['ROSETTA_ADVERTISE_AVX']} | Res={'Retina' if high_res == '1' else res_spec}]"
    )

    try:
        process = subprocess.Popen(
            [WINE_COMMAND, GAME_EXE_PATH],
            env=env,
            cwd=version_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            bufsize=1,
        )
        assert process.stdout is not None
        for line in process.stdout:
            line = line.strip()
            if not line:
                continue
            if enable_log == "1":
                print(line)
            if "https://www.microsoft.com/link" in line and "enter code" in line:
                code = line.split()[-1].strip(".,;:'\"()[]")
                print(
                    f"\nSign in to Play:\n"
                    f"  https://www.microsoft.com/link\n"
                    f"  enter code: {code}\n"
                )
        process.wait()
    finally:
        if display_mode:
            SET_DISPLAY_MODE(*display_mode)


def Account_Settings():
    login_status = check_login(XODUS_CLI)
    if "Signed in as" in login_status:
        signed_account = login_status.split()[3]
        main_title = f"Minecraft Bedrock Launcher\nSigned as: {signed_account}"
        main_list = ["Logout"]
    else:
        main_title = "Minecraft Bedrock Launcher\nSigned as: Not signed in"
        main_list = ["Login"]
    if os.path.exists(REFRESH_TOKEN_PATH):
        main_list.append("Remove in-Game Signin")
    main_list.append("Back")
    main_option, _ = pick(main_list, main_title)
    if main_option == "Login":
        login(XODUS_CLI)
        Account_Settings()
    elif main_option == "Logout":
        logout(XODUS_CLI)
        Account_Settings()
    elif main_option == "Remove in-Game Signin":
        os.remove(REFRESH_TOKEN_PATH)
        Account_Settings()
    elif main_option == "Back":
        Setting()


def Resolution_Settings():
    settings = get_settings()
    current_res = settings.get("DISPLAY_RESOLUTION", "1920x1200")
    modes = LIST_DISPLAY_MODES(low_res_only=False)

    options = ["Native (Do Not Change Display Mode)"]
    specs = ["native"]

    # Put 1x (low-res) modes first for performance, then HiDPI modes
    low_res = [m for m in modes if not m["hidpi"]]
    hidpi = [m for m in modes if m["hidpi"]]
    for m in low_res + hidpi:
        marker = "  [active]" if m["spec"] == current_res else ""
        options.append(f"{m['label']}{marker}")
        specs.append(m["spec"])

    options.append("Custom Resolution (Enter WxH)...")
    specs.append("__custom__")
    options.append("Back")
    specs.append("__back__")

    title = (
        "Select Display Resolution (used when High Res / Retina Mode is OFF)\n"
        f"Current setting: {current_res}\n"
        "Tip: 1x modes like 1920x1200 or 2048x1280 give much higher FPS at 120Hz."
    )
    _, idx = pick(options, title)
    chosen = specs[idx]

    if chosen == "__back__":
        Graphics_Settings()
        return

    if chosen == "__custom__":
        print("\nEnter custom resolution as WxH (e.g. 1920x1200 or 2048x1280)")
        print("or WxH@PWxPH for HiDPI (e.g. 1512x982@3024x1964). Leave empty to cancel:")
        raw = input("> ").strip()
        if not raw:
            Resolution_Settings()
            return
        parsed = parse_resolution_spec(raw)
        if not parsed:
            print(f"Invalid format: '{raw}'. Expected WxH (e.g. 2048x1280).")
            input("Press Enter to continue...")
            Resolution_Settings()
            return
        valid_specs = {m["spec"] for m in modes}
        normalized = f"{parsed[0]}x{parsed[1]}" if (parsed[0] == parsed[2] and parsed[1] == parsed[3]) else f"{parsed[0]}x{parsed[1]}@{parsed[2]}x{parsed[3]}"
        if valid_specs and normalized not in valid_specs:
            print(
                f"Warning: {normalized} is not advertised by macOS CoreGraphics on this display "
                "(xres may not be able to switch to it)."
            )
            confirm = input("Save anyway? [y/N]: ").strip().lower()
            if confirm != "y":
                Resolution_Settings()
                return
        SET_SETTING("DISPLAY_RESOLUTION", normalized)
        Graphics_Settings()
        return

    SET_SETTING("DISPLAY_RESOLUTION", chosen)
    Graphics_Settings()


def Graphics_Settings():
    settings = get_settings()
    high_res = settings["WINEMAC_RETINA_MODE"]
    mtl_hud = settings["MTL_HUD_ENABLED"]
    backend = settings["GRAPHICS_BACKEND"]
    wfusync = settings["WINEWFUSYNC"]
    avx = settings["ROSETTA_ADVERTISE_AVX"]
    res_spec = settings["DISPLAY_RESOLUTION"]

    main_title = (
        "Minecraft Bedrock Launcher — Graphics & Performance\n"
        f"Graphics Backend:       {backend.upper()}\n"
        f"High Res (Retina) Mode: {high_res == '1'}\n"
        f"Custom Resolution:      {res_spec}\n"
        f"WFUSync (Perf):         {wfusync == '1'}\n"
        f"Rosetta AVX (Perf):     {avx == '1'}\n"
        f"Metal HUD:              {mtl_hud == '1'}"
    )
    main_list = [
        f"Graphics Backend ({backend.upper()})",
        f"High Res (Retina) Mode ({'ON' if high_res == '1' else 'OFF'})",
        f"Display Resolution ({res_spec})",
        f"WFUSync Userspace Sync ({'ON' if wfusync == '1' else 'OFF'})",
        f"Rosetta Advertise AVX ({'ON' if avx == '1' else 'OFF'})",
        f"Metal Performance HUD ({'ON' if mtl_hud == '1' else 'OFF'})",
        "Back",
    ]
    _, idx = pick(main_list, main_title)
    if idx == 0:
        SET_SETTING("GRAPHICS_BACKEND", "dxmt" if backend == "d3dmetal" else "d3dmetal")
        Graphics_Settings()
    elif idx == 1:
        SET_SETTING("WINEMAC_RETINA_MODE", "0" if high_res == "1" else "1")
        Graphics_Settings()
    elif idx == 2:
        Resolution_Settings()
    elif idx == 3:
        new_val = "0" if wfusync == "1" else "1"
        SET_SETTING("WINEWFUSYNC", new_val)
        # Restart wineserver so WFUSync change takes effect immediately
        env = os.environ.copy()
        env["WINEPREFIX"] = WINEPREFIX
        subprocess.run([WINESERVER_BIN, "-k"], env=env, capture_output=True)
        Graphics_Settings()
    elif idx == 4:
        SET_SETTING("ROSETTA_ADVERTISE_AVX", "0" if avx == "1" else "1")
        Graphics_Settings()
    elif idx == 5:
        SET_SETTING("MTL_HUD_ENABLED", "0" if mtl_hud == "1" else "1")
        Graphics_Settings()
    else:
        Setting()


def Game_Version_Settings():
    main_list = ["Select Version", "Download / Resume Version", "Check for Game Update", "Back"]
    settings = get_settings()
    last_version = settings.get("VERSION", "")
    if not last_version:
        last_version = "No Game Version Found"
        main_list.remove("Select Version")
    main_title = f"Minecraft Bedrock Launcher\nSelected Version: {last_version}"
    main_option, _ = pick(main_list, main_title)
    if main_option == "Select Version":
        select_version(Game_Version_Settings)
    elif main_option == "Download / Resume Version":
        Download(Game_Version_Settings)
    elif main_option == "Check for Game Update":
        print("Checking for updates...")
        info = get_update_info(selected_version=settings.get("VERSION", ""), force=True)
        if not info:
            print("Could not reach update server.")
            input("Press Enter to continue...")
        elif info["update_available"]:
            print(
                f"New update available: {info['latest_version']} "
                f"(current: {info['current_version'] or 'none'})"
            )
            ans = input(f"Download and install {info['latest_version']} now? [Y/n]: ").strip().lower()
            if ans in ("", "y", "yes"):
                Download(Game_Version_Settings, target_version=info["latest_version"], catalog=info["catalog"])
                return
        else:
            print(f"You are up to date (latest: {info['latest_version']}).")
            input("Press Enter to continue...")
        Game_Version_Settings()
    elif main_option == "Back":
        Setting()


def Setting():
    settings = get_settings()
    enable_log = settings["ENABLE_LOG"]
    main_title = "Minecraft Bedrock Launcher — Settings"
    main_list = [
        "Account Settings",
        "Graphics & Performance Settings",
        "Game Version Settings",
        "Update Bottle & Verify DLLs",
        f"Verbose Logs (disables WINEDEBUG=-all): {'True' if enable_log == '1' else 'False'}",
        "Back",
        "Quit",
    ]
    main_option, _ = pick(main_list, main_title)
    if main_option == "Account Settings":
        Account_Settings()
    elif main_option == "Graphics & Performance Settings":
        Graphics_Settings()
    elif main_option == "Game Version Settings":
        Game_Version_Settings()
    elif main_option == "Update Bottle & Verify DLLs":
        print("Updating bottle (wineboot -u)...")
        env = os.environ.copy()
        env["WINEPREFIX"] = WINEPREFIX
        subprocess.run([WINEBOOT_BIN, "-u"], env=env)
        ensure_bottle_ready(verbose=True)
        input("Press Enter to continue...")
        Setting()
    elif main_option.startswith("Verbose Logs"):
        SET_SETTING("ENABLE_LOG", "0" if enable_log == "1" else "1")
        Setting()
    elif main_option == "Back":
        cli()
    elif main_option == "Quit":
        Quit()


def select_version(back):
    versions = check_versions(VERSIONS_DIR)
    if versions:
        versions = list(reversed(versions))
        labels = []
        for v in versions:
            st = get_version_status(os.path.join(VERSIONS_DIR, v))
            labels.append(f"{v}  [{st['label']}]")
        labels.append("Back")
        _, idx = pick(labels, "Select Game Version:")
        if idx < len(versions):
            chosen = versions[idx]
            st = get_version_status(os.path.join(VERSIONS_DIR, chosen))
            if not st["ready"]:
                print(f"\nVersion {chosen} is incomplete: {st['label']}")
                if st.get("error"):
                    print(f"  Error: {st['error']}")
                ans = input("Resume/repair download for this version now? [Y/n]: ").strip().lower()
                if ans in ("", "y", "yes"):
                    Download(back, target_version=chosen)
                    return
            else:
                SET_SETTING("VERSION", chosen)
        back()
    else:
        print("No Game Version Found")
        back()


def Download(back, target_version: str = "", catalog=None):
    data = catalog if isinstance(catalog, dict) else get_versions_list(GAME_VERSIONS_URL)
    if not isinstance(data, dict):
        print("Failed to fetch remote version list.")
        input("Press Enter to continue...")
        back()
        return

    if not target_version:
        available_versions = sorted(
            sort_versions_numbers(data, "release"),
            key=version_sort_key,
            reverse=True,
        )
        installed_map = {}
        for v in check_versions(VERSIONS_DIR) or []:
            installed_map[v] = get_version_status(os.path.join(VERSIONS_DIR, v))["label"]

        labels = []
        for v in available_versions:
            tag = f"  [{installed_map[v]}]" if v in installed_map else ""
            labels.append(f"{v}{tag}")
        labels.append("Back")

        _, idx = pick(labels, "Select Game Version to Download / Resume:")
        if idx >= len(available_versions):
            back()
            return
        version_option = available_versions[idx]
    else:
        version_option = target_version

    version_url = get_version_url(GAME_VERSIONS_URL, version_option, "release", catalog=data)
    if not isinstance(version_url, str) or not version_url:
        print(f"Could not find download URL for {version_option}.")
        input("Press Enter to continue...")
        back()
        return

    dest_dir = os.path.join(VERSIONS_DIR, version_option)
    prev_state = read_install_state(dest_dir)

    print("\n" + "=" * 60)
    print(f"  Minecraft Bedrock Installer  •  v{version_option}")
    print(f"  Target: {dest_dir}")
    if prev_state and prev_state.get("status") != "complete":
        print(
            f"  Resuming previous install (last status: {prev_state.get('status')} "
            f"at step '{prev_state.get('failed_step') or prev_state.get('step')}')"
        )
    print("=" * 60)

    def on_step(step_num: int, total_steps: int, step_key: str, label: str):
        print(f"\n[{step_num}/{total_steps}] {label}")

    def on_log(msg: str, level: str):
        if level in ("ok", "warn", "err"):
            prefix = {"ok": "  ✓ ", "warn": "  ! ", "err": "  ✗ "}[level]
            print(f"{prefix}{msg}")

    try:
        install_game_version(
            xodus_cli=XODUS_CLI,
            version=version_option,
            url=version_url,
            versions_dir=VERSIONS_DIR,
            delete_archive=True,
            on_step=on_step,
            on_progress=None,  # uses built-in sleek CLI progress bar
            on_log=on_log,
        )
        SET_SETTING("VERSION", version_option)
        print("\n" + "=" * 60)
        print(f"  ✓ Minecraft {version_option} is ready! (.valid created)")
        print("=" * 60)
        # Refresh update cache since we just installed a version
        get_update_info(selected_version=version_option, force=True)
    except KeyboardInterrupt:
        print("\nDownload interrupted. Progress saved in .install_state.json — select this version again to resume.")
    except Exception as exc:
        print(f"\n✗ Install failed: {exc}")
        print(f"  Step state saved in: {os.path.join(dest_dir, INSTALL_STATE_NAME)}")
        print(f"  Install log saved in: {os.path.join(dest_dir, INSTALL_LOG_NAME)}")
        print("  Re-selecting this version will resume from the last completed step.")

    input("\nPress Enter to continue...")
    back()


def Quit():
    print("Quit")
    exit(0)


def cli():
    settings = get_settings()
    login_status = check_login(XODUS_CLI)
    if "Signed in as" in login_status:
        signed_account = login_status.split()[3]
        signed_status = True
    else:
        signed_account = ""
        signed_status = False

    selected_ver = settings.get("VERSION", "")
    ready_versions = check_versions(VERSIONS_DIR, ready_only=True) or []
    if selected_ver and not get_version_status(os.path.join(VERSIONS_DIR, selected_ver))["ready"]:
        selected_ver = ready_versions[-1] if ready_versions else ""
    if not selected_ver and ready_versions:
        selected_ver = ready_versions[-1]
        SET_SETTING("VERSION", selected_ver)

    # Check for newer game update once per session
    update_info = get_update_info(selected_version=selected_ver)
    update_notice = ""
    if update_info and update_info.get("update_available"):
        update_notice = (
            f"\n⚡ NEW UPDATE AVAILABLE: {update_info['latest_version']} "
            f"(installed: {update_info['newest_installed'] or 'none'})"
        )

    if selected_ver:
        ver_status = get_version_status(os.path.join(VERSIONS_DIR, selected_ver))
        main_list = ["Play"]
        if update_info and update_info.get("update_available"):
            main_list.append(f"Update to {update_info['latest_version']}")
        main_list.extend(["Settings", "Quit"])

        acct_line = f"Signed in as: {signed_account}" if signed_status else "Signed in as: Not signed in"
        main_title = (
            "Minecraft Bedrock Launcher\n"
            f"Selected Version: {selected_ver} [{ver_status['label']}]\n"
            f"{acct_line}\n"
            f"Backend: {settings['GRAPHICS_BACKEND'].upper()} | "
            f"WFUSync: {'ON' if settings['WINEWFUSYNC'] == '1' else 'OFF'} | "
            f"Res: {'Retina' if settings['WINEMAC_RETINA_MODE'] == '1' else settings['DISPLAY_RESOLUTION']}"
            f"{update_notice}"
        )
        main_option, _ = pick(main_list, main_title)
        if main_option == "Play":
            Play(
                WINEPREFIX,
                WINE_BIN,
                os.path.join(VERSIONS_DIR, selected_ver, "Minecraft.Windows.exe"),
            )
        elif main_option.startswith("Update to "):
            Download(
                cli,
                target_version=update_info["latest_version"],
                catalog=update_info["catalog"],
            )
        elif main_option == "Settings":
            Setting()
        elif main_option == "Quit":
            Quit()
    else:
        if signed_status:
            main_title = f"Minecraft Bedrock Launcher\nSigned in as: {signed_account}{update_notice}"
            main_list = ["Download", "Settings", "Quit"]
        else:
            main_title = f"Minecraft Bedrock Launcher{update_notice}"
            main_list = ["Login", "Settings", "Quit"]
        main_option, _ = pick(main_list, main_title)
        if main_option == "Login":
            login(XODUS_CLI)
            cli()
        elif main_option == "Download":
            Download(cli)
        elif main_option == "Settings":
            Setting()
        elif main_option == "Quit":
            Quit()


if __name__ == "__main__":
    cli()
