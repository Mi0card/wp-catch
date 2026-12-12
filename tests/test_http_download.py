import io
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs
from zipfile import ZipFile

from wp_catch import catalog, session, store, worker

NAME = "Fixture Plugin"
SECTION = "WordPress plugins"


class GPLDLFixture(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def reply(self, status, body=b"", headers=()):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/sign-in/":
            self.reply(
                200,
                b"""
                <form method="post" action="/wp-login.php">
                  <input name="log"><input type="password" name="pwd">
                  <input type="hidden" name="redirect_to" value="/account/">
                  <input type="checkbox" name="rememberme" value="forever">
                </form>
            """,
                [("Set-Cookie", "fixture_test=1; Path=/")],
            )
        elif self.path == "/account/":
            authenticated = "wordpress_logged_in_fixture=member" in self.headers.get("Cookie", "")
            if authenticated and not self.server.expired:
                self.reply(200, b'<html><body class="page logged-in">Account</body></html>')
            else:
                self.reply(200, b'<html><body class="page">Sign in</body></html>')
        elif self.path == "/catalog/":
            authenticated = "wordpress_logged_in_fixture=member" in self.headers.get("Cookie", "")
            path = "/protected-download/" if authenticated else "/memberships/"
            version = self.server.version
            link = (
                '<a href="/donations/">Donate</a>'
                if self.server.donation_button and authenticated
                else f'<a href="{path}">Download</a>'
            )
            if self.server.custom_link:
                link = self.server.custom_link
            category = '<span itemprop="category" content="Special-Gifts"></span>' if self.server.premium else ""
            self.reply(
                200,
                f"""
                <div class="gpldlitem" data-sortname="{NAME}">
                  <span class="toggle" itemprop="name" content="Fixture"></span>
                  <div class="inf">
                    <span itemprop="productID" content="old">{version}</span>
                    {link}
                  </div>
                  {category}
                </div>
            """.encode(),
            )
        elif self.path == "/donations/":
            self.server.donation_hits += 1
            self.reply(200, b"<html>Donate</html>")
        elif self.path == "/protected-download/":
            self.server.downloads += 1
            if self.server.redirect_to_donate:
                self.reply(302, headers=[("Location", "/donations/")])
            elif self.server.expired:
                self.reply(302, headers=[("Location", "/sign-in/")])
            else:
                self.reply(302, headers=[("Location", "/asset/")])
        elif self.path == "/asset/":
            data = io.BytesIO()
            version = self.server.archive_version or self.server.version
            with ZipFile(data, "w") as archive:
                if self.server.theme:
                    archive.writestr("fixture/style.css", f"/*\nTheme Name: Fixture\nVersion: {version}\n*/")
                else:
                    archive.writestr(
                        "fixture/main.php", f"<?php\n/*\nPlugin Name: Fixture\nVersion: {version}\n*/"
                    )
            self.reply(200, data.getvalue(), [("Content-Type", "application/zip")])
        else:
            self.reply(404)

    def do_POST(self):
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if (
            self.path != "/wp-login.php"
            or form
            != {
                "log": ["member"],
                "pwd": ["fixture-password"],
                "rememberme": ["forever"],
                "redirect_to": ["/account/"],
            }
            or "fixture_test=1" not in self.headers.get("Cookie", "")
        ):
            self.reply(403)
            return
        self.reply(
            302,
            headers=[
                ("Set-Cookie", "wordpress_logged_in_fixture=member; Path=/"),
                ("Location", "/account/"),
            ],
        )


class HTTPDownloadTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), GPLDLFixture)
        self.server.version = "1.2.7.1"
        self.server.archive_version = None
        self.server.expired = False
        self.server.theme = False
        self.server.downloads = 0
        self.server.premium = False
        self.server.donation_button = False
        self.server.donation_hits = 0
        self.server.custom_link = ""
        self.server.redirect_to_donate = False
        runner = threading.Thread(target=self.server.serve_forever, daemon=True)
        runner.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(runner.join)
        self.addCleanup(self.server.shutdown)
        base = f"http://127.0.0.1:{self.server.server_port}"

        def local(url):
            return url.startswith(base + "/")

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.folder = root / "packages"
        self.session_file = root / "data" / "session.cookies"
        for target, value in (
            (
                "wp_catch.catalog.CATALOGS",
                {
                    section: base + "/catalog/"
                    for section in (SECTION, catalog.THEME_SECTION, catalog.WOOCOMMERCE_SECTION)
                },
            ),
            ("wp_catch.catalog.is_gpldl_url", local),
            ("wp_catch.session.is_gpldl_url", local),
            ("wp_catch.session.is_https_url", local),
            ("wp_catch.session.SIGN_IN", base + "/sign-in/"),
            ("wp_catch.session.ACCOUNT_URL", base + "/account/"),
            ("wp_catch.session.LOGIN_DOMAINS", {"127.0.0.1"}),
            ("wp_catch.session.SESSION_FILE", self.session_file),
            ("wp_catch.store.CONFIG", root),
            ("wp_catch.store.STATE", root / "watchlist.json"),
        ):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        store.save(
            {
                "plugins": [store.plugin(NAME, "fixture")],
                "auto_download": True,
                "folder": str(self.folder),
                "last_check": "",
            }
        )

    def test_new_watchlist_is_empty_and_saved_entries_are_loaded(self):
        existing = store.load()
        with patch.object(store, "STATE", store.CONFIG / "new-watchlist.json"):
            self.assertEqual(store.load()["plugins"], [])
        self.assertEqual(store.load()["plugins"], existing["plugins"])
        self.assertTrue(existing["plugins"])

    def test_persisted_session_downloads_once_and_retains_previous_zip(self):
        session.sign_in("member", "fixture-password")
        if os.name != "nt":
            self.assertEqual(self.session_file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("fixture-password", self.session_file.read_text())
        with patch.object(worker, "notify"):
            self.assertEqual(worker.check(scheduled=True), (1, 1, 0))
            self.assertEqual(worker.check(scheduled=True), (0, 0, 0))
            self.server.version = "1.10"
            self.assertEqual(worker.check(scheduled=True), (1, 1, 0))
        self.assertEqual(self.server.downloads, 2)
        self.assertEqual(
            sorted(path.name for path in self.folder.glob("*.zip")), ["fixture-1.10.zip", "fixture-1.2.7.1.zip"]
        )

    def test_bulk_matching_and_automatic_folder_with_download_group(self):
        with patch.object(catalog, "CATALOGS", {SECTION: catalog.CATALOGS[SECTION]}):
            result = catalog.match_import("Fixture | Crocoblock\nMissing\nFixture | ../bad\n")
        self.assertEqual(result["matches"], [{"name": NAME, "section": SECTION, "subfolder": "Crocoblock"}])
        self.assertEqual(len(result["skipped"]), 2)
        state = store.load()
        state["plugins"] = [store.plugin(NAME, section=SECTION, subfolder="Crocoblock")]
        store.save(state)
        session.sign_in("member", "fixture-password")
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))
        row = store.load()["plugins"][0]
        self.assertEqual(row["slug"], "fixture")
        old = self.folder / "Crocoblock" / "fixture-1.2.7.1.zip"
        self.assertTrue(old.is_file())
        state = store.load()
        state["plugins"][0]["subfolder"] = "New group"
        store.save(state)
        self.assertEqual(worker.check(download_requested=True), (0, 0, 0))
        self.server.version = "1.2.8"
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))
        self.assertTrue((self.folder / "New group" / "fixture-1.2.8.zip").is_file())
        self.assertTrue(old.is_file())

    def test_theme_download_checks_the_version_in_style_css(self):
        session.sign_in("member", "fixture-password")
        state = store.load()
        state["plugins"][0]["section"] = catalog.THEME_SECTION
        state["plugins"][0]["slug"] = ""
        store.save(state)
        self.assertEqual(worker.check(download_requested=True), (0, 0, 1))
        self.assertIn("Theme Name", store.load()["plugins"][0]["status"])
        self.server.theme = True
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))
        self.assertTrue((self.folder / "Themes" / "fixture-1.2.7.1.zip").is_file())

    def test_legacy_theme_archive_is_kept_when_theme_root_is_set(self):
        state = store.load()
        row = state["plugins"][0]
        row["section"] = catalog.THEME_SECTION
        row["downloaded"] = "1.2.7.1"
        target = self.folder / "fixture" / "1.2.7.1.zip"
        target.parent.mkdir(parents=True)
        with ZipFile(target, "w") as archive:
            archive.writestr("fixture/style.css", "/*\nTheme Name: Fixture\nVersion: 1.2.7.1\n*/")
        state["theme_folder"] = str(self.folder.parent / "Theme ZIPs")
        store.save(state)
        self.assertEqual(worker.check(download_requested=True), (0, 0, 0))
        self.server.theme = True
        self.server.version = "1.2.8"
        session.sign_in("member", "fixture-password")
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))
        self.assertTrue(target.is_file())
        self.assertTrue((Path(state["theme_folder"]) / "fixture-1.2.8.zip").is_file())

    def test_woocommerce_folder_can_be_changed_without_moving_older_zip(self):
        session.sign_in("member", "fixture-password")
        section = catalog.WOOCOMMERCE_SECTION
        state = store.load()
        entry = state["plugins"][0]
        entry["section"] = section
        store.save(state)
        self.assertEqual(store.listing_root(state, entry), self.folder)
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))
        old_archive = self.folder / "fixture-1.2.7.1.zip"
        self.assertTrue(old_archive.is_file())

        state = store.load()
        destination = self.folder.parent / "WooCommerce ZIPs"
        store.set_download_root(state, section, str(destination))
        store.save(state)
        self.assertEqual(store.download_root(state, SECTION), self.folder)
        self.assertEqual(worker.check(), (0, 0, 0))
        self.assertEqual(store.downloaded_archive(state, state["plugins"][0]), old_archive)

        self.server.version = "1.2.8"
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))
        self.assertTrue((destination / "fixture-1.2.8.zip").is_file())
        self.assertTrue(old_archive.is_file())
        entry = store.plugin(NAME, section=section, download_folder=str(self.folder))
        self.assertEqual(store.listing_root(state, entry), self.folder)

    def test_single_listing_download_honors_folder_override(self):
        state = store.load()
        destination = self.folder.parent / "Custom downloads"
        row = store.plugin(NAME, section=SECTION, subfolder="Group", download_folder=str(destination))
        untouched = store.plugin("Not selected", section=SECTION)
        state["plugins"] = [row, untouched]
        store.save(state)
        key = store.listing_key(row)
        self.assertEqual(worker.check(listing_key=key), (1, 0, 0))
        session.sign_in("member", "fixture-password")
        self.assertEqual(worker.check(download_requested=True, listing_key=key), (1, 1, 0))
        saved = store.load()
        self.assertEqual(saved["plugins"][1], untouched)
        self.assertEqual(saved["last_check"], "")
        self.assertEqual(saved["plugins"][0]["downloaded_root"], str(destination))
        self.assertTrue((destination / "Group" / "fixture-1.2.7.1.zip").is_file())
        with self.assertRaises(ValueError):
            store.plugin(NAME, download_folder="relative/path")

    def test_history_records_changes_and_transfers_without_duplicate_checks(self):
        # Existing configurations have no history, and existing ZIPs may be rediscovered.
        state = store.load()
        self.assertNotIn("history", state)
        self.assertEqual(worker.check(), (1, 0, 0))
        self.assertEqual(worker.check(), (1, 0, 0))
        session.sign_in("member", "fixture-password")
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))
        with store.lock():
            state = store.load()
            state["plugins"][0]["downloaded"] = ""
            store.save(state)
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))
        self.server.version = "1.2.8"
        with patch.object(worker, "notify"):
            self.assertEqual(worker.check(scheduled=True), (1, 1, 0))
        history = store.load()["history"]
        self.assertEqual(
            [(entry["action"], entry["version"]) for entry in history],
            [
                ("Version detected", "1.2.7.1"),
                ("ZIP downloaded", "1.2.7.1"),
                ("Version detected", "1.2.8"),
                ("ZIP downloaded", "1.2.8"),
            ],
        )
        self.assertTrue(all(store.listing_key(entry) == (SECTION, NAME) and entry["date"] for entry in history))
        self.assertEqual(self.server.downloads, 2)

    def test_deleted_download_is_pending_and_can_be_fetched_again(self):
        session.sign_in("member", "fixture-password")
        key = (SECTION, NAME)
        self.assertEqual(worker.check(download_requested=True, listing_key=key), (1, 1, 0))
        state = store.load()
        row = state["plugins"][0]
        path = store.downloaded_archive(state, row)
        self.assertEqual(path, self.folder / "fixture-1.2.7.1.zip")
        path.unlink()
        store.reconcile_download(state, row)
        self.assertEqual(row["downloaded"], "")
        self.assertEqual(row["status"], "Download pending")
        self.assertEqual(worker.check(listing_key=key), (1, 0, 0))
        self.assertEqual(store.load()["plugins"][0]["downloaded"], "")
        self.assertEqual(worker.check(download_requested=True, listing_key=key), (1, 1, 0))
        self.assertEqual(worker.check(download_requested=True, listing_key=key), (1, 1, 0))
        self.assertEqual(self.server.downloads, 3)

    def test_premium_listing_stays_watchable_and_only_uses_real_download_button(self):
        self.server.premium = True
        self.server.donation_button = True
        self.assertEqual(worker.check(download_requested=True), (0, 0, 0))
        row = store.load()["plugins"][0]
        self.assertEqual(row["latest"], self.server.version)
        self.assertEqual(row["status"], "Premium GPLDL membership required")
        session.sign_in("member", "fixture-password")
        self.server.premium = False  # The Donate button alone also identifies the restriction.
        self.server.version = "1.2.8"
        self.assertEqual(worker.check(), (0, 0, 0))
        self.assertEqual(worker.check(scheduled=True), (0, 0, 0))
        row = store.load()["plugins"][0]
        self.assertEqual(row["latest"], "1.2.8")
        self.assertEqual(row["status"], "Premium GPLDL membership required")
        self.assertEqual((self.server.downloads, self.server.donation_hits), (0, 0))

        self.server.premium = True
        self.server.donation_button = False
        with patch.object(worker, "notify"):
            self.assertEqual(worker.check(scheduled=True), (1, 1, 0))
        self.assertTrue((self.folder / "fixture-1.2.8.zip").is_file())

    def test_signed_in_membership_link_and_mixed_buttons_are_not_pending(self):
        session.sign_in("member", "fixture-password")
        self.server.premium = True
        for link in (
            '<a href="/memberships?file=bricks/2.4.6/bricks.zip">Download</a>',
            '<a href="/protected-download/">Download</a><a href="/donations/">Donate</a>',
        ):
            self.server.custom_link = link
            self.assertEqual(worker.check(), (0, 0, 0))
            self.assertEqual(worker.check(scheduled=True), (0, 0, 0))
            row = store.load()["plugins"][0]
            self.assertEqual(row["status"], store.PREMIUM_REQUIRED)
            self.assertEqual(row["latest"], self.server.version)
        self.assertEqual((self.server.downloads, self.server.donation_hits), (0, 0))

    def test_denied_redirect_is_remembered_until_retry_or_new_login(self):
        session.sign_in("member", "fixture-password")
        self.server.redirect_to_donate = True
        self.assertEqual(worker.check(download_requested=True), (0, 0, 0))
        self.server.version = "1.2.8"
        self.assertEqual(worker.check(), (0, 0, 0))
        self.assertEqual(worker.check(scheduled=True), (0, 0, 0))
        row = store.load()["plugins"][0]
        self.assertEqual(row["status"], store.PREMIUM_REQUIRED)
        self.assertEqual(row["latest"], "1.2.8")
        self.assertEqual(self.server.downloads, 1)
        self.server.redirect_to_donate = False
        self.assertEqual(worker.check(download_requested=True, listing_key=store.listing_key(row)), (1, 1, 0))
        self.server.version = "1.2.9"
        self.server.redirect_to_donate = True
        self.assertEqual(worker.check(download_requested=True), (0, 0, 0))
        self.server.redirect_to_donate = False
        session.sign_in("member", "fixture-password")
        self.assertEqual(worker.check(), (1, 0, 0))

    def test_expired_session_and_mismatched_zip_count_as_errors(self):
        session.sign_in("member", "fixture-password")
        self.server.expired = True
        self.assertEqual(worker.check(download_requested=True), (0, 0, 1))
        self.assertIn("Sign in", store.load()["plugins"][0]["status"])
        self.server.expired = False
        self.server.archive_version = "0.1"
        self.assertEqual(worker.check(download_requested=True), (0, 0, 1))
        self.assertIn("Download failed", store.load()["plugins"][0]["status"])
        self.assertFalse(list(self.folder.rglob("*.zip")))

    def test_cancel_during_transfer_preserves_previous_zip_and_allows_retry(self):
        session.sign_in("member", "fixture-password")
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))
        original = self.folder / "fixture-1.2.7.1.zip"
        contents = original.read_bytes()
        self.server.version = "1.2.8"

        def cancel(row, index, count, received, total):
            self.assertEqual((row["name"], index, count), (NAME, 1, 1))
            if received:
                raise worker.DownloadCancelled

        with self.assertRaises(worker.DownloadCancelled):
            worker.check(download_requested=True, progress=cancel)
        self.assertEqual(original.read_bytes(), contents)
        self.assertEqual(list(self.folder.iterdir()), [original])
        self.assertEqual(store.load()["plugins"][0]["status"], "Download pending")
        self.assertEqual(worker.check(download_requested=True), (1, 1, 0))

    def test_account_status_uses_server_session(self):
        self.assertFalse(session.account_is_signed_in())
        session.sign_in("member", "fixture-password")
        self.assertTrue(session.account_is_signed_in())
        self.server.expired = True
        self.assertTrue(session.Session().signed_in)
        self.assertFalse(session.account_is_signed_in())

    def test_invalid_credentials_do_not_replace_a_working_session(self):
        session.sign_in("member", "fixture-password")
        prior = self.session_file.read_bytes()
        with self.assertRaises(session.SignInRequired):
            session.sign_in("member", "wrong")
        self.assertEqual(self.session_file.read_bytes(), prior)


if __name__ == "__main__":
    unittest.main()
