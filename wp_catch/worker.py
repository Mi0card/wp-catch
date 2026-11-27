import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from packaging.version import Version

from . import store
from .catalog import fetch_catalog
from .download import SignInRequired, browser, download


def notify(title, message):
    if shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", "--app-name=WP Catch", title, message], timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass


def check(download_requested=False, scheduled=False):
    with store.lock():
        state = store.load()
        folder = Path(state["folder"]).expanduser()
        sections = {}
        errors = {}
        for section in dict.fromkeys(row["section"] for row in state["plugins"]):
            try:
                listings = fetch_catalog(section)
                entries = {}
                for item in listings:
                    entries.setdefault(item.name, set()).add(item.version)
                sections[section] = entries
            except Exception as exc:
                errors[section] = str(exc)

        pending = []
        for row in state["plugins"]:
            section = row["section"]
            if section in errors:
                row["status"] = f"Check failed · {errors[section]}"
                continue
            versions = sections[section].get(row["name"], set())
            if len(versions) != 1:
                row["status"] = "Listing not found" if not versions else "Multiple versions listed"
                continue
            row["latest"] = versions.pop()
            latest = Version(row["latest"])
            downloaded = Version(row["downloaded"]) if row["downloaded"] else None
            if downloaded is not None and not (folder / row["slug"] / f"{downloaded}.zip").is_file():
                row["downloaded"] = ""
                downloaded = None
            if downloaded is None or latest > downloaded:
                row["status"] = "Download pending"
                pending.append(row)
            else:
                row["status"] = "Downloaded" if latest == downloaded else "Local version is newer"

        state["last_check"] = datetime.now().astimezone().isoformat(timespec="seconds")
        store.save(state)
        if pending and (download_requested or (scheduled and state["auto_download"])):
            download_pending(state, pending, folder, scheduled)
        return len(pending), len(errors)


def download_pending(state, pending, folder, scheduled):
    try:
        with browser(headless=True) as context:
            for index, row in enumerate(pending):
                try:
                    download(context, row, folder)
                except SignInRequired as exc:
                    for remaining in pending[index:]:
                        remaining["status"] = str(exc)
                    store.save(state)
                    break
                except Exception as exc:
                    row["status"] = f"Download failed · {str(exc).splitlines()[0]}"
                    store.save(state)
                    continue
                row["downloaded"] = row["latest"]
                row["status"] = "Downloaded"
                store.save(state)
                if scheduled:
                    notify("Plugin ZIP downloaded", f"{row['slug']} {row['latest']}")
    except Exception as exc:
        for row in pending:
            if row["status"] == "Download pending":
                row["status"] = f"Could not use Chromium · {str(exc).splitlines()[0]}"
        store.save(state)
