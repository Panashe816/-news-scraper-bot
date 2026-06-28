# --- MUST BE FIRST (before any 3rd-party imports) ---
import sys
import subprocess
import os


def ensure_requirements():
    # Guard against missing __file__ when imported as a module
    try:
        req = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirements.txt")
    except NameError:
        return
    if os.path.exists(req):
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", req])


ensure_requirements()

# --- now safe to import installed packages ---
import re
import time
import requests

# psycopg v3 is aliased as psycopg2 for naming consistency with the rest of the code.
# psycopg v3's connect() / cursor() API is compatible with the usage below.
import psycopg as psycopg2  # noqa: N811

from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
from urllib.parse import urlparse, urljoin
from concurrent.futures import ThreadPoolExecutor, as_completed
import json


# =========================================================
# CONFIG
# =========================================================

DATABASE_URL = "postgresql://universalnews_user:V5niNC00UBFDXwyOvFJhCLjiYHFXZi8b@dpg-d4a28v7diees73cr0bm0-a.virginia-postgres.render.com/universalnews"

# APIs (optional; some may be rate-limited)
NEWSAPI_KEY    = "a72047b413fb4ebcb17d351ead96da4b"
CURRENTS_KEY   = "1bJ9VpAqWsHbNTMHOKjiiP2dQ-roqtpFYestilkyTyxWymcI"
NEWSDATA_KEY   = "pub_c9bab3728f7c4c55a8872c03b6630b85"
GNEWS_KEY      = "a005110fc9afabcc0fc303f749e445f4"

LOOKBACK_HOURS    = 24
HTTP_TIMEOUT      = 12
OG_IMAGE_TIMEOUT  = 4   # shorter timeout specifically for og:image scraping

# Retries for RSS/network flakiness
RSS_RETRIES         = 3   # total attempts
RSS_BACKOFF_SECONDS = 2   # exponential backoff base (2^1=2, 2^2=4, 2^3=8)

# How many per bucket
MAX_PER_BUCKET = 3

# Special buckets timing
BREAKING_HOURS = 6

# Write digest file (Notepad/Word friendly). Set False to disable (e.g. on Render).
WRITE_DIGEST = True

# Max workers for parallel og:image fetching
OG_IMAGE_WORKERS = 8

# Image quality threshold: RSS images narrower than this are considered low-quality
IMAGE_MIN_WIDTH = 800

# Trending fallback keywords (simple but effective)
TRENDING_KEYWORDS = [
    "election", "war", "conflict", "attack", "ceasefire", "protest",
    "bitcoin", "crypto", "ethereum", "stocks", "market", "fed", "inflation",
    "iphone", "apple", "google", "microsoft", "openai", "tesla", "spacex", "nvidia",
    "football", "soccer", "afcon", "premier league", "champions league", "nba", "nfl",
    "zimbabwe", "south africa", "nigeria", "kenya", "ghana", "uganda", "tanzania"
]

# Category keywords (used as fallback categorizer when feeds are short)
CATEGORY_KEYWORDS = {
    "General News": ["breaking", "update", "report", "latest", "today"],
    "World News": [
        "world", "international", "un", "united nations", "gaza", "ukraine", "russia",
        "china", "israel", "iran", "europe", "africa", "asia", "middle east", "border"
    ],
    "Politics": [
        "president", "election", "parliament", "congress", "senate", "minister",
        "government", "policy", "vote", "campaign", "party", "court"
    ],
    "Technology": [
        "ai", "artificial intelligence", "openai", "google", "microsoft", "apple", "meta",
        "chip", "nvidia", "software", "android", "iphone", "tesla", "spacex", "cyber", "hack"
    ],
    "Sports": [
        "football", "soccer", "premier league", "la liga", "serie a", "bundesliga",
        "champions league", "afcon", "caf", "fifa", "nba", "nfl", "mlb", "cricket", "tennis"
    ],
    "Health & Fitness": [
        "health", "fitness", "workout", "exercise", "diet", "nutrition", "obesity", "cancer",
        "virus", "vaccine", "covid", "medical", "doctor", "hospital", "wellness"
    ],
    "Entertainment": [
        "movie", "film", "music", "album", "celebrity", "hollywood", "netflix", "disney",
        "show", "series", "rapper", "actor", "actress", "award", "grammy", "oscar"
    ],
}

# =========================================================
# RSS FEEDS
# - Removed CNN (SSL EOF issue)
# - Replaced MedicalNewsToday (404) with CDC + ScienceDaily health
# =========================================================

RSS_FEEDS_BY_CATEGORY = {
    "General News": [
        "https://feeds.bbci.co.uk/news/rss.xml",
        "https://www.aljazeera.com/xml/rss/all.xml",
        "https://www.theguardian.com/international/rss",
        "https://www.npr.org/rss/rss.php?id=1001",
    ],
    "World News": [
        "https://feeds.bbci.co.uk/news/world/rss.xml",
        "https://www.theguardian.com/world/rss",
        "https://www.aljazeera.com/xml/rss/all.xml",
    ],
    "Politics": [
        "https://feeds.bbci.co.uk/news/politics/rss.xml",
        "https://www.theguardian.com/politics/rss",
    ],
    "Technology": [
        "https://feeds.arstechnica.com/arstechnica/index",
        "https://www.theverge.com/rss/index.xml",
    ],
    "Sports": [
        "https://feeds.bbci.co.uk/sport/rss.xml",
        "https://www.espn.com/espn/rss/news",
    ],
    "Health & Fitness": [
        "https://tools.cdc.gov/api/v2/resources/media/132608.rss",
        "https://feeds.sciencedaily.com/sciencedaily/top_news/top_health",
    ],
    "Entertainment": [
        "https://www.billboard.com/feed/",
        "https://www.rollingstone.com/music/music-news/feed/",
    ],
}

