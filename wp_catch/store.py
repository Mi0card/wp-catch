import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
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
        "name": name, "slug": slug, "section": section, "subfolder": subfolder_name(subfolder),
        "download_folder": download_folder, "latest": "", "downloaded": "", "status": "Waiting for check",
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
    state.setdefault("history", []).append({
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "name": row["name"],
        "section": row["section"],
        "version": version,
        "action": action,
    })


def load():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {
        "folder": str(Path.home() / "Downloads" / "WP Catch"),
        "auto_download": False,
        "last_check": "",
        "plugins": [],
    }


def save(state):
    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=CONFIG, delete=False)
    path = Path(temporary.name)
    try:
        with temporary:
            json.dump(state, temporary, indent=2, ensure_ascii=False)
            temporary.write("\n")
        path.replace(STATE)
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
