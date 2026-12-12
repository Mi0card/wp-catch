from http.cookiejar import LoadError, LWPCookieJar
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    Request,
    build_opener,
)

from bs4 import BeautifulSoup

from . import store
from .catalog import BASE, SIGN_IN, USER_AGENT, is_gpldl_url

LOGIN_COOKIE_PREFIX = "wordpress_logged_in_"
LOGIN_DOMAINS = {"gpldl.com", "www.gpldl.com"}
SESSION_FILE = store.DATA / "session.cookies"
LOGIN_RESPONSE_LIMIT = 2 * 1024 * 1024
ACCOUNT_URL = f"{BASE}/my-gpldl-account/"


class SignInRequired(Exception):
    pass


def is_https_url(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and bool(parsed.hostname) and parsed.username is None


class GPLDLRedirect(HTTPRedirectHandler):
    def __init__(self, allow_download_redirects=False):
        self.allow_download_redirects = allow_download_redirects

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        allowed = is_https_url(newurl) if self.allow_download_redirects else is_gpldl_url(newurl)
        if not allowed:
            raise ValueError("GPLDL returned an unexpected redirect.")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


class Session:
    def __init__(self, restore=True):
        self.cookies = LWPCookieJar()
        self.saved_at = None
        if restore:
            try:
                self.cookies.load(SESSION_FILE, ignore_discard=True)
                self.saved_at = SESSION_FILE.stat().st_mtime_ns
            except (FileNotFoundError, LoadError):
                pass
        self.site = build_opener(GPLDLRedirect(), HTTPCookieProcessor(self.cookies))
        self.files = build_opener(GPLDLRedirect(allow_download_redirects=True), HTTPCookieProcessor(self.cookies))

    @property
    def signed_in(self):
        return any(
            cookie.domain.lstrip(".") in LOGIN_DOMAINS
            and cookie.name.startswith(LOGIN_COOKIE_PREFIX)
            and not cookie.is_expired()
            for cookie in self.cookies
        )

    def open(self, url, *, data=None, download=False):
        if not is_gpldl_url(url):
            raise ValueError("Expected a GPLDL link.")
        opener = self.files if download else self.site
        headers = {"User-Agent": USER_AGENT}
        if data is not None:
            headers["Referer"] = SIGN_IN
        return opener.open(Request(url, data=data, headers=headers), timeout=30)

    def save(self):
        SESSION_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile(dir=SESSION_FILE.parent, delete=False) as tmp:
            path = Path(tmp.name)
        try:
            self.cookies.save(path, ignore_discard=True)
            path.replace(SESSION_FILE)
        finally:
            path.unlink(missing_ok=True)


def account_is_signed_in(session=None):
    session = session or Session()
    if not session.signed_in:
        return False
    try:
        with session.open(ACCOUNT_URL) as response:
            html = response.read(LOGIN_RESPONSE_LIMIT)
    except HTTPError as exc:
        with exc:
            if exc.code == 401:
                return False
            raise
    body = BeautifulSoup(html, "html.parser").body
    if body is None:
        raise ValueError("GPLDL returned an unexpected account page.")
    return "logged-in" in body.get("class", [])


def sign_in(username, password):
    if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password:
        raise ValueError("Enter your GPLDL username or email and password.")

    session = Session(restore=False)
    with session.open(SIGN_IN) as response:
        form = BeautifulSoup(response.read(LOGIN_RESPONSE_LIMIT), "html.parser").find(
            "input", attrs={"name": "pwd", "type": "password"}
        )
        form = form.find_parent("form") if form else None
        if not form or form.get("method", "").lower() != "post":
            raise ValueError("GPLDL's sign-in form was unavailable. Try again later.")

        action = urljoin(response.geturl(), form.get("action", ""))
        if not is_gpldl_url(action) or urlsplit(action).path != "/wp-login.php":
            raise ValueError("GPLDL's sign-in form changed. Open the site in your browser to check it.")

        fields = {field["name"]: field.get("value", "") for field in form.select('input[type="hidden"][name]')}
        remember = form.select_one('input[type="checkbox"][name="rememberme"]')
        if remember:
            fields["rememberme"] = remember.get("value", "on")
        fields.update(log=username.strip(), pwd=password)

    try:
        with session.open(action, data=urlencode(fields).encode("utf-8")) as response:
            # urllib processes Set-Cookie even if the response body is unused.
            if not session.signed_in:
                raise SignInRequired(
                    "GPLDL did not accept sign-in. Check your credentials or try signing in on its website."
                )
    except HTTPError as exc:
        with exc:
            if exc.code in {400, 401, 403}:
                raise SignInRequired(
                    f"GPLDL could not complete sign-in (HTTP {exc.code}). Check the site in your browser."
                ) from None
            raise

    session.save()
