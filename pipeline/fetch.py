"""Read public web pages: plain HTTP first, a real browser when that yields nothing useful."""
import hashlib
import ipaddress
import json
import re
import socket
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

CACHE = Path(__file__).parent.parent / "cache" / "pages"
UA = "Mozilla/5.0 (compatible; docs-research-agent/1.0)"
THIN = 1500  # shorter pages are usually a JavaScript shell; some shells carry several hundred characters


def is_public(url: str) -> bool:
    """Models choose these URLs, so never let one reach a private address."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except (OSError, UnicodeError):
        return False
    return all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


def to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return re.sub(r"\n\s*\n+", "\n", soup.get_text("\n")).strip()


def _http(url: str) -> dict:
    with httpx.Client(timeout=25, headers={"User-Agent": UA}) as c:
        for _ in range(6):
            if not is_public(url):
                return {"url": url, "status": 0, "text": "", "error": "not a public address"}
            r = c.get(url)
            if r.is_redirect and r.headers.get("location"):
                url = str(r.url.join(r.headers["location"]))
                continue
            kind = r.headers.get("content-type", "")
            text = to_text(r.text) if "html" in kind else r.text if re.search("text|json|yaml|xml", kind) else ""
            return {"url": str(r.url), "status": r.status_code, "text": text}
    return {"url": url, "status": 0, "text": "", "error": "too many redirects"}


def _browser(url: str) -> dict:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome")
        try:
            page = b.new_page()
            page.route("**/*", lambda r: r.continue_() if is_public(r.request.url) else r.abort())
            resp = page.goto(url, wait_until="domcontentloaded", timeout=40000)
            page.wait_for_timeout(3500)
            return {"url": page.url, "status": resp.status if resp else 0, "text": to_text(page.content())}
        finally:
            b.close()


def fetch(url: str, refresh: bool = False, browser: bool = False) -> dict:
    """Returns {url, status, text, via}. Never raises for an unreachable page."""
    if "://" not in url:
        url = "https://" + url
    key = hashlib.sha256(f"{url}|{browser}".encode()).hexdigest()[:24]
    path = CACHE / f"{key}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    page = {"url": url, "status": 0, "text": "", "via": "http"}
    if not is_public(url):
        return page | {"error": "not a public address"}
    if not browser:
        try:
            page |= _http(url)
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            page["error"] = type(e).__name__
    if browser or page["status"] != 200 or len(page["text"]) < THIN:
        try:
            b = _browser(url) | {"via": "browser"}
            if browser or len(b["text"]) > len(page["text"]):
                page = b
        except Exception as e:  # a missing browser must not stop the run
            page["browser_error"] = str(e).splitlines()[0][:200]
    if page["status"] == 200 and page["text"]:
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
    return page


def normalise(s: str) -> str:
    """Case, punctuation and spacing differ between a page and a quote of it; words must not."""
    return re.sub(r"[\W_]+", " ", s.lower()).strip()


def quote_found(quote: str, text: str) -> bool:
    q = normalise(quote)
    return len(q) >= 12 and q in normalise(text)