# Deduplicated flat list of all feed URLs (used for the global fetch pass)
RSS_FEEDS_ALL = list({u for lst in RSS_FEEDS_BY_CATEGORY.values() for u in lst})


# =========================================================
# TEXT / TIME HELPERS
# =========================================================

def clean_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r'\*\*|\[RESPONSE\]|\[OUTST\]|["#]', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\s{2,}', ' ', text)
    text = re.sub(r'\n+', '\n', text)
    return text.strip()


def normalize_headline_key(headline: str) -> str:
    if not headline:
        return ""
    s = headline.lower().strip()
    s = re.sub(r'https?://\S+', '', s)
    s = re.sub(r'[^a-z0-9\s]', ' ', s)
    s = re.sub(r'\s{2,}', ' ', s).strip()
    return s


def parse_datetime_any(s: str):
    if not s:
        return None
    s = str(s).strip()

    # ISO 8601 / RFC 3339
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        pass

    # Compact timezone offset: e.g. "+0530" → "+05:30"
    try:
        m = re.search(r"([+-]\d{2})(\d{2})$", s)
        if m:
            s2 = s[:-5] + f"{m.group(1)}:{m.group(2)}"
            return datetime.fromisoformat(s2)
    except Exception:
        pass

    # Plain datetime without timezone
    try:
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        return dt.replace(tzinfo=timezone.utc)
    except Exception:
        pass

    # RFC 2822 (RSS pubDate)
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def within_last_hours(published_time: str, hours: int) -> bool:
    dt = parse_datetime_any(published_time)
    if not dt:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - dt <= timedelta(hours=hours)


