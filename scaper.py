import requests
import feedparser
import hashlib
import time
from datetime import datetime, timedelta
from urllib.parse import quote
import psycopg2
import os


DATABASE_URL = "postgresql://universalnews_user:V5niNC00UBFDXwyOvFJhCLjiYHFXZi8b@dpg-d4a28v7diees73cr0bm0-a.virginia-postgres.render.com/universalnews"

# --- API KEYS ---
NEWSAPI_KEY = "a72047b413fb4ebcb17d351ead96da4b"
CURRENTS_KEY = "1bJ9VpAqWsHbNTMHOKjiiP2dQ-roqtpFYestilkyTyxWymcI"
NEWSDATA_KEY = "pub_c9bab3728f7c4c55a8872c03b6630b85"
GNEWS_KEY = "a005110fc9afabcc0fc303f749e445f4"

# --- CATEGORY LIST ---
CATEGORIES = {
    "General News": "general",
    "Breaking News": "breaking",
    "Local News": "local news",
    "World News": "world",
    "Politics": "politics",
    "Government & Policies": "government",
    "Law & Crime": "law crime",
    "Education News": "education",
    "Environment": "environment",
    "Weather & Disasters": "weather disaster",
    "Public Safety": "public safety",
    "Africa News": "africa",
    "Asia News": "asia",
    "Europe News": "europe",
    "Middle East News": "middle east",
    "South America News": "south america",
    "Stock Market": "stock market",
    "Personal Finance": "personal finance",
    "Cryptocurrency": "cryptocurrency",
    "Real Estate": "real estate",
    "Economy & Inflation": "inflation economy",
    "Gadgets & Reviews": "gadgets reviews",
    "Artificial Intelligence": "artificial intelligence",
    "Software & Apps": "software apps",
    "Cybersecurity": "cybersecurity",
    "Celebrity News 1": "celebrity",
    "Celebrity News 2": "celebrity gossip",
    "Celebrity News 3": "famous people",
    "Soccer News 1": "soccer",
    "Soccer News 2": "football news",
    "Soccer News 3": "european football",
    "Sports (General)": "sports",
    "Basketball (NBA)": "nba basketball",
    "Cricket": "cricket",
    "Tennis": "tennis",
    "Olympics": "olympics",
    "Movies": "movies",
    "TV Shows": "tv shows",
    "Music": "music",
    "Influencer News": "influencers",
    "Health & Fitness": "health fitness",
    "Science & Research": "science research",
    "Climate Science": "climate change",
    "Opinion & Editorials": "opinion editorials",
    "Weekly Roundups": "weekly news summary",
    "World News (Alt)": "global news",
    "General News (Alt)": "top stories",
    "Celebrity News 4": "celebrity news",
    "Soccer News 4": "football highlights",
    "Breaking News (Alt)": "breaking updates"
}

# --- UTILS ---
def clean_text(text):
    return text.strip().replace("\n", " ").replace("\r", "") if isinstance(text, str) else ""

def hash_title(title):
    return hashlib.md5(title.encode()).hexdigest()

def within_last_hour(published_time):
    try:
        pub_dt = datetime.strptime(published_time, '%Y-%m-%dT%H:%M:%SZ')
        return datetime.utcnow() - pub_dt <= timedelta(hours=1)
    except Exception:
        return False

# --- FETCH FROM NEWS SOURCES (UPDATED WITH IMAGE + FLAGS) ---
def fetch_from_newsapi(category):
    try:
        url = f"https://newsapi.org/v2/top-headlines?q={quote(category)}&language=en&apiKey={NEWSAPI_KEY}"
        response = requests.get(url, timeout=10).json()
        articles = response.get("articles", [])
        for art in articles:
            art['summary'] = art.get("description", "")
            art['image_url'] = art.get("urlToImage", "")
            art['is_trending'] = True
            art['is_top_headline'] = True
        return articles
    except:
        return []

def fetch_from_currents(category):
    try:
        url = f"https://api.currentsapi.services/v1/search?keywords={quote(category)}&language=en&apiKey={CURRENTS_KEY}"
        response = requests.get(url, timeout=10).json()
        articles = response.get("news", [])
        for art in articles:
            art['summary'] = art.get("description", "")
            art['image_url'] = art.get("image", "")
            art['is_breaking'] = True if "breaking" in category.lower() else False
        return articles
    except:
        return []

def fetch_from_newsdata(category):
    try:
        url = f"https://newsdata.io/api/1/news?apikey={NEWSDATA_KEY}&q={quote(category)}&language=en"
        response = requests.get(url, timeout=10).json()
        articles = response.get("results", [])
        for art in articles:
            art['summary'] = art.get("description", "")
            art['image_url'] = art.get("image_url", "")
        return articles
    except:
        return []

