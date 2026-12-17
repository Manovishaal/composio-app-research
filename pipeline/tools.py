"""Web search through Composio, page reading through pipeline/fetch.py, and the Composio catalog cross-check."""
import hashlib
import json
import re
import threading
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from . import fetch

SEARCH = "SERPER_SEARCH_WEB"  # runs on Composio Instant, which bills the project's wallet about $0.001 a search
MAX_SEARCHES = 800  # hard stop for paid searches over the whole project; cached ones are free
CACHE = Path(__file__).parent.parent / "cache" / "searches"
catalog_lock, search_lock = threading.Lock(), threading.Lock()


@lru_cache
def client():
    from composio import Composio
    return Composio()


@lru_cache
def session():
    return client().sessions.create(user_id="app-research-agent", toolkits=["serper"], instant={"return_instant_charge": True})


def search(query: str) -> str:
    path = CACHE / f"{hashlib.sha256(query.encode()).hexdigest()[:24]}.json"
    if path.exists():
        return path.read_text(encoding="utf-8")
    with search_lock:
        CACHE.mkdir(parents=True, exist_ok=True)
        count = CACHE / "paid_searches.txt"
        used = int(count.read_text()) if count.exists() else 0
        if used >= MAX_SEARCHES:
            raise RuntimeError(f"search cap of {MAX_SEARCHES} reached; raise MAX_SEARCHES in pipeline/tools.py to continue")
        count.write_text(str(used + 1))
        r = session().execute(SEARCH, arguments={"query": query}, account="instant_account")
        with open(CACHE / "charges.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"query": query, "result": r.result_type, "charge": r.instant_charge}, default=str) + "\n")
    if r.result_type != "completed":  # a failed call can come back with an empty error
        raise RuntimeError(f"{SEARCH} {r.result_type}: {r.error}")
    text = json.dumps(r.data, ensure_ascii=False)
    path.write_text(text, encoding="utf-8")
    return text


def links(text: str) -> list[str]:
    return list(dict.fromkeys(u.rstrip(".,;:*") for u in re.findall(r"https?://[^\s\"'<>\\)\]}]+", text)))


def site(url: str) -> str:
    """Rough owner of a URL: docs.stripe.com and stripe.com both give stripe.com."""
    return ".".join((urlparse(url).hostname or "").split(".")[-2:])


def read(url: str) -> dict | None:
    """A page as {url, text}, or None when nothing could read it."""
    page = fetch.fetch(url)
    if page["status"] == 200 and len(page["text"]) >= 200:
        return {"url": page["url"], "text": page["text"]}
    return None


WORDS = re.compile(r"api key|oauth|bearer|access token|personal access|basic auth|authenticat|credential|scope|pricing|per month|paid|"
                   r"free|trial|sandbox|enterprise|contact sales|partner|approv|app review|admin|graphql|rest api|endpoint|webhook|"
                   r"\bmcp\b|model context protocol|rate limit", re.I)


def focus(text: str, limit: int = 14000, size: int = 1400) -> str:
    """Keep the opening plus the passages that talk about access, auth and API surface, in page order."""
    if len(text) <= limit:
        return text
    parts = [text[i:i + size] for i in range(0, len(text), size)]
    rank = sorted(range(1, len(parts)), key=lambda i: -len({w.lower() for w in WORDS.findall(parts[i])}))
    keep = sorted([0] + rank[:limit // size - 1])
    out = parts[keep[0]]
    for a, b in zip(keep, keep[1:]):
        out += parts[b] if b == a + 1 else "\n[... part of the page left out ...]\n" + parts[b]
    return out


MODES = {"OAUTH2": "oauth2", "API_KEY": "api_key", "BASIC": "basic", "BEARER_TOKEN": "token", "NO_AUTH": "none"}


def key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)", "", name.lower()))


@lru_cache
def _catalog() -> dict:
    out, cursor = {}, None
    while True:
        page = client().toolkits.list(limit=500, cursor=cursor)
        for t in page.items:
            out[key(t.name)] = {"slug": t.slug, "auth": sorted({MODES[a.upper()] for a in t.auth_schemes or [] if a.upper() in MODES})}
        cursor = page.next_cursor
        if not cursor:
            return out


def catalog() -> dict:
    """Composio's own toolkit list: an independent cross-check, never shown to the first pass."""
    with catalog_lock:
        return _catalog()
