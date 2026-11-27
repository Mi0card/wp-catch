import json
import re
import shutil
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from packaging.version import InvalidVersion, Version
from playwright.sync_api import Error, TimeoutError, sync_playwright

from .catalog import CATALOGS, SIGN_IN
from .store import DATA

SLUG = re.compile(r"[a-z0-9][a-z0-9_-]*")
HEADER = r"(?im)^[ \t/*#@]*{}:[ \t]*([^\r\n]+)"


class SignInRequired(Exception):
    pass


def verify_archive(path: Path, slug: str, version: str):
    try:
        with ZipFile(path) as archive:
            for entry in archive.infolist():
                parts = PurePosixPath(entry.filename).parts
                if len(parts) != 2 or parts[0] != slug or not parts[1].lower().endswith(".php"):
                    continue
                with archive.open(entry) as file:
                    header = file.read(8192).decode("utf-8-sig", errors="replace")
                if not re.search(HEADER.format("Plugin Name"), header):
                    continue
                match = re.search(HEADER.format("Version"), header)
                if match:
                    try:
                        actual = re.sub(r"[ \t]*(?:\*/|\?>).*", "", match[1]).strip()
                        if Version(actual) == Version(version):
                            return
                    except InvalidVersion:
                        continue
    except BadZipFile as exc:
        raise ValueError("The response was not a valid ZIP.") from exc
    raise ValueError(f"No {slug} plugin header declaring version {version} was found in the ZIP.")


@contextmanager
def browser(headless):
    executable = shutil.which("chromium")
    if executable is None:
        raise RuntimeError("Install Chromium with sudo pacman -S chromium.")
    profile = DATA / "chromium"
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            profile, executable_path=executable, headless=headless,
            accept_downloads=True, chromium_sandbox=True, timeout=30_000,
        )
        try:
            yield context
        finally:
            try:
                context.close()
            except Error:
                if context.pages:
                    raise


def sign_in():
    with browser(headless=False) as context:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(SIGN_IN, wait_until="domcontentloaded")
        context.wait_for_event("close", timeout=0)


def download(context, product, folder):
    slug, version = product["slug"], product["latest"]
    if not SLUG.fullmatch(slug):
        raise ValueError("Invalid WordPress plugin folder name.")
    version = str(Version(version))
    directory = folder / slug
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{version}.zip"
    if target.is_file():
        try:
            verify_archive(target, slug, version)
        except ValueError:
            pass
        else:
            return

    page = context.new_page()
    try:
        response = page.goto(CATALOGS[product["section"]], wait_until="domcontentloaded", timeout=30_000)
        if response is None or not response.ok:
            raise RuntimeError("GPLDL did not load the download catalog.")
        # Compare the visible version again in case the catalog changed during the check.
        name = json.dumps(product["name"], ensure_ascii=False)
        items = page.locator(f".gpldlitem[data-sortname={name}]")
        if items.count() != 1:
            raise ValueError("The download listing could not be identified uniquely.")
        visible_version = items.locator('[itemprop="productID"]').inner_text(timeout=5_000)
        if Version(visible_version.strip()) != Version(version):
            raise ValueError("The GPLDL version changed during the check. Check again.")
        link = items.locator(".inf a[href]")
        try:
            with page.expect_download(timeout=25_000) as pending:
                link.click(timeout=8_000)
            attachment = pending.value
        except TimeoutError as exc:
            current = urlsplit(page.url).path.rstrip("/")
            if current in {"/sign-in", "/memberships", "/wp-login.php"} or page.locator('input[type="password"]:visible').count():
                raise SignInRequired("Sign in required or membership access unavailable.") from exc
            raise RuntimeError("GPLDL did not start the ZIP download. Check account access in the browser.") from exc
        with TemporaryDirectory(prefix=".wp-catch-", dir=directory) as temp:
            archive = Path(temp) / "download.zip"
            attachment.save_as(archive)
            verify_archive(archive, slug, version)
            archive.replace(target)
    finally:
        page.close()
