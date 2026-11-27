from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup
from packaging.version import InvalidVersion, Version

BASE = "https://gpldl.com"
SIGN_IN = f"{BASE}/sign-in/"
THEME_SECTION = "WordPress themes"
CATALOGS = {
    "WordPress plugins": f"{BASE}/repository/download-premium-wordpress-plugins/",
    THEME_SECTION: f"{BASE}/repository/download-premium-wordpress-themes/",
    "WooCommerce extensions": f"{BASE}/repository/download-premium-woocommerce-extensions/",
}
LIMIT = 16 * 1024 * 1024
USER_AGENT = "WP Catch/0.3 (desktop plugin watcher)"


@dataclass(frozen=True)
class Listing:
    name: str
    version: str
    download_url: str


def is_gpldl_url(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc.lower() in {
        "gpldl.com", "www.gpldl.com", "gpldl.com:443", "www.gpldl.com:443",
    }


def parse_catalog(html: bytes, url: str) -> list[Listing]:
    soup = BeautifulSoup(html, "html.parser")
    listings = []
    for item in soup.select(".gpldlitem[data-sortname]"):
        version = item.select_one('[itemprop="productID"]')
        link = item.select_one(".inf a[href]")
        if version is None or link is None:
            continue
        raw_version = version.get_text(strip=True)
        try:
            Version(raw_version)
        except InvalidVersion:
            continue
        destination = urljoin(url, link["href"])
        if not is_gpldl_url(destination):
            continue
        listings.append(Listing(item["data-sortname"].strip(), raw_version, destination))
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