def dt_for_sort(item):
    dt = parse_datetime_any(item.get("published_at"))
    if not dt:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def format_time_ago(published_at_str: str) -> str:
    dt = parse_datetime_any(published_at_str)
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    diff = now - dt
    mins = int(diff.total_seconds() // 60)
    if mins < 60:
        return f"{mins}m ago"
    hours = mins // 60
    if hours < 24:
        return f"{hours}h ago"
    days = hours // 24
    return f"{days}d ago"


# =========================================================
# HTTP HELPERS
# =========================================================

def safe_get_json(url: str, label: str):
    try:
        r = requests.get(url, timeout=HTTP_TIMEOUT)
        if r.status_code != 200:
            body = (r.text or "")[:350].replace("\n", " ")
            print(f"[WARN] {label} HTTP {r.status_code} body(350): {body}")
            return None
        return r.json()
    except Exception as e:
        print(f"[ERROR] {label} request failed: {e}")
        return None


def safe_get_text_with_retry(url: str, label: str):
    last_err = None
    for attempt in range(1, RSS_RETRIES + 1):
        try:
            r = requests.get(url, timeout=HTTP_TIMEOUT, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200:
                return r.text
            body = (r.text or "")[:200].replace("\n", " ")
            last_err = f"HTTP {r.status_code} body(200): {body}"
        except Exception as e:
            last_err = str(e)

        if attempt < RSS_RETRIES:
            sleep_s = RSS_BACKOFF_SECONDS ** attempt  # 2, 4, 8 …
            print(f"[WARN] {label} attempt {attempt}/{RSS_RETRIES} failed: {last_err} | retrying in {sleep_s}s")
            time.sleep(sleep_s)

    print(f"[ERROR] {label} failed after {RSS_RETRIES} attempts: {last_err}")
    return None


def domain_from_url(u: str) -> str:
    try:
        host = urlparse(u).netloc
        return host.replace("www.", "") if host else ""
    except Exception:
        return ""


# =========================================================
# API FETCHERS
# =========================================================

def fetch_all_gnews():
    print("[DEBUG] Fetching GNews (once)")
    url = f"https://gnews.io/api/v4/top-headlines?token={GNEWS_KEY}&lang=en&max=100"
    resp = safe_get_json(url, "GNews")
    if not resp:
        return []
    raw = resp.get("articles", []) or []
    out = []
    for a in raw:
        if not isinstance(a, dict):
            continue
        title = a.get("title")
        published = a.get("publishedAt")
        if not title or not published:
            continue
        if not within_last_hours(published, LOOKBACK_HOURS):
            continue
        out.append({
            "published_at": published,
            "source":    (a.get("source") or {}).get("name", "") or "GNews",
            "url":       a.get("url", "") or "",
            "image_url": a.get("image") or "",
            "headline":  clean_text(title),
            "summary":   clean_text(a.get("description", "") or ""),
        })
    print(f"[DEBUG] GNews kept {len(out)} items (raw={len(raw)})")
    return out


def fetch_all_newsapi():
    print("[DEBUG] Fetching NewsAPI (once)")
    url = f"https://newsapi.org/v2/top-headlines?apiKey={NEWSAPI_KEY}&pageSize=100&language=en"
    resp = safe_get_json(url, "NewsAPI")
    if not resp:
        return []
    raw = resp.get("articles", []) or []
    out = []
    for a in raw:
        if not isinstance(a, dict):
            continue
        title = a.get("title")
        published = a.get("publishedAt")
        if not title or not published:
            continue
        if not within_last_hours(published, LOOKBACK_HOURS):
            continue
        out.append({
            "published_at": published,
            "source":    (a.get("source") or {}).get("name", "") or "NewsAPI",
            "url":       a.get("url", "") or "",
            "image_url": a.get("urlToImage") or "",
            "headline":  clean_text(title),
            "summary":   clean_text(a.get("description", "") or ""),
        })
    print(f"[DEBUG] NewsAPI kept {len(out)} items (raw={len(raw)})")
    return out


def fetch_all_currents():
    print("[DEBUG] Fetching CurrentsAPI (once)")
    url = f"https://api.currentsapi.services/v1/latest-news?apiKey={CURRENTS_KEY}&language=en"
    resp = safe_get_json(url, "CurrentsAPI")
    if not resp:
        return []
    raw = resp.get("news", []) or []
    out = []
    for a in raw:
        if not isinstance(a, dict):
            continue
        title = a.get("title")
        published = a.get("published")
        if not title or not published:
            continue
        if not within_last_hours(published, LOOKBACK_HOURS):
            continue
        out.append({
            "published_at": published,
            "source":    a.get("source", "") or "Currents",
            "url":       a.get("url", "") or "",
            "image_url": a.get("image") or "",
            "headline":  clean_text(title),
            "summary":   clean_text(a.get("description", "") or ""),
        })
    print(f"[DEBUG] CurrentsAPI kept {len(out)} items (raw={len(raw)})")
    return out


def fetch_all_newsdata():
    print("[DEBUG] Fetching Newsdata.io (once)")
    url = f"https://newsdata.io/api/1/news?apikey={NEWSDATA_KEY}&language=en"
    resp = safe_get_json(url, "Newsdata.io")
    if not resp:
        return []
    raw = resp.get("results", []) or []
    out = []
    for a in raw:
        if not isinstance(a, dict):
            continue
        title = a.get("title")
        published = a.get("pubDate")
        if not title or not published:
            continue
        if not within_last_hours(published, LOOKBACK_HOURS):
            continue
        out.append({
            "published_at": published,
            "source":    a.get("source_id", "") or "Newsdata",
            "url":       a.get("link", "") or "",
            "image_url": a.get("image_url") or "",
            "headline":  clean_text(title),
            "summary":   clean_text(a.get("description", "") or ""),
        })
    print(f"[DEBUG] Newsdata kept {len(out)} items (raw={len(raw)})")
    return out


# =========================================================
# RSS FETCHERS
# =========================================================

def text_of_first(node, tag_endswith: str) -> str:
    tag_lower = tag_endswith.lower()
    for child in node.iter():
        if child.tag.lower().endswith(tag_lower):
            if child.text and child.text.strip():
                return child.text.strip()
    return ""


def parse_feed_title(root) -> str:
    chan = root.find(".//channel")
    if chan is not None:
        t = text_of_first(chan, "title")
        if t:
            return clean_text(t)
    t = text_of_first(root, "title")
    return clean_text(t) if t else ""


def find_image_in_item(item_node) -> str:
    """
    Returns the highest-resolution image from an RSS item.

    Prefers the largest media:content / media:thumbnail (by width attribute).
    Falls back to <enclosure> if no media image found.
    Done in a single pass over descendants.
    """
    best_url = ""
    best_width = -1
    enclosure_url = ""

    for child in item_node.iter():
        tag = child.tag.lower()

        # media:content and media:thumbnail
        if tag.endswith("content") or tag.endswith("thumbnail"):
            url = child.attrib.get("url") or child.attrib.get("href")
            if url and isinstance(url, str) and url.startswith("http"):
                try:
                    width = int(child.attrib.get("width", 0))
                except Exception:
                    width = 0
                if width > best_width:
                    best_width = width
                    best_url = url

        # enclosure (fallback)
        elif tag.endswith("enclosure") and not enclosure_url:
            url = child.attrib.get("url")
            typ = (child.attrib.get("type") or "").lower()
            if (
                url
                and isinstance(url, str)
                and url.startswith("http")
                and ("image" in typ or typ == "")
            ):
                enclosure_url = url

    if best_url:
        print(f"[DEBUG] Selected RSS image width={best_width}: {best_url}")
        return best_url

    return enclosure_url


# =========================================================
# IMAGE ENGINE — production-quality pipeline
# =========================================================

# All patterns compiled once at module level.

# Meta-tag patterns: og:image, og:image:secure_url, twitter:image
# Each pattern handles both attribute orderings (property/content vs content/property).
_META_PATTERNS = [
    # og:image
    re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',          re.IGNORECASE),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',          re.IGNORECASE),
    # og:image:secure_url
    re.compile(r'<meta[^>]+property=["\']og:image:secure_url["\'][^>]+content=["\']([^"\']+)["\']', re.IGNORECASE),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image:secure_url["\']', re.IGNORECASE),
    # twitter:image
    re.compile(r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',         re.IGNORECASE),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image["\']',         re.IGNORECASE),
]

# JSON-LD <script type="application/ld+json"> block extractor
_JSONLD_SCRIPT_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)

# Width parameter patterns used to detect low-quality images
_LOW_QUALITY_WIDTH_PARAM_RE = re.compile(r'[?&]width=(\d+)', re.IGNORECASE)

# BBC path patterns: /standard/NNN/ or /NNN/ (digits only segment)
_BBC_STANDARD_RE  = re.compile(r'(/standard/)(\d+)(/)' )
_BBC_SEGMENT_RE   = re.compile(r'(/)(\d{3,4})(/)' )

# Guardian width query param
_GUARDIAN_WIDTH_RE = re.compile(r'([?&]width=)(\d+)', re.IGNORECASE)

# ESPN combiner / small image indicators
_ESPN_COMBINER_RE  = re.compile(r'(combiner)', re.IGNORECASE)
_ESPN_SIZE_RE      = re.compile(r'[?&](w|h|width|height)=(\d+)', re.IGNORECASE)

# Patterns for images we should always reject
_REJECT_PATTERNS = re.compile(
    r'(logo|icon|avatar|favicon|placeholder|sprite|blank|pixel|1x1|badge|button'
    r'|gravatar|profile.pic|author|writer|correspondent|reporter|byline)',
    re.IGNORECASE,
)

# SVG extension check
_SVG_RE = re.compile(r'\.svg(\?|$)', re.IGNORECASE)

# Width value we consider "low quality"
_LOW_WIDTH_THRESHOLD = IMAGE_MIN_WIDTH   # 800 px


def _is_junk_image(url: str) -> bool:
    """
    Returns True if the URL should never be used as an article image:
    logos, icons, avatars, favicons, SVGs, placeholders.
    """
    if not url:
        return True
    if _SVG_RE.search(url):
        return True
    if _REJECT_PATTERNS.search(url):
        return True
    return False


def _rss_image_width(url: str) -> int:
    """
    Extracts the declared pixel width from an RSS image URL's query string,
    or from known path patterns (BBC /standard/NNN/).
    Returns 0 if no width indicator is found (treated as unknown / possibly OK).
    """
    if not url:
        return 0

    # ?width=NNN or &width=NNN
    m = _LOW_QUALITY_WIDTH_PARAM_RE.search(url)
    if m:
        return int(m.group(1))

    # BBC /standard/NNN/
    m = _BBC_STANDARD_RE.search(url)
    if m:
        return int(m.group(2))

    return 0


def _is_low_quality(url: str) -> bool:
    """
    Returns True if the image URL is detectably low quality:
    - declared width below threshold in URL params or path
    - junk image (logo / icon / avatar / svg / placeholder)
    """
    if _is_junk_image(url):
        return True
    w = _rss_image_width(url)
    if w > 0 and w < _LOW_WIDTH_THRESHOLD:
        return True
    return False


def _resolve_url(img_url: str, base_url: str) -> str:
    """Resolve relative image URLs against the article base URL."""
    if not img_url:
        return ""
    if img_url.startswith("http"):
        return img_url
    if base_url:
        try:
            return urljoin(base_url, img_url)
        except Exception:
            pass
    return ""


# ------------------------------------------------------------------
# Publisher-specific URL upgraders
# ------------------------------------------------------------------

def _upgrade_guardian(url: str) -> str:
    """
    Upgrade Guardian image from ?width=NNN to ?width=1600.
    Handles both ?width=... and &width=... positions.
    """
    upgraded = _GUARDIAN_WIDTH_RE.sub(r'\g<1>1600', url)
    if upgraded != url:
        print(f"[DEBUG] Upgraded Guardian image: {url} -> {upgraded}")
    return upgraded


def _upgrade_bbc(url: str) -> str:
    """
    Upgrade BBC image URLs:
      /standard/240/ -> /standard/1024/
      /240/          -> /1024/   (segment-only pattern)
    """
    upgraded = _BBC_STANDARD_RE.sub(r'\g<1>1024\g<3>', url)
    if upgraded != url:
        print(f"[DEBUG] Upgraded BBC image (standard path): {url} -> {upgraded}")
        return upgraded

    upgraded = _BBC_SEGMENT_RE.sub(r'\g<1>1024\g<3>', url)
    if upgraded != url:
        print(f"[DEBUG] Upgraded BBC image (segment path): {url} -> {upgraded}")
    return upgraded


def _upgrade_espn(url: str) -> str:
    """
    Upgrade ESPN image URLs to highest supported resolution.
    - Sets w= / width= params to 1200.
    - Drops h= / height= params (ESPN serves proportional height automatically).
    - Preserves URL structure correctly including ? separator.
    """
    if not _ESPN_COMBINER_RE.search(url) and not _ESPN_SIZE_RE.search(url):
        return url

    def _replace_size(m):
        key = m.group(1).lower()
        if key in ("h", "height"):
            return ""   # drop height params
        return f"{m.group(1)}=1200"

    upgraded = _ESPN_SIZE_RE.sub(_replace_size, url)
    # Clean up artifacts left by dropped params: &&, ?&, trailing & or ?
    upgraded = re.sub(r'&&+', '&', upgraded)
    upgraded = re.sub(r'\?&', '?', upgraded)
    upgraded = upgraded.rstrip('?&')
    # Fix case where sub removed the only param and left an orphaned separator
    upgraded = re.sub(r'([^?&])(w=|width=)', r'\1?\2', upgraded) if '?' not in upgraded and ('w=' in upgraded or 'width=' in upgraded) else upgraded

    if upgraded != url:
        print(f"[DEBUG] Upgraded ESPN image: {url} -> {upgraded}")
    return upgraded


def _apply_publisher_upgrade(url: str, article_url: str) -> str:
    """
    Applies the correct publisher-specific URL upgrade based on the article domain.
    Returns the upgraded URL (may be unchanged if no rule matched).
    """
    if not url or not article_url:
        return url

    domain = domain_from_url(article_url)

    if "theguardian.com" in domain or "guardian.co.uk" in domain:
        return _upgrade_guardian(url)

    if "bbc.co.uk" in domain or "bbc.com" in domain:
        return _upgrade_bbc(url)

    if "espn.com" in domain or "espn.go.com" in domain:
        return _upgrade_espn(url)

    return url


# ------------------------------------------------------------------
# URL validator
# ------------------------------------------------------------------

def _validate_image_url(url: str) -> bool:
    """
    Issues a HEAD request (falls back to GET with stream) to confirm the URL
    returns a 2xx response with an image content-type.
    Uses OG_IMAGE_TIMEOUT to stay fast.
    Returns True if valid, False otherwise.
    """
    if not url or not url.startswith("http"):
        return False
    try:
        r = requests.head(
            url,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=OG_IMAGE_TIMEOUT,
            allow_redirects=True,
        )
        if r.status_code == 405:
            # Server doesn't support HEAD — fall back to GET with stream
            r = requests.get(
                url,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=OG_IMAGE_TIMEOUT,
                stream=True,
            )
        ct = (r.headers.get("Content-Type") or "").lower()
        ok = r.status_code < 400 and ("image" in ct or ct == "")
        if ok:
            print(f"[DEBUG] Validation passed: {url}")
        return ok
    except Exception:
        return False


# ------------------------------------------------------------------
# JSON-LD image extractor
# ------------------------------------------------------------------

def _extract_jsonld_image(html: str, base_url: str) -> str:
    """
    Scans all <script type="application/ld+json"> blocks in the page HTML
    and extracts the first usable image URL.

    Supports:
      - image: "url"
      - image: { url: "..." }
      - image: [ { url: "..." }, ... ]   (array)
      - image: [ "url", ... ]            (array of strings)
    """
    for m in _JSONLD_SCRIPT_RE.finditer(html):
        raw = m.group(1).strip()
        try:
            data = json.loads(raw)
        except Exception:
            continue

        # ld+json may be a list of graph nodes
        nodes = data if isinstance(data, list) else [data]

        for node in nodes:
            if not isinstance(node, dict):
                continue
            img = node.get("image")
            if not img:
                continue

            # image: "url-string"
            if isinstance(img, str):
                resolved = _resolve_url(img, base_url)
                if resolved and not _is_junk_image(resolved):
                    print(f"[DEBUG] Using JSON-LD image (string): {resolved}")
                    return resolved

            # image: { url: "..." } or { "@type": "ImageObject", "url": "..." }
            if isinstance(img, dict):
                u = img.get("url") or img.get("contentUrl") or ""
                resolved = _resolve_url(u, base_url)
                if resolved and not _is_junk_image(resolved):
                    print(f"[DEBUG] Using JSON-LD image (object): {resolved}")
                    return resolved

            # image: [ ... ]
            if isinstance(img, list):
                for entry in img:
                    if isinstance(entry, str):
                        resolved = _resolve_url(entry, base_url)
                        if resolved and not _is_junk_image(resolved):
                            print(f"[DEBUG] Using JSON-LD image (array/string): {resolved}")
                            return resolved
                    if isinstance(entry, dict):
                        u = entry.get("url") or entry.get("contentUrl") or ""
                        resolved = _resolve_url(u, base_url)
                        if resolved and not _is_junk_image(resolved):
                            print(f"[DEBUG] Using JSON-LD image (array/object): {resolved}")
                            return resolved

    return ""


# ------------------------------------------------------------------
# Core article-page image scraper
# ------------------------------------------------------------------

def _scrape_page_image(article_url: str) -> str:
    """
    Fetches the article page once and extracts the best image using:
      1. og:image
      2. og:image:secure_url
      3. twitter:image
      4. JSON-LD image / image.url / image array
    Returns empty string on any failure.
    Relative URLs are resolved against article_url.
    """
    if not article_url:
        return ""
    try:
        r = requests.get(
            article_url,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=OG_IMAGE_TIMEOUT,
            allow_redirects=True,
        )
        if r.status_code != 200:
            return ""
        html      = r.text
        final_url = r.url   # actual URL after any redirects

        # 1–3: meta tag candidates (og:image, og:image:secure_url, twitter:image)
        for pat in _META_PATTERNS:
            m = pat.search(html)
            if m:
                candidate = _resolve_url(m.group(1).strip(), final_url)
                if candidate and not _is_junk_image(candidate):
                    print(f"[DEBUG] Trying Open Graph image: {candidate}")
                    return candidate

        # 4: JSON-LD
        candidate = _extract_jsonld_image(html, final_url)
        if candidate:
            return candidate

    except Exception:
        pass
    return ""


# ------------------------------------------------------------------
# Public entry-point used by enrich_images_parallel
# ------------------------------------------------------------------

def _best_image_for_item(article_url: str, rss_image: str) -> str:
    """
    Full image resolution pipeline for one article:

    1. Try publisher-specific URL upgrade of the RSS image.
    2. If RSS image is missing OR low-quality:
         a. Scrape the article page for og:image / secure_url / twitter:image / JSON-LD.
         b. If found, validate it; use it if valid.
         c. Otherwise try the publisher-upgraded RSS URL (validate it).
         d. Fall back to the original RSS image if nothing better was found.
    3. If RSS image is acceptable (width >= threshold):
         a. Still apply publisher upgrade (Guardian / BBC / ESPN).
         b. Validate upgraded URL; fall back to original RSS if upgrade fails.

    Never returns a junk image (logo / icon / avatar / SVG / placeholder).
    """
    rss_image = rss_image or ""

    # Reject outright junk from the RSS feed
    if _is_junk_image(rss_image):
        rss_image = ""

    low_quality = not rss_image or _is_low_quality(rss_image)

    if low_quality:
        if rss_image:
            print(f"[DEBUG] Low-quality RSS image detected: {rss_image}")
        else:
            print(f"[DEBUG] No RSS image for: {article_url}")

        # Try the article page
        page_img = _scrape_page_image(article_url)
        if page_img and not _is_junk_image(page_img):
            # Apply publisher upgrade to the page image too
            upgraded_page = _apply_publisher_upgrade(page_img, article_url)
            if upgraded_page != page_img:
                if _validate_image_url(upgraded_page):
                    return upgraded_page
                print(f"[DEBUG] Falling back to RSS image (upgraded page failed): {rss_image}")
            if _validate_image_url(page_img):
                return page_img

        # Page scrape failed — try upgrading the low-quality RSS URL
        if rss_image:
            upgraded_rss = _apply_publisher_upgrade(rss_image, article_url)
            if upgraded_rss != rss_image and _validate_image_url(upgraded_rss):
                return upgraded_rss

        # Last resort: return whatever RSS gave us (even if low-quality)
        if rss_image:
            print(f"[DEBUG] Falling back to RSS image: {rss_image}")
        return rss_image

    else:
        # RSS image is acceptable quality — still try publisher upgrade
        upgraded = _apply_publisher_upgrade(rss_image, article_url)
        if upgraded != rss_image:
            if _validate_image_url(upgraded):
                return upgraded
            print(f"[DEBUG] Falling back to RSS image (upgrade validation failed): {rss_image}")
        return rss_image


def enrich_images_parallel(items: list) -> list:
    """
    Enriches image_url for every item in the pool using the full image pipeline.

    Items that need enrichment:
      - missing image_url
      - low-quality image_url (width below threshold, known bad pattern)
      - junk images (logo / icon / svg / placeholder)

    Uses a thread pool (OG_IMAGE_WORKERS) to avoid serial blocking.
    """
    needs_enrichment = [
        i for i, a in enumerate(items)
        if not a.get("image_url") or _is_low_quality(a.get("image_url", ""))
    ]

    if not needs_enrichment:
        return items

    print(f"[DEBUG] Image enrichment needed for {len(needs_enrichment)}/{len(items)} items")

    def _enrich(idx):
        a         = items[idx]
        rss_img   = a.get("image_url", "")
        art_url   = a.get("url", "")
        best      = _best_image_for_item(art_url, rss_img)
        return idx, best

    with ThreadPoolExecutor(max_workers=OG_IMAGE_WORKERS) as executor:
        futures = {executor.submit(_enrich, i): i for i in needs_enrichment}
        for future in as_completed(futures):
            try:
                idx, img = future.result()
                if img:
                    items[idx]["image_url"] = img
            except Exception as e:
                print(f"[WARN] Image enrichment error: {e}")

    return items


def fetch_rss_feed_xml(feed_url: str):
    """
    Fetches and parses one RSS/Atom feed.
    Returns raw items WITHOUT og:image enrichment so enrichment can be batched.
    """
    xml_text = safe_get_text_with_retry(feed_url, f"RSS {feed_url}")
    if not xml_text:
        return []

    try:
        root = ET.fromstring(xml_text)
    except Exception as e:
        print(f"[WARN] RSS parse failed: {feed_url} -> {e}")
        return []

    feed_title = parse_feed_title(root)
    if not feed_title:
        feed_title = domain_from_url(feed_url) or "RSS"

    out = []

    # RSS <item>
    for it in root.findall(".//item"):
        title = text_of_first(it, "title")
        link  = text_of_first(it, "link")
        pub   = text_of_first(it, "pubDate") or text_of_first(it, "date")
        desc  = text_of_first(it, "description")

        if not title or not link or not pub:
            continue
        if not within_last_hours(pub, LOOKBACK_HOURS):
            continue

        out.append({
            "published_at": pub,
            "source":    feed_title,
            "url":       link,
            "image_url": find_image_in_item(it),
            "headline":  clean_text(title),
            "summary":   clean_text(desc),
        })

    # Atom <entry>
    for ent in root.findall(".//{http://www.w3.org/2005/Atom}entry"):
        title   = text_of_first(ent, "title")
        updated = text_of_first(ent, "updated") or text_of_first(ent, "published")
        summary = text_of_first(ent, "summary") or text_of_first(ent, "content")

        link = ""
        for l in ent.iter():
            if l.tag.lower().endswith("link"):
                href = l.attrib.get("href")
                if href and href.startswith("http"):
                    link = href
                    break

        if not title or not link or not updated:
            continue
        if not within_last_hours(updated, LOOKBACK_HOURS):
            continue

        out.append({
            "published_at": updated,
            "source":    feed_title,
            "url":       link,
            "image_url": find_image_in_item(ent),
            "headline":  clean_text(title),
            "summary":   clean_text(summary),
        })

    return out


def fetch_all_rss_cached(feed_urls: list) -> dict:
    """
    Fetches each feed URL exactly once, returns a dict {url: [items]}.
    This cache is reused for both the global pool and per-category pools,
    eliminating duplicate network requests.
    """
    cache = {}
    for url in feed_urls:
        if url not in cache:
            cache[url] = fetch_rss_feed_xml(url)
    return cache


def items_from_cache(cache: dict, feed_urls: list) -> list:
    """Returns a flat list of items for the given feed URLs from the cache."""
    out = []
    for url in feed_urls:
        out.extend(cache.get(url, []))
    return out


# =========================================================
# DEDUPE + BUCKET BUILDING
# =========================================================

def dedupe(items):
    seen = set()
    out = []
    for a in sorted(items, key=dt_for_sort, reverse=True):
        key = normalize_headline_key(a.get("headline", ""))
        if not key:
            continue
        if key in seen:
            continue
        seen.add(key)
        out.append(a)
    return out


def matches_keywords(item, keywords):
    text = (item.get("headline", "") + " " + item.get("summary", "")).lower()
    for k in keywords:
        if k.lower() in text:
            return True
    return False


def pick_items(pool_sorted, used_keys, want, predicate=None):
    picked = []
    for a in pool_sorted:
        key = normalize_headline_key(a.get("headline", ""))
        if not key or key in used_keys:
            continue
        if predicate and not predicate(a):
            continue
        picked.append(a)
        used_keys.add(key)
        if len(picked) >= want:
            break
    return picked


def build_all_buckets(pool_all, pool_by_category):
    buckets = {}
    used_keys = set()
    pool_sorted = sorted(pool_all, key=dt_for_sort, reverse=True)

    def is_breaking(a):
        dt = parse_datetime_any(a.get("published_at"))
        if not dt:
            return False
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt) <= timedelta(hours=BREAKING_HOURS)

    breaking = pick_items(pool_sorted, used_keys, MAX_PER_BUCKET, predicate=is_breaking)
    if len(breaking) < MAX_PER_BUCKET:
        breaking += pick_items(pool_sorted, used_keys, MAX_PER_BUCKET - len(breaking))
    buckets["breaking"] = breaking

    trending = pick_items(
        pool_sorted, used_keys, MAX_PER_BUCKET,
        predicate=lambda a: matches_keywords(a, TRENDING_KEYWORDS),
    )
    if len(trending) < MAX_PER_BUCKET:
        trending += pick_items(pool_sorted, used_keys, MAX_PER_BUCKET - len(trending))
    buckets["trending"] = trending

    top_headlines = pick_items(pool_sorted, used_keys, MAX_PER_BUCKET)
    buckets["top headlines"] = top_headlines

    major_order = [
        "General News",
        "World News",
        "Politics",
        "Technology",
        "Sports",
        "Health & Fitness",
        "Entertainment",
    ]

    for cat in major_order:
        cat_pool_sorted = sorted(pool_by_category.get(cat, []), key=dt_for_sort, reverse=True)
        picked = pick_items(cat_pool_sorted, used_keys, MAX_PER_BUCKET)

        if len(picked) < MAX_PER_BUCKET:
            kws = CATEGORY_KEYWORDS.get(cat, [])
            picked += pick_items(
                pool_sorted,
                used_keys,
                MAX_PER_BUCKET - len(picked),
                predicate=(lambda a, kk=kws: matches_keywords(a, kk)) if kws else None,
            )

        if len(picked) < MAX_PER_BUCKET:
            picked += pick_items(pool_sorted, used_keys, MAX_PER_BUCKET - len(picked))

        buckets[cat] = picked

    return buckets


