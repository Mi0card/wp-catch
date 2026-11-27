from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup
from packaging.version import InvalidVersion, Version

BASE = "https://gpldl.com"
SIGN_IN = f"{BASE}/sign-in/"
CATALOGS = {
    "WordPress plugins": f"{BASE}/repository/download-premium-wordpress-plugins/",
    "WooCommerce extensions": f"{BASE}/repository/download-premium-woocommerce-extensions/",
}
LIMIT = 16 * 1024 * 1024


@dataclass(frozen=True)
class Listing:
    name: str
    version: str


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
        destination = urlsplit(urljoin(url, link["href"]))
        if destination.scheme != "https" or destination.hostname not in {"gpldl.com", "www.gpldl.com"}:
            continue
        listings.append(Listing(item["data-sortname"].strip(), raw_version))
    if not listings:
        raise ValueError("No versioned GPLDL listings found. The catalog may have changed.")
    return listings


def fetch_catalog(section: str) -> list[Listing]:
    url = CATALOGS[section]
    request = Request(url, headers={"User-Agent": "WP Catch/0.1 (desktop plugin watcher)"})
    with urlopen(request, timeout=30) as response:
        html = response.read(LIMIT + 1)
    if len(html) > LIMIT:
        raise ValueError("The GPLDL catalog exceeded the size limit.")
    return parse_catalog(html, url)
