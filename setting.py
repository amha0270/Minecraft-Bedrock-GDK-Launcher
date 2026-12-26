import os


def GET_DIR_PATH() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def READ_SETTINGS() -> dict:
    this_dir = GET_DIR_PATH()
    settings_path = os.path.join(this_dir, "settings.txt")
    try:
        with open(settings_path, "r", encoding="utf-8") as f:
            content = f.read()
        if not content.strip():
            return {"status": -1, "error": "No Settings Setted"}
        settings = {}
        for line in content.splitlines():
            line = line.strip()
            if not line or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key in ("status", "error"):
                continue
            settings[key] = value.strip()
        if not settings:
            return {"status": -1, "error": "No Settings Setted"}
        return settings
    except FileNotFoundError:
        return {"status": -1, "error": "Settings File Not Found"}


def SET_SETTING(KEY: str, VALUE) -> int:
    settings = READ_SETTINGS()
    if not isinstance(settings, dict) or settings.get("status") == -1:
        settings = {}
    else:
        settings = {
            k: v for k, v in settings.items() if k not in ("status", "error")
        }
    settings[str(KEY)] = str(VALUE)
    this_dir = GET_DIR_PATH()
    settings_path = os.path.join(this_dir, "settings.txt")
    with open(settings_path, "w", encoding="utf-8") as f:
        for k, v in settings.items():
            f.write(f"{k}={v}\n")
    return 0