# =========================================================
# OUTPUT TO TEXT FILE (optional)
# =========================================================

def write_digest_txt(buckets: dict):
    now = datetime.now().strftime("%Y-%m-%d_%H%M")
    filename = f"headline_digest_{now}.txt"

    lines = []
    lines.append("VIRAL NEWS — HEADLINE DIGEST")
    lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    output_order = [
        "breaking",
        "trending",
        "top headlines",
        "General News",
        "World News",
        "Politics",
        "Technology",
        "Sports",
        "Health & Fitness",
        "Entertainment",
    ]

    for section in output_order:
        items = buckets.get(section, [])
        lines.append("=" * 70)
        lines.append(section.upper())
        lines.append("=" * 70)
        lines.append("")

        if not items:
            lines.append("(no items)")
            lines.append("")
            continue

        for i, a in enumerate(items, 1):
            headline = a.get("headline", "")
            source   = a.get("source", "")
            url      = a.get("url", "")
            img      = a.get("image_url", "")
            pub      = a.get("published_at", "")
            ago      = format_time_ago(pub)

            lines.append(f"{i}. {headline}")
            lines.append(f"   Source: {source} | Time: {ago}")
            lines.append(f"   Link: {url}")
            if img:
                lines.append(f"   Image: {img}")
            lines.append("")

    with open(filename, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"[SUCCESS] Wrote digest file: {filename}")


