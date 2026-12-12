import shutil
import subprocess
import sys
from datetime import datetime

from packaging.version import Version

from . import store
from .catalog import fetch_catalog
from .download import DownloadCancelled, PremiumRequired, download
from .maintenance import fingerprint
from .session import Session, SignInRequired, account_is_signed_in
from .store import PREMIUM_REQUIRED


def notify(title, message):
    if sys.platform == "win32":
        from .windows import notify as windows_notify

        windows_notify(title, message)
    elif shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", "--app-name=WP Catch", title, message], timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass


def check(download_requested=False, scheduled=False, listing_key=None, *, progress=None):
    with store.lock():
        state = store.load()
        rows = state["plugins"]
        if listing_key is not None:
            rows = [row for row in rows if store.listing_key(row) == listing_key]
            if not rows:
                raise ValueError("This listing is no longer on the watchlist.")
        wants_download = download_requested or (scheduled and state["auto_download"])
        session = Session()
        expired = False
        if rows and session.signed_in:
            try:
                expired = not account_is_signed_in(session)
            except (OSError, ValueError):
                # An unavailable account page does not invalidate a working session.
                pass
        sections = {}
        errors = {}
        for section in dict.fromkeys(row["section"] for row in rows):
            try:
                listings = fetch_catalog(section, session=session if session.signed_in and not expired else None)
                entries = {}
                for item in listings:
                    entries.setdefault(item.name, set()).add(item)
                sections[section] = entries
            except Exception as exc:
                errors[section] = str(exc)

        force_download = download_requested and listing_key is not None
        pending = []
        fresh = []
        for row in rows:
            store.reconcile_download(state, row)
            section = row["section"]
            if section in errors:
                row["status"] = f"Check failed · {errors[section]}"
                continue
            versions = sections[section].get(row["name"], set())
            if len(versions) != 1:
                row["status"] = "Listing not found" if not versions else "Multiple versions listed"
                continue
            listing = versions.pop()
            latest = Version(listing.version)
            previous = row["latest"]
            if not previous or Version(previous) != latest:
                row["file_id"] = fingerprint(store.downloaded_archive(state, row))
                store.record_history(state, row, "Version detected", listing.version)
            row["latest"] = listing.version
            denied = session.saved_at is not None and row.get("premium_denied_at") == session.saved_at
            restricted = listing.premium and (not listing.download_url or not session.signed_in or expired)
            row["premium_required"] = restricted or denied
            downloaded = Version(row["downloaded"]) if row["downloaded"] else None
            if downloaded is None or latest > downloaded or (force_download and latest == downloaded):
                if restricted or (denied and not force_download):
                    row["status"] = PREMIUM_REQUIRED
                elif expired:
                    row["status"] = "Sign in again · GPLDL session expired"
                elif listing.download_url:
                    if previous != listing.version or row["status"] != "Download pending":
                        fresh.append(row)
                    row["status"] = "Download pending"
                    pending.append((row, listing))
                else:
                    row["status"] = "Download link unavailable"
            else:
                row["status"] = "Downloaded" if latest == downloaded else "Local version is newer"

        if listing_key is None:
            state["last_check"] = datetime.now().astimezone().isoformat(timespec="seconds")
        store.save(state)
        saved = 0
        if pending and wants_download:
            saved = download_pending(session, state, pending, scheduled, force=force_download, progress=progress)
        if scheduled:
            updates = [r["name"] for r in fresh if r["status"] == "Download pending"]
            if updates:
                notify(f"WP Catch · {len(updates)} pending", ", ".join(updates)[:220])
            if saved:
                notify("WP Catch", f"{saved} ZIP(s) downloaded")
        waiting = sum(row["status"] == "Download pending" for row, _ in pending)
        failed = sum(
            row["status"] not in {"Download pending", "Downloaded", PREMIUM_REQUIRED} for row, _ in pending
        )
        unavailable = sum(
            row["status"]
            in {
                "Listing not found",
                "Multiple versions listed",
                "Download link unavailable",
                "Sign in again · GPLDL session expired",
            }
            for row in rows
        )
        return waiting + saved, saved, len(errors) + failed + unavailable


def download_pending(session, state, pending, scheduled, *, force=False, progress=None):
    saved = 0
    for index, (row, listing) in enumerate(pending, 1):

        def report(received, total, row=row, index=index):
            progress(row, index, len(pending), received, total)

        if progress:
            report(0, 0)
        try:
            folder = store.listing_root(state, row)
            occupied = {
                (
                    store.archive_group(
                        store.listing_root(state, other, previous=previous), other, previous=previous
                    ).resolve(),
                    other["slug"],
                )
                for other in state["plugins"]
                if other is not row and other["slug"]
                for previous in (False, True)
                if not previous or other["downloaded"]
            }
            slug, fetched = download(
                session,
                row,
                folder,
                listing.download_url,
                occupied,
                force=force,
                premium=listing.premium,
                progress=report if progress else None,
            )
        except DownloadCancelled:
            raise
        except PremiumRequired:
            row["premium_denied_at"] = session.saved_at
            row["premium_required"] = True
            row["status"] = PREMIUM_REQUIRED
        except SignInRequired as exc:
            row["status"] = str(exc)
        except Exception as exc:
            row["status"] = f"Download failed · {exc}"
        else:
            row.pop("premium_denied_at", None)
            row["premium_required"] = False
            if (
                fetched
                and row.get("file_id")
                and row["downloaded"]
                and Version(row["downloaded"]) < Version(row["latest"])
            ):
                row.setdefault("older_zips", {})[row["downloaded"]] = row["file_id"]
            row["slug"] = slug
            row["downloaded_root"] = str(folder)
            row["downloaded_subfolder"] = row.get("subfolder", "")
            row["downloaded"] = row["latest"]
            row["downloaded_layout"] = "flat"
            row["status"] = "Downloaded"
            if fetched:
                row["file_id"] = fingerprint(store.downloaded_archive(state, row))
                store.record_history(state, row, "ZIP downloaded", row["downloaded"])
            saved += 1

        store.save(state)
    return saved
