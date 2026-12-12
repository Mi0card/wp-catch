import os
import re
import stat
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from packaging.version import InvalidVersion, Version

from .catalog import THEME_SECTION
from .session import SignInRequired
from .store import PREMIUM_REQUIRED, archive_group, archive_name

SLUG = re.compile(r"[a-z0-9][a-z0-9_-]*")
HEADER = r"(?im)^[ \t/*#@]*{}:[ \t]*([^\r\n]+)"


def verify_archive(path: Path, slug: str, version: str, *, theme: bool = False) -> str:
    name_field = "Theme Name" if theme else "Plugin Name"
    folders = set()
    try:
        with ZipFile(path) as archive:
            expanded = 0
            seen = set()
            for entry in archive.infolist():
                expanded += entry.file_size
                if expanded > 2 * 1024**3 or len(seen) >= 50000:
                    raise ValueError("Archive exceeds 2 GiB expanded or 50,000 entries.")
                name = entry.filename
                if (
                    name.startswith("/")
                    or "\\" in name
                    or ":" in name
                    or ".." in PurePosixPath(name).parts
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or name in seen
                ):
                    raise ValueError("ZIP contains an unsafe or duplicate entry.")
                seen.add(name)
                parts = PurePosixPath(entry.filename).parts
                if len(parts) != 2 or not SLUG.fullmatch(parts[0]) or (slug and parts[0] != slug):
                    continue
                if theme and parts[1] != "style.css":
                    continue
                if not theme and not parts[1].lower().endswith(".php"):
                    continue
                with archive.open(entry) as file:
                    header = file.read(8192).decode("utf-8-sig", errors="replace")
                if not re.search(HEADER.format(name_field), header):
                    continue
                match = re.search(HEADER.format("Version"), header)
                if match:
                    try:
                        actual = re.sub(r"[ \t]*(?:\*/|\?>).*", "", match[1]).strip()
                        if Version(actual) == Version(version):
                            folders.add(parts[0])
                    except InvalidVersion:
                        continue
            if archive.testzip() is not None:
                raise ValueError("ZIP integrity check failed.")
    except BadZipFile as exc:
        raise ValueError("The response was not a valid ZIP.") from exc
    if len(folders) == 1:
        return folders.pop()
    if folders:
        raise ValueError("The ZIP contains multiple matching WordPress folders.")
    location = f" for {slug}" if slug else ""
    raise ValueError(f"No {name_field} header{location} declaring version {version} was found in the ZIP.")


MAX_ZIP_BYTES = 512 * 1024 * 1024
CHUNK_SIZE = 128 * 1024


class DownloadCancelled(Exception):
    pass


class PremiumRequired(Exception):
    pass


def save_response(session, url, path, *, premium=False, progress=None):
    try:
        with session.open(url, download=True) as response:
            prefix = response.read(4)
            if prefix != b"PK\x03\x04":
                page = urlsplit(response.geturl()).path.rstrip("/").casefold()
                if page in {"/donations", "/donate"} or (premium and page == "/memberships"):
                    raise PremiumRequired(PREMIUM_REQUIRED)
                if page in {"/sign-in", "/wp-login.php", "/memberships"}:
                    raise SignInRequired("Sign in again or check your GPLDL membership.")
                raise ValueError("GPLDL returned a page instead of the ZIP. Check the listing on GPLDL.")

            length = response.headers.get("Content-Length", "")
            total = int(length) if length.isdecimal() else 0
            with path.open("wb") as output:
                output.write(prefix)
                size = len(prefix)
                while chunk := response.read1(CHUNK_SIZE):
                    size += len(chunk)
                    if size > MAX_ZIP_BYTES:
                        raise ValueError("The ZIP exceeded the 512 MiB download limit.")
                    output.write(chunk)
                    if progress:
                        progress(size, total)
                if total and size != total:
                    raise ValueError("Incomplete ZIP download.")
    except HTTPError as exc:
        with exc:
            if exc.code == 401:
                raise SignInRequired("GPLDL requires you to sign in again.") from None
            raise ValueError(f"GPLDL download failed (HTTP {exc.code}). Check the listing on GPLDL.") from None


def download(
    session, product, folder, url, occupied, *, force=False, premium=False, progress=None
) -> tuple[str, bool]:
    slug, version = product["slug"], str(Version(product["latest"]))
    theme = product["section"] == THEME_SECTION
    if slug and not SLUG.fullmatch(slug):
        raise ValueError("Invalid WordPress folder name.")
    group = archive_group(folder, product).resolve()
    if slug:
        if (group, slug) in occupied:
            raise ValueError("Another watchlist entry uses this ZIP name. Choose a different subfolder.")
        target = group / archive_name(slug, version)
        if target.is_symlink():
            raise ValueError("Destination is a symbolic link.")
        if target.is_file():
            verify_archive(target, slug, version, theme=theme)
            if not force:
                return slug, False
    if not session.signed_in:
        raise SignInRequired("Sign in to GPLDL to download updates.")

    group.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".wp-catch-", dir=group) as temp:
        archive = Path(temp) / "download.zip"
        save_response(session, url, archive, premium=premium, progress=progress)
        detected = verify_archive(archive, slug, version, theme=theme)
        if (group, detected) in occupied:
            raise ValueError("Another watchlist entry uses this ZIP name. Choose a different subfolder.")
        if progress:
            progress(archive.stat().st_size, archive.stat().st_size)
        target = group / archive_name(detected, version)
        if force and slug and target.is_file() and not target.is_symlink():
            verify_archive(target, slug, version, theme=theme)
            archive.replace(target)
        else:
            try:
                os.link(archive, target)
            except FileExistsError:
                raise ValueError(f"{target.name} already exists. Choose a different subfolder.") from None
            except OSError:
                # Removable drives may lack hard links. Exclusive creation protects existing ZIPs.
                with archive.open("rb") as source, target.open("xb") as output:
                    try:
                        while chunk := source.read(CHUNK_SIZE):
                            output.write(chunk)
                        output.flush()
                    except OSError:
                        output.close()
                        target.unlink(missing_ok=True)
                        raise
        return detected, True
