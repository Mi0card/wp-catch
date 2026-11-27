import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from .catalog import THEME_SECTION

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "wp-catch"
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "wp-catch"
STATE = CONFIG / "watchlist.json"
PLUGIN_SECTION = "WordPress plugins"


def subfolder_name(value):
    name = value.strip()
    if name in {".", ".."} or any(char in "/\\|" or ord(char) < 32 for char in name):
        raise ValueError("Use a single subfolder name.")
    return name


def plugin(name, slug="", section=PLUGIN_SECTION, subfolder=""):
    return {
        "name": name, "slug": slug, "section": section, "subfolder": subfolder_name(subfolder),
        "latest": "", "downloaded": "", "status": "Waiting for check",
    }


def listing_key(row):
    return row["section"], row["name"]


def download_root(state, *, theme=False):
    plugins = Path(state["folder"]).expanduser()
    if theme:
        return Path(state.get("theme_folder") or plugins / "Themes").expanduser()
    return plugins


def listing_root(state, row, *, previous=False):
    if previous:
        return Path(row.get("downloaded_root", state["folder"])).expanduser()
    return download_root(state, theme=row["section"] == THEME_SECTION)


def archive_folder(root, row, *, previous=False):
    group = row.get("subfolder", "")
    if previous:
        group = row.get("downloaded_subfolder", group)
    return root / subfolder_name(group) / row["slug"]


def load():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {
        "folder": str(Path.home() / "Downloads" / "WP Catch"),
        "auto_download": False,
        "last_check": "",
        "plugins": [
            plugin("Elementor - Elementor Pro Pagebuilder WordPress Plugin", "elementor-pro"),
            plugin("Crocoblock - JetEngine Elementor WordPress Plugin", "jet-engine"),
            plugin("Crocoblock - JetSmartFilters Elementor WordPress Plugin", "jet-smart-filters"),
        ],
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
    with (CONFIG / "work.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("WP Catch is busy. Wait for the current operation to finish.") from exc
        yield