# =========================================================
# DB SAVE
# =========================================================

def save_all_buckets_to_db(buckets: dict):
    """
    Opens a single DB connection and saves all buckets in one session,
    replacing the original pattern of 10 separate connect/disconnect cycles.
    """
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur  = conn.cursor()
        now  = datetime.now(timezone.utc)

        for category, articles in buckets.items():
            if not articles:
                print(f"[WARNING] No articles to save for {category}")
                continue

            success = 0
            for a in articles:
                published_at_dt = parse_datetime_any(a.get("published_at"))
                if not published_at_dt:
                    published_at_dt = now
                if published_at_dt.tzinfo is None:
                    published_at_dt = published_at_dt.replace(tzinfo=timezone.utc)

                headline = a.get("headline", "") or ""
                summary  = a.get("summary", "")  or ""

                try:
                    cur.execute(
                        """
                        INSERT INTO highlighted_headlines
                            (published_at, created_at, source, url, type, image_url,
                             headline, summary, category, generated)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,FALSE)
                        ON CONFLICT (headline) DO UPDATE SET
                            published_at = EXCLUDED.published_at,
                            created_at   = EXCLUDED.created_at,
                            source       = EXCLUDED.source,
                            url          = EXCLUDED.url,
                            type         = EXCLUDED.type,
                            image_url    = EXCLUDED.image_url,
                            summary      = EXCLUDED.summary,
                            category     = EXCLUDED.category
                        """,
                        (
                            published_at_dt,
                            now,
                            a.get("source", "")    or "",
                            a.get("url", "")       or "",
                            category,
                            a.get("image_url", "") or "",
                            headline,
                            summary,
                            category,
                        ),
                    )
                    success += 1
                except Exception as e:
                    print(f"[WARN] DB skip: {headline[:80]} -> {e}")

            print(f"[SUCCESS] Saved {success}/{len(articles)} articles for {category}")

        conn.commit()
        cur.close()
        conn.close()

    except Exception as e:
        print(f"[ERROR] DB connection failed: {e}")