def fetch_from_gnews(category):
    try:
        url = f"https://gnews.io/api/v4/search?q={quote(category)}&lang=en&token={GNEWS_KEY}"
        response = requests.get(url, timeout=10).json()
        articles = response.get("articles", [])
        for art in articles:
            art['summary'] = art.get("description", "")
            art['image_url'] = art.get("image", "")
        return articles
    except:
        return []

def fetch_from_rss(category):
    try:
        rss_url = f"https://news.google.com/rss/search?q={quote(category)}&hl=en-US&gl=US&ceid=US:en"
        feed = feedparser.parse(rss_url)
        return [
            {
                'title': entry.title,
                'summary': entry.get('summary', ''),
                'url': entry.link,
                'source': 'Google RSS',
                'image_url': entry.get('media_thumbnail', [{}])[0].get("url", ""),
                'published': time.strftime('%Y-%m-%dT%H:%M:%SZ', entry.published_parsed)
                if hasattr(entry, 'published_parsed') and entry.published_parsed else ""
            }
            for entry in feed.entries
            if hasattr(entry, 'title') and hasattr(entry, 'link')
        ]
    except:
        return []

# --- FILTER & MERGE (UPDATED TO SKIP MISSING IMAGES) ---
def filter_and_merge_articles(articles):
    seen = set()
    final = []
    for art in articles:
        try:
            if not isinstance(art, dict):
                continue

            title = clean_text(art.get("title", ""))
            if not title or hash_title(title) in seen:
                continue
            seen.add(hash_title(title))

            image_url = art.get("image_url", "")
            if not image_url:
                continue   # 🚨 SKIP IF NO IMAGE

            summary = clean_text(art.get("summary", ""))
            source = art.get("source")
            source_name = source.get("name") if isinstance(source, dict) else source if isinstance(source, str) else "Unknown"

            published = art.get("publishedAt", art.get("published", ""))
            is_latest = within_last_hour(published)

            final.append({
                "title": title,
                "summary": summary,
                "url": art.get("url", ""),
                "source": source_name,
                "published": published,
                "image_url": image_url,
                "is_latest": is_latest,
                "is_trending": art.get("is_trending", False),
                "is_breaking": art.get("is_breaking", False),
                "is_top_headline": art.get("is_top_headline", False)
            })

            if len(final) >= 5:
                break
        except:
            continue
    return final

# --- DATABASE FUNCTION (UPDATED TO SAVE IMAGE + FLAGS) ---
def save_headline_to_postgres(headline, category, source="", url="", published_at=None, summary="", image_url="", flags=None):
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()

        cur.execute("""
        INSERT INTO headlines (headline, category, source, url, published_at, summary, image_url,
            is_trending, is_latest, is_breaking, is_top_headline, created_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            headline,
            category,
            source,
            url,
            published_at if published_at else None,
            summary,
            image_url,
            flags.get("is_trending", False),
            flags.get("is_latest", False),
            flags.get("is_breaking", False),
            flags.get("is_top_headline", False),
            datetime.utcnow()
        ))

        conn.commit()
        cur.close()
        conn.close()
        print(f"[✅] Saved headline: {headline}")
    except Exception as e:
        print(f"[❌] Error saving headline to PostgreSQL: {e}")

# --- GENERATE DIGEST PER CATEGORY ---
def generate_digest():
    digest = []
    error_log = []

    for name, keyword in CATEGORIES.items():
        print(f"[>] Processing category: {name}")
        try:
            results = []
            results += fetch_from_newsapi(keyword)
            results += fetch_from_currents(keyword)
            results += fetch_from_newsdata(keyword)
            results += fetch_from_gnews(keyword)
            results += fetch_from_rss(keyword)

            filtered = filter_and_merge_articles(results)
            digest.append((name, filtered))
            
            for article in filtered:
                flags = {
                    "is_trending": article["is_trending"],
                    "is_latest": article["is_latest"],
                    "is_breaking": article["is_breaking"],
                    "is_top_headline": article["is_top_headline"]
                }

                save_headline_to_postgres(
                    headline=article["title"],
                    category=name,
                    source=article["source"],
                    url=article["url"],
                    published_at=article["published"],
                    summary=article["summary"],
                    image_url=article["image_url"],
                    flags=flags
                )    
        except Exception as e:
            error_log.append(f"{name}: {str(e)}")

    return digest, error_log

# --- MAIN EXECUTION ---
if __name__ == "__main__":
    print("[*] Starting Scraper Bot...")
    digest, errors = generate_digest()

    print("\n[SUMMARY]")
    for category, articles in digest:
        print(f"\n{category}")
        for art in articles:
            print(f"- {art['title']} ({art['source']}) → {art['url']}")

    if errors:
        print("\n[ERRORS]")
        for error in errors:
            print(f"- {error}")

    print("[✓] Scraper run completed.")