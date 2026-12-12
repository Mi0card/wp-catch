import json
import re
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup
from packaging.version import InvalidVersion, Version

BASE = "https://gpldl.com"
SIGN_IN = f"{BASE}/sign-in/"
THEME_SECTION = "WordPress themes"
WOOCOMMERCE_SECTION = "WooCommerce extensions"
CATALOGS = {
    "WordPress plugins": f"{BASE}/repository/download-premium-wordpress-plugins/",
    THEME_SECTION: f"{BASE}/repository/download-premium-wordpress-themes/",
    WOOCOMMERCE_SECTION: f"{BASE}/repository/download-premium-woocommerce-extensions/",
}
LIMIT = 16 * 1024 * 1024
USER_AGENT = "WP Catch/0.6 (desktop plugin watcher)"


@dataclass(frozen=True)
class Listing:
    name: str
    version: str
    download_url: str | None
    short_name: str = ""
    premium: bool = False


def is_gpldl_url(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc.lower() in {
        "gpldl.com",
        "www.gpldl.com",
        "gpldl.com:443",
        "www.gpldl.com:443",
    }


def parse_catalog(html: bytes, url: str) -> list[Listing]:
    soup = BeautifulSoup(html, "html.parser")
    listings = []
    for item in soup.select(".gpldlitem[data-sortname]"):
        version = item.select_one('[itemprop="productID"]')
        if version is None:
            continue
        raw_version = version.get_text(strip=True)
        try:
            Version(raw_version)
        except InvalidVersion:
            continue
        destination = None
        info = item.select_one(".inf")
        premium = any(
            normalized_name(category.get("content", "")) == "specialgifts"
            or normalized_name(category.get_text(strip=True)) == "specialgifts"
            for category in item.select('[itemprop="category"]')
        )
        if info:
            donate = bool(re.search(r"\bdonate\b", info.get_text(" ", strip=True), re.IGNORECASE))
            for link in info.select("a[href]"):
                href = link["href"].strip()
                if not href or href.startswith("#"):
                    continue
                target = urljoin(url, href)
                if not is_gpldl_url(target):
                    continue
                path = urlsplit(target).path.rstrip("/").casefold()
                if path in {"/donations", "/donate"}:
                    donate = True
                elif link.get_text(" ", strip=True).casefold().startswith("download"):
                    if premium and path in {"/memberships", "/sign-in", "/wp-login.php"}:
                        continue
                    if destination is None:
                        destination = target
            if donate:
                premium = True
                destination = None
        label = item.select_one('.toggle[itemprop="name"]')
        short_name = label.get("content", "") if label else ""
        listings.append(Listing(item["data-sortname"].strip(), raw_version, destination, short_name, premium))
    if not listings:
        raise ValueError("No versioned GPLDL listings found. The catalog may have changed.")
    return listings


def fetch_catalog(section: str, session=None) -> list[Listing]:
    url = CATALOGS[section]
    request = Request(url, headers={"User-Agent": USER_AGENT})
    connection = session.open(url) if session else urlopen(request, timeout=30)
    with connection as response:
        html = response.read(LIMIT + 1)
        effective_url = response.geturl()
    if not is_gpldl_url(effective_url):
        raise ValueError("GPLDL redirected the catalog to an unexpected site.")
    if len(html) > LIMIT:
        raise ValueError("The GPLDL catalog exceeded the size limit.")
    return parse_catalog(html, effective_url)


def catalog_names(section):
    """Cache only public display names. Checks always fetch current access and versions."""
    from . import store

    cache = store.DATA / ("names-" + normalized_name(section) + ".json")
    try:
        if 0 <= time.time() - cache.stat().st_mtime < 900:
            names = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(names, list) and names and all(isinstance(n, str) for n in names):
                return names
    except (OSError, ValueError):
        pass
    names = sorted({item.name for item in fetch_catalog(section)})
    try:
        cache.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        store.atomic_write(cache, json.dumps(names))
    except OSError:
        pass
    return names


def normalized_name(name):
    return re.sub(r"[\W_]+", "", name.casefold())


def match_import(lines):
    from .store import subfolder_name

    full_names, short_names, errors = {}, {}, []
    for section in CATALOGS:
        try:
            listings = fetch_catalog(section)
        except (OSError, ValueError) as exc:
            errors.append(f"{section}: {exc}")
            continue
        for item in listings:
            choice = (section, item.name)
            full_names.setdefault(normalized_name(item.name), set()).add(choice)
            if item.short_name:
                short_names.setdefault(normalized_name(item.short_name), set()).add(choice)

    matches, skipped = [], []
    for line in lines.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, folder = line.rpartition(" | ")
        if not separator:
            name = line
        try:
            subfolder = subfolder_name(folder)
        except ValueError as exc:
            skipped.append(f"{line} · {exc}")
            continue
        key = normalized_name(name)
        choices = full_names.get(key) or short_names.get(key, set())
        if len(choices) == 1:
            section, title = next(iter(choices))
            matches.append({"section": section, "name": title, "subfolder": subfolder})
        elif choices:
            options = ", ".join(f"{title} ({section})" for section, title in sorted(choices))
            skipped.append(f"{name.strip()} · Multiple matches: {options}")
        else:
            skipped.append(f"{name.strip()} · No match")
    return {"matches": matches, "skipped": skipped, "errors": errors}
