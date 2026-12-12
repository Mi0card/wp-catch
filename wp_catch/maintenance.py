"""Portable watchlists and conservative cleanup of superseded downloads."""

import json
from pathlib import Path

from packaging.version import Version

from . import store


def export_list(state):
    return (
        json.dumps(
            {
                "format": "wp-catch/1",
                "folders": {s: str(store.download_root(state, s)) for s in store.DOWNLOAD_FOLDER_KEYS},
                "plugins": [
                    {key: row.get(key, "") for key in ("section", "name", "subfolder", "download_folder")}
                    for row in state["plugins"]
                ],
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )


def parse_list(data, include_paths):
    obj = json.loads(data)
    if not isinstance(obj, dict) or obj.get("format") != "wp-catch/1" or not isinstance(obj.get("plugins"), list):
        raise ValueError("Choose a WP Catch watchlist export.")
    roots = {}
    if include_paths:
        folders = obj.get("folders")
        if not isinstance(folders, dict) or set(folders) != set(store.DOWNLOAD_FOLDER_KEYS):
            raise ValueError("Invalid catalog folders.")
        for section, folder in folders.items():
            if not isinstance(folder, str) or not Path(folder).is_absolute() or "\0" in folder:
                raise ValueError("Invalid folder. Try importing without absolute paths.")
            roots[section] = folder
    rows = []
    for item in obj["plugins"]:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(k), str) for k in ("name", "section", "subfolder", "download_folder")
        ):
            raise ValueError("Invalid listing.")
        rows.append(
            store.plugin(
                item["name"],
                section=item["section"],
                subfolder=item["subfolder"],
                download_folder=item["download_folder"] if include_paths else "",
            )
        )
    store.validate(dict(plugins=rows, folder="unused", last_check="", auto_download=False))
    return roots, rows


def merge(state, roots, rows):
    known = {store.listing_key(row) for row in state["plugins"]}
    for section, folder in roots.items():
        store.set_download_root(state, section, folder)
    state["plugins"].extend(row for row in rows if store.listing_key(row) not in known)


def fingerprint(path):
    if path and not path.is_symlink() and path.is_file():
        st = path.stat()
        return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]
    return None


def cleanup_candidates(state):
    current = {store.downloaded_archive(state, row) for row in state["plugins"]}
    result = {}
    for row in state["plugins"]:
        latest = store.downloaded_archive(state, row)
        if not latest or not row.get("file_id") or fingerprint(latest) != row["file_id"]:
            continue
        for version, identity in row.get("older_zips", {}).items():
            if Version(version) >= Version(row["downloaded"]):
                continue
            path = latest.with_name(store.archive_name(row["slug"], Version(version)))
            if identity and path not in current and fingerprint(path) == identity:
                result[path] = identity
    return result
