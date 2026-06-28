# --- MUST BE FIRST (before any 3rd-party imports) ---
import sys, subprocess, os

def ensure_requirements():
    req = os.path.join(os.path.dirname(__file__), "requirements.txt")
    if os.path.exists(req):
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", req])

ensure_requirements()

# --- now safe to import installed packages ---
import re
import time
import requests
import psycopg as psycopg2
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
from urllib.parse import urlparse


# =========================================================
# CONFIG
# =========================================================

DATABASE_URL = "postgresql://universalnews_user:V5niNC00UBFDXwyOvFJhCLjiYHFXZi8b@dpg-d4a28v7diees73cr0bm0-a.virginia-postgres.render.com/universalnews"

# APIs (optional; some may be rate-limited)
NEWSAPI_KEY = "a72047b413fb4ebcb17d351ead96da4b"
CURRENTS_KEY = "1bJ9VpAqWsHbNTMHOKjiiP2dQ-roqtpFYestilkyTyxWymcI"
NEWSDATA_KEY = "pub_c9bab3728f7c4c55a8872c03b6630b85"
GNEWS_KEY = "a005110fc9afabcc0fc303f749e445f4"

LOOKBACK_HOURS = 24
HTTP_TIMEOUT = 12

# Retries for RSS/network flakiness
RSS_RETRIES = 3              # total attempts
RSS_BACKOFF_SECONDS = 2      # exponential backoff base (2, 4, 8...)

# How many per bucket
MAX_PER_BUCKET = 3

# Special buckets timing
BREAKING_HOURS = 6

# Write digest file (Notepad/Word friendly). Set False to disable (e.g. on Render).
WRITE_DIGEST = True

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
# RSS FEEDS (FIXED replacements)
# - Removed CNN (SSL EOF issue on your machine)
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

RSS_FEEDS_ALL = sorted({u for lst in RSS_FEEDS_BY_CATEGORY.values() for u in lst})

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

    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        pass

    try:
        m = re.search(r"([+-]\d{2})(\d{2})$", s)
        if m:
            s2 = s[:-5] + f"{m.group(1)}:{m.group(2)}"
            return datetime.fromisoformat(s2)
    except Exception:
        pass

    try:
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        return dt.replace(tzinfo=timezone.utc)
    except Exception:
        pass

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
            sleep_s = RSS_BACKOFF_SECONDS ** attempt  # 2, 4, 8...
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
            "source": (a.get("source") or {}).get("name", "") or "GNews",
            "url": a.get("url", "") or "",
            "image_url": a.get("image") or "",
            "headline": clean_text(title),
            "summary": clean_text(a.get("description", "") or "")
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
            "source": (a.get("source") or {}).get("name", "") or "NewsAPI",
            "url": a.get("url", "") or "",
            "image_url": a.get("urlToImage") or "",
            "headline": clean_text(title),
            "summary": clean_text(a.get("description", "") or "")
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
            "source": a.get("source", "") or "Currents",
            "url": a.get("url", "") or "",
            "image_url": a.get("image") or "",
            "headline": clean_text(title),
            "summary": clean_text(a.get("description", "") or "")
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
            "source": a.get("source_id", "") or "Newsdata",
            "url": a.get("link", "") or "",
            "image_url": a.get("image_url") or "",
            "headline": clean_text(title),
            "summary": clean_text(a.get("description", "") or "")
        })
    print(f"[DEBUG] Newsdata kept {len(out)} items (raw={len(raw)})")
    return out

# =========================================================
# RSS FETCHERS
# =========================================================

