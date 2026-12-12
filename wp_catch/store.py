import json
import os
import re
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from packaging.version import Version

from .catalog import THEME_SECTION, WOOCOMMERCE_SECTION

if os.name == "nt":
    import msvcrt

    CONFIG = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "WP Catch"
    DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "WP Catch"
else:
    import fcntl

    CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "wp-catch"
    DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "wp-catch"

STATE = CONFIG / "watchlist.json"
PREMIUM_REQUIRED = "Premium GPLDL membership required"
PLUGIN_SECTION = "WordPress plugins"
DOWNLOAD_FOLDER_KEYS = {
    PLUGIN_SECTION: "folder",
    THEME_SECTION: "theme_folder",
    WOOCOMMERCE_SECTION: "woocommerce_folder",
}
SCHEDULE_INTERVALS = (1, 2, 3, 4, 6, 8, 12, 24)


def schedule_hours(state):
    hours = state.get("schedule_hours", 6)
    return hours if hours in SCHEDULE_INTERVALS else 6


def subfolder_name(value):
    name = value.strip()
    if name in {".", ".."} or any(char in "/\\|" or ord(char) < 32 for char in name):
        raise ValueError("Use a single subfolder name.")
    return name


def plugin(name, slug="", section=PLUGIN_SECTION, subfolder="", *, download_folder=""):
    download_folder = download_folder.strip()
    if download_folder:
        try:
            path = Path(download_folder).expanduser()
        except RuntimeError as exc:
            raise ValueError("Enter a full download folder path.") from exc
        if not path.is_absolute() or "\0" in str(path):
            raise ValueError("Enter a full download folder path.")
        download_folder = str(path)
    return {
        "name": name,
        "slug": slug,
        "section": section,
        "subfolder": subfolder_name(subfolder),
        "download_folder": download_folder,
        "latest": "",
        "downloaded": "",
        "status": "Waiting for check",
    }


def listing_key(row):
    return row["section"], row["name"]


def download_root(state, section):
    plugins = Path(state["folder"]).expanduser()
    fallback = plugins / "Themes" if section == THEME_SECTION else plugins
    return Path(state.get(DOWNLOAD_FOLDER_KEYS[section]) or fallback).expanduser()


def listing_root(state, row, *, previous=False):
    if previous:
        return Path(row.get("downloaded_root", state["folder"])).expanduser()
    override = row.get("download_folder")
    return Path(override) if override else download_root(state, row["section"])


def set_download_root(state, section, folder):
    for row in state["plugins"]:
        if row["downloaded"]:
            row.setdefault("downloaded_root", str(listing_root(state, row, previous=True)))
    if section == PLUGIN_SECTION:
        state.setdefault("theme_folder", str(download_root(state, THEME_SECTION)))
    state[DOWNLOAD_FOLDER_KEYS[section]] = folder


def archive_group(root, row, *, previous=False):
    group = row.get("subfolder", "")
    if previous:
        group = row.get("downloaded_subfolder", group)
    return root / subfolder_name(group)


def archive_name(slug, version):
    return f"{slug}-{version}.zip"


def downloaded_archive(state, row):
    if not row["downloaded"] or not row["slug"]:
        return None
    version = Version(row["downloaded"])
    slug = row["slug"]
    group = archive_group(listing_root(state, row, previous=True), row, previous=True)
    flat = group / archive_name(slug, version)
    if flat.is_file():
        return flat
    if row.get("downloaded_layout") != "flat":
        legacy = group / slug / f"{version}.zip"
        if legacy.is_file():
            return legacy
    return None


def reconcile_download(state, row):
    if row["downloaded"] and downloaded_archive(state, row) is None:
        row["downloaded"] = ""
        if row["status"] in {"Downloaded", "Local version is newer"}:
            if row.get("premium_required"):
                row["status"] = PREMIUM_REQUIRED
            else:
                row["status"] = "Download pending" if row["latest"] else "Waiting for check"


def record_history(state, row, action, version):
    history = state.setdefault("history", [])
    history.append(
        {
            "date": datetime.now(UTC).isoformat(timespec="seconds"),
            "name": row["name"],
            "section": row["section"],
            "version": version,
            "action": action,
        }
    )
    del history[:-5000]


def validate(state):
    if not isinstance(state, dict) or not isinstance(state.get("plugins"), list):
        raise ValueError("Invalid watchlist structure.")
    if not isinstance(state.get("auto_download"), bool):
        raise ValueError("Invalid automatic download setting.")
    if not isinstance(state.get("last_check"), str):
        raise ValueError("Invalid check date.")
    if state["last_check"]:
        datetime.fromisoformat(state["last_check"])
    for key in DOWNLOAD_FOLDER_KEYS.values():
        folder = state.get(key, "")
        if not isinstance(folder, str) or (key == "folder" and not folder) or "\x00" in folder:
            raise ValueError("Invalid catalog folder.")
    seen = set()
    for row in state["plugins"]:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(k, ""), str)
            for k in (
                "section",
                "name",
                "slug",
                "latest",
                "downloaded",
                "status",
                "subfolder",
                "downloaded_subfolder",
                "download_folder",
                "downloaded_root",
            )
        ):
            raise ValueError("Invalid watchlist entry.")
        if not row.get("name") or row.get("section") not in DOWNLOAD_FOLDER_KEYS or listing_key(row) in seen:
            raise ValueError("Unknown or duplicate listing.")
        seen.add(listing_key(row))
        older = row.get("older_zips", {})
        if not isinstance(older, dict):
            raise ValueError("Invalid archive history.")
        for version in older:
            Version(version)
        for key in ("slug", "latest", "downloaded"):
            row.setdefault(key, "")
        row.setdefault("status", "Waiting for check")
        if row["slug"] and not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", row["slug"]):
            raise ValueError("Invalid WordPress folder.")
        for key in ("latest", "downloaded"):
            if row[key]:
                Version(row[key])
        for key in ("subfolder", "downloaded_subfolder"):
            subfolder_name(row.get(key, ""))
    history = state.get("history", [])
    if not isinstance(history, list):
        raise ValueError("Invalid history.")
    for event in history:
        if not isinstance(event, dict) or not all(
            isinstance(event.get(k), str) for k in ("name", "section", "date", "version", "action")
        ):
            raise ValueError("Invalid history entry.")
        datetime.fromisoformat(event["date"])
        Version(event["version"])
    return state


def load():
    backup = STATE.with_suffix(".json.bak")
    if STATE.exists() or backup.exists():
        try:
            return validate(json.loads(STATE.read_text(encoding="utf-8")))
        except (ValueError, FileNotFoundError) as exc:
            try:
                return validate(json.loads(backup.read_text(encoding="utf-8")))
            except (ValueError, FileNotFoundError):
                raise ValueError("Watchlist and backup unavailable. Check " + str(STATE)) from exc
    return {
        "folder": str(Path.home() / "Downloads" / "WP Catch"),
        "auto_download": False,
        "last_check": "",
        "plugins": [],
    }


def save(state):
    validate(state)
    data = json.dumps(state, indent=2, ensure_ascii=False) + "\n"
    atomic_write(STATE, data)
    atomic_write(STATE.with_suffix(".json.bak"), data)


def atomic_write(destination, data):
    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False)
    path = Path(temporary.name)
    try:
        with temporary:
            temporary.write(data)
        path.replace(destination)
    finally:
        path.unlink(missing_ok=True)


@contextmanager
def lock():
    CONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (CONFIG / "work.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError) as exc:
            raise RuntimeError("WP Catch is busy. Wait for the current operation to finish.") from exc
        yield
