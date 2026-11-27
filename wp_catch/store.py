import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "wp-catch"
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "wp-catch"
STATE = CONFIG / "watchlist.json"
PLUGIN_SECTION = "WordPress plugins"


def plugin(name, slug, section=PLUGIN_SECTION):
    return {"name": name, "slug": slug, "section": section, "latest": "", "downloaded": "", "status": "Waiting for check"}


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
            raise RuntimeError("WP Catch is busy. Close the sign-in window or wait for the check to finish.") from exc
        yield