# =========================================================
# MAIN
# =========================================================

def main():
    # ---- Collect from external APIs ----
    pool_all = []
    pool_all += fetch_all_gnews()
    pool_all += fetch_all_newsapi()
    pool_all += fetch_all_currents()
    pool_all += fetch_all_newsdata()

    # ---- Fetch ALL RSS feeds exactly once, build a URL → items cache ----
    print(f"[DEBUG] Fetching RSS feeds (unique count: {len(RSS_FEEDS_ALL)})")
    rss_cache = fetch_all_rss_cached(RSS_FEEDS_ALL)

    # Global pool: all RSS items combined
    rss_all_items = items_from_cache(rss_cache, RSS_FEEDS_ALL)
    pool_all += rss_all_items
    pool_all = dedupe(pool_all)

    if not pool_all:
        print("[ERROR] No headlines collected. (APIs may be blocked and RSS may be unreachable.)")
        return

    # ---- Enrich images in parallel: missing + low-quality RSS images ----
    needs = sum(1 for a in pool_all if not a.get("image_url") or _is_low_quality(a.get("image_url", "")))
    print(f"[DEBUG] Image pipeline: {needs}/{len(pool_all)} items need enrichment")
    pool_all = enrich_images_parallel(pool_all)

    # ---- Per-category pools: reuse RSS cache, no duplicate fetches ----
    pool_by_category = {}
    for cat, feeds in RSS_FEEDS_BY_CATEGORY.items():
        print(f"[DEBUG] Building pool for category: {cat}")
        items = items_from_cache(rss_cache, feeds)
        pool_by_category[cat] = dedupe(items)

    # ---- Build buckets ----
    buckets = build_all_buckets(pool_all, pool_by_category)

    # ---- Persist to DB (single connection for all categories) ----
    save_all_buckets_to_db(buckets)

    # ---- Optional digest file ----
    if WRITE_DIGEST:
        write_digest_txt(buckets)


if __name__ == "__main__":
    main()
