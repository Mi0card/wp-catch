import argparse
import json
import shutil
import subprocess
import sys
from getpass import getpass
from pathlib import Path

from . import store
from .catalog import CATALOGS, catalog_names, match_import


def configure_timer(enable):
    if sys.platform == "win32":
        from .windows import task

        task("enable" if enable else "disable", store.schedule_hours(store.load()))
        return
    if shutil.which("systemctl") is None:
        raise RuntimeError("The background timer requires systemd.")
    units = store.CONFIG.parent / "systemd" / "user"
    if not enable:
        command = ["systemctl", "--user", "disable", "--now", "wp-catch.timer"]
    else:
        units.mkdir(parents=True, exist_ok=True)
        # Escape systemd specifiers and environment expansion in the executable path.
        executable = json.dumps(sys.executable.replace("%", "%%").replace("$", "$$"), ensure_ascii=False)
        (units / "wp-catch.service").write_text(
            "[Unit]\nDescription=Check the WP Catch watchlist\n\n"
            f"[Service]\nType=oneshot\nExecStart={executable} -m wp_catch --scheduled\n",
            encoding="utf-8",
        )
        interval = store.schedule_hours(store.load())
        calendar = "daily" if interval == 24 else f"*-*-* 00/{interval}:00:00"
        (units / "wp-catch.timer").write_text(
            "[Unit]\nDescription=Check GPLDL on a schedule\n\n"
            f"[Timer]\nOnCalendar={calendar}\nPersistent=true\n\n"
            "[Install]\nWantedBy=timers.target\n",
            encoding="utf-8",
        )
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, timeout=15)
        subprocess.run(["systemctl", "--user", "enable", "wp-catch.timer"], check=True, timeout=15)
        command = ["systemctl", "--user", "restart", "wp-catch.timer"]
    subprocess.run(command, check=True, timeout=15)


def download_reporter(cancel_file):
    from .download import DownloadCancelled

    last = None

    def report(row, index, count, received, total):
        nonlocal last
        if cancel_file.exists():
            raise DownloadCancelled
        percent = min(100, received * 100 // total) if total else None
        if last != (index, percent):
            last = (index, percent)
            print(json.dumps([store.listing_key(row), row["latest"], index, count, percent]), flush=True)

    return report


def main():
    parser = argparse.ArgumentParser(
        prog="wp-catch", description="Watch GPLDL for WordPress plugin and theme updates."
    )
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true", help="Check watched versions")
    actions.add_argument("--download", action="store_true", help="Check and download pending ZIPs")
    actions.add_argument("--scheduled", action="store_true", help="Run one background check")
    actions.add_argument("--account-status", action="store_true", help=argparse.SUPPRESS)
    actions.add_argument("--timer-status", action="store_true", help=argparse.SUPPRESS)
    actions.add_argument("--sign-out", action="store_true", help="Forget the local GPLDL session")
    actions.add_argument("--sign-in", action="store_true", help="Sign in to GPLDL and save the session")
    actions.add_argument("--match-import", action="store_true", help=argparse.SUPPRESS)
    actions.add_argument("--catalog", choices=CATALOGS, help=argparse.SUPPRESS)
    actions.add_argument("--enable-timer", action="store_true", help="Enable or update scheduled checks")
    actions.add_argument("--disable-timer", action="store_true", help="Disable background checks")
    parser.add_argument("--listing", nargs=2, metavar=("CATALOG", "NAME"), help=argparse.SUPPRESS)
    parser.add_argument("--progress", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.listing and not (args.check or args.download):
        parser.error("--listing requires --check or --download")
    try:
        if args.enable_timer or args.disable_timer:
            configure_timer(args.enable_timer)
        elif args.timer_status:
            from .windows import task

            print(task("status"))
        elif args.sign_out:
            from .session import SESSION_FILE

            with store.lock():
                SESSION_FILE.unlink(missing_ok=True)
            print("Signed out.")
        elif args.match_import:
            print(json.dumps(match_import(sys.stdin.buffer.read().decode("utf-8"))))
        elif args.catalog:
            print(json.dumps(catalog_names(args.catalog)))
        elif args.account_status:
            from .session import account_is_signed_in

            print("Signed in" if account_is_signed_in() else "Signed out")
        elif args.sign_in:
            from .session import sign_in

            if sys.stdin.isatty():
                username = input("GPLDL username or email: ")
                password = getpass("GPLDL password: ")
            else:
                username, password = json.load(sys.stdin)
            with store.lock():
                sign_in(username, password)
            print("Signed in to GPLDL. You can now download pending ZIPs.")
        elif args.check or args.download or args.scheduled:
            from .worker import check

            key = tuple(args.listing) if args.listing else None
            from .download import DownloadCancelled

            report = download_reporter(args.progress) if args.progress else None
            try:
                pending, saved, errors = check(args.download, args.scheduled, key, progress=report)
            except DownloadCancelled:
                print("Download cancelled. Completed ZIPs have been kept.", file=sys.stderr)
                return 0
            if sys.stdout is None and sys.stderr is None:
                return int(bool(errors))
            print(
                f"Checked the watchlist. {saved} downloaded, {pending - saved} pending, {errors} error(s).",
                file=sys.stderr if report else sys.stdout,
            )
            return int(bool(errors))
        else:
            from .gui import run

            return run()
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