def text_of_first(node, tag_endswith: str) -> str:
    for child in node.iter():
        if child.tag.lower().endswith(tag_endswith.lower()):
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
    Returns the highest-resolution image available from an RSS item.

    Fixes blurry Guardian (and other RSS) images by selecting the
    largest media:content/media:thumbnail instead of the first one.
    """

    best_url = ""
    best_width = -1

    # Look through every media:content and media:thumbnail
    for child in item_node.iter():
        tag = child.tag.lower()

        if tag.endswith("content") or tag.endswith("thumbnail"):
            url = child.attrib.get("url") or child.attrib.get("href")

            if not url or not isinstance(url, str):
                continue

            if not url.startswith("http"):
                continue

            # Read the width attribute if available
            try:
                width = int(child.attrib.get("width", 0))
            except Exception:
                width = 0

            # Keep the largest image found
            if width > best_width:
                best_width = width
                best_url = url

    if best_url:
        print(f"[DEBUG] Selected RSS image width={best_width}: {best_url}")
        return best_url

    # Fallback to enclosure images
    for child in item_node.iter():
        if child.tag.lower().endswith("enclosure"):
            url = child.attrib.get("url")
            typ = (child.attrib.get("type") or "").lower()

            if (
                url
                and isinstance(url, str)
                and url.startswith("http")
                and ("image" in typ or typ == "")
            ):
                return url

    return ""


def get_best_image(article_url: str, rss_image: str = "") -> str:
    """Prefer og:image/twitter:image, otherwise use RSS image."""
    if article_url:
        try:
            r=requests.get(article_url,headers={"User-Agent":"Mozilla/5.0"},timeout=HTTP_TIMEOUT)
            if r.status_code==200:
                html=r.text
                pats=[
                    r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
                    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
                    r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
                    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image["\']',
                ]
                for p in pats:
                    m=re.search(p,html,re.IGNORECASE)
                    if m:
                        u=m.group(1).strip()
                        if u.startswith("http"):
                            return u
        except Exception:
            pass
    return rss_image or ""


def fetch_rss_feed(feed_url: str):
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

    for it in root.findall(".//item"):
        title = text_of_first(it, "title")
        link = text_of_first(it, "link")
        pub = text_of_first(it, "pubDate") or text_of_first(it, "date")
        desc = text_of_first(it, "description")

        if not title or not link or not pub:
            continue
        if not within_last_hours(pub, LOOKBACK_HOURS):
            continue

        img = get_best_image(link, find_image_in_item(it))

        out.append({
            "published_at": pub,
            "source": feed_title,
            "url": link,
            "image_url": img or "",
            "headline": clean_text(title),
            "summary": clean_text(desc)
        })

    for ent in root.findall(".//{http://www.w3.org/2005/Atom}entry"):
        title = text_of_first(ent, "title")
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

        img = get_best_image(link, find_image_in_item(ent))

        out.append({
            "published_at": updated,
            "source": feed_title,
            "url": link,
            "image_url": img or "",
            "headline": clean_text(title),
            "summary": clean_text(summary)
        })

    return out

def fetch_all_rss(feed_urls):
    out = []
    for u in feed_urls:
        out.extend(fetch_rss_feed(u))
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

    trending = pick_items(pool_sorted, used_keys, MAX_PER_BUCKET,
                          predicate=lambda a: matches_keywords(a, TRENDING_KEYWORDS))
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
        "Entertainment"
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
                predicate=(lambda a, kk=kws: matches_keywords(a, kk)) if kws else None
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
            source = a.get("source", "")
            url = a.get("url", "")
            img = a.get("image_url", "")
            pub = a.get("published_at", "")
            ago = format_time_ago(pub)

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

def save_to_db(articles, category):
    if not articles:
        print(f"[WARNING] No articles to save for {category}")
        return

    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()

        now = datetime.now(timezone.utc)
        success = 0

        for a in articles:
            published_at_dt = parse_datetime_any(a.get("published_at"))
            if not published_at_dt:
                published_at_dt = now
            if published_at_dt.tzinfo is None:
                published_at_dt = published_at_dt.replace(tzinfo=timezone.utc)

            headline = a.get("headline", "") or ""
            summary = a.get("summary", "") or ""

            try:
                cur.execute(
                    """
                    INSERT INTO highlighted_headlines
                        (published_at, created_at, source, url, type, image_url, headline, summary, category, generated)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,FALSE)
                    ON CONFLICT (headline) DO UPDATE SET
                        published_at = EXCLUDED.published_at,
                        created_at = EXCLUDED.created_at,
                        source = EXCLUDED.source,
                        url = EXCLUDED.url,
                        type = EXCLUDED.type,
                        image_url = EXCLUDED.image_url,
                        summary = EXCLUDED.summary,
                        category = EXCLUDED.category
                    """,
                    (
                        published_at_dt,
                        now,
                        a.get("source", "") or "",
                        a.get("url", "") or "",
                        category,
                        a.get("image_url", "") or "",
                        headline,
                        summary,
                        category
                    )
                )
                success += 1
            except Exception as e:
                print(f"[WARN] DB skip: {headline[:80]} -> {e}")

        conn.commit()
        cur.close()
        conn.close()
        print(f"[SUCCESS] Saved {success}/{len(articles)} articles for {category}")

    except Exception as e:
        print(f"[ERROR] Failed to save articles for {category}: {e}")

# =========================================================
# MAIN
# =========================================================

def main():
    pool_all = []

    pool_all += fetch_all_gnews()
    pool_all += fetch_all_newsapi()
    pool_all += fetch_all_currents()
    pool_all += fetch_all_newsdata()

    print(f"[DEBUG] Fetching RSS (ALL) feeds ({len(RSS_FEEDS_ALL)})")
    pool_all += fetch_all_rss(RSS_FEEDS_ALL)

    pool_all = dedupe(pool_all)

    if not pool_all:
        print("[ERROR] No headlines collected. (APIs may be blocked and RSS may be unreachable.)")
        return

    pool_by_category = {}
    for cat, feeds in RSS_FEEDS_BY_CATEGORY.items():
        print(f"[DEBUG] Fetching RSS feeds for category: {cat} ({len(feeds)})")
        items = fetch_all_rss(feeds)
        pool_by_category[cat] = dedupe(items)

    buckets = build_all_buckets(pool_all, pool_by_category)

    for cat, items in buckets.items():
        save_to_db(items, cat)

    if WRITE_DIGEST:
        write_digest_txt(buckets)

if __name__ == "__main__":
    main()
