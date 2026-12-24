"""Settings and history, kept as two small JSON files in %APPDATA%\\MediaConverter."""
import json
import os
import winreg
from pathlib import Path

HISTORY_LIMIT = 200


def _file(name):
    return Path(os.environ["APPDATA"]) / "MediaConverter" / name


def load(name, kind):
    """Return the stored value, or an empty one if it is missing or damaged."""
    try:
        data = json.loads(_file(name).read_text("utf-8"))
        return data if isinstance(data, kind) else kind()
    except (OSError, ValueError):
        return kind()


def save(name, data):
    path = _file(name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=1, ensure_ascii=False), "utf-8")
        temp.replace(path)
    except OSError:
        pass  # never let a read-only profile break a conversion


def default_output():
    """MediaConverter inside the user's Downloads folder, wherever Windows has put it."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows"
                            r"\CurrentVersion\Explorer\User Shell Folders") as key:
            value, _ = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")
        downloads = Path(os.path.expandvars(value))
    except OSError:
        downloads = Path.home() / "Downloads"
    return downloads / "MediaConverter"
