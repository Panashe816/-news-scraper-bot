import requests
import psycopg2
from datetime import datetime, timezone, timedelta
import re

# --- Database (SSL enabled) ---
DATABASE_URL = "postgresql://universalnews_user:V5niNC00UBFDXwyOvFJhCLjiYHFXZi8b@dpg-d4a28v7diees73cr0bm0-a.virginia-postgres.render.com/universalnews"

# --- API KEYS ---
NEWSAPI_KEY = "a72047b413fb4ebcb17d351ead96da4b"
CURRENTS_KEY = "1bJ9VpAqWsHbNTMHOKjiiP2dQ-roqtpFYestilkyTyxWymcI"
NEWSDATA_KEY = "pub_c9bab3728f7c4c55a8872c03b6630b85"
GNEWS_KEY = "a005110fc9afabcc0fc303f749e445f4"

# --- Helper functions ---
def clean_text(text):
    if not text:
        return ""
    # Remove junk characters
    text = re.sub(r'\*\*|\[RESPONSE\]|\[OUTST\]|["#]', '', text, flags=re.IGNORECASE)
    # Remove extra whitespace and newlines
    text = re.sub(r'\s{2,}', ' ', text)
    text = re.sub(r'\n+', '\n', text)
    return text.strip()

def within_last_hour(published_time):
    if not published_time:
        return False
    try:
        pub_dt = datetime.fromisoformat(published_time.replace('Z', '+00:00'))
        return datetime.now(timezone.utc) - pub_dt <= timedelta(hours=1)
    except:
        return False

# --- Fetch functions ---
def fetch_newsapi(category):
    print(f"[DEBUG] Fetching NewsAPI for category: {category}")
    url = f"https://newsapi.org/v2/top-headlines?apiKey={NEWSAPI_KEY}&pageSize=50"
    try:
        resp = requests.get(url, timeout=10).json()
    except Exception as e:
        print(f"[ERROR] NewsAPI request failed: {e}")
        return []
    articles = []
    for a in resp.get('articles', []):
        if not isinstance(a, dict):
            continue
        if not a.get('urlToImage') or not a.get('title'):
            continue
        published = a.get('publishedAt')
        if not within_last_hour(published):
            continue
        articles.append({
            "published_at": published,
            "source": a.get('source', {}).get('name'),
            "url": a.get('url'),
            "type": category,
            "image_url": a.get('urlToImage'),
            "headline": clean_text(a.get('title')),
            "summary": clean_text(a.get('description', '')),
            "category": category
        })
    print(f"[DEBUG] NewsAPI fetched {len(articles)} valid articles")
    return articles

def fetch_currents(category):
    print(f"[DEBUG] Fetching CurrentsAPI for category: {category}")
    url = f"https://api.currentsapi.services/v1/latest-news?apiKey={CURRENTS_KEY}&language=en"
    try:
        resp = requests.get(url, timeout=10).json()
    except Exception as e:
        print(f"[ERROR] CurrentsAPI request failed: {e}")
        return []
    articles = []
    for a in resp.get('news', []):
        if not isinstance(a, dict):
            continue
        if not a.get('image') or not a.get('title'):
            continue
        published = a.get('published')
        if not within_last_hour(published):
            continue
        articles.append({
            "published_at": published,
            "source": a.get('source'),
            "url": a.get('url'),
            "type": category,
            "image_url": a.get('image'),
            "headline": clean_text(a.get('title')),
            "summary": clean_text(a.get('description', '')),
            "category": category
        })
    print(f"[DEBUG] CurrentsAPI fetched {len(articles)} valid articles")
    return articles

def fetch_newsdata(category):
    print(f"[DEBUG] Fetching Newsdata.io API for category: {category}")
    url = f"https://newsdata.io/api/1/news?apikey={NEWSDATA_KEY}&language=en"
    try:
        resp = requests.get(url, timeout=10).json()
    except Exception as e:
        print(f"[ERROR] Newsdata request failed: {e}")
        return []
    articles = []
    for a in resp.get('results', []):
        if not isinstance(a, dict):
            continue
        if not a.get('image_url') or not a.get('title'):
            continue
        published = a.get('pubDate')
        if not within_last_hour(published):
            continue
        articles.append({
            "published_at": published,
            "source": a.get('source_id'),
            "url": a.get('link'),
            "type": category,
            "image_url": a.get('image_url'),
            "headline": clean_text(a.get('title')),
            "summary": clean_text(a.get('description', '')),
            "category": category
        })
    print(f"[DEBUG] Newsdata fetched {len(articles)} valid articles")
    return articles

def fetch_gnews(category):
    print(f"[DEBUG] Fetching GNews for category: {category}")
    url = f"https://gnews.io/api/v4/top-headlines?token={GNEWS_KEY}&lang=en&max=50"
    try:
        resp = requests.get(url, timeout=10).json()
    except Exception as e:
        print(f"[ERROR] GNews request failed: {e}")
        return []
    articles = []
    for a in resp.get('articles', []):
        if not isinstance(a, dict):
            continue
        if not a.get('image') or not a.get('title'):
            continue
        published = a.get('publishedAt')
        if not within_last_hour(published):
            continue
        articles.append({
            "published_at": published,
            "source": a.get('source', {}).get('name'),
            "url": a.get('url'),
            "type": category,
            "image_url": a.get('image'),
            "headline": clean_text(a.get('title')),
            "summary": clean_text(a.get('description', '')),
            "category": category
        })
    print(f"[DEBUG] GNews fetched {len(articles)} valid articles")
    return articles

# --- Deduplicate
def deduplicate_articles(articles):
    seen = set()
    deduped = []
    for a in articles:
        if a['headline'] in seen:
            continue
        seen.add(a['headline'])
        deduped.append(a)
    return deduped[:10]

# --- Save to DB
def save_to_db(articles, category):
    if not articles:
        print(f"[WARNING] No articles to save for {category}")
        return
    try:
        conn = psycopg2.connect(DATABASE_URL)
        cur = conn.cursor()
        now = datetime.now(timezone.utc)
        success_count = 0
        for a in articles:
            try:
                published_at = datetime.fromisoformat(a['published_at'].replace('Z','+00:00'))
            except:
                published_at = now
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
                        published_at,
                        now,
                        a['source'],
                        a['url'],
                        a['type'],
                        a['image_url'],
                        a['headline'],
                        a['summary'],
                        a['category']
                    )
                )
                success_count += 1
            except Exception as e:
                print(f"[WARN] Skipping headline due to error: {a['headline']} -> {e}")
        conn.commit()
        cur.close()
        conn.close()
        print(f"[SUCCESS] Saved {success_count}/{len(articles)} articles for {category}")
    except Exception as e:
        print(f"[ERROR] Failed to save articles for {category}: {e}")

# --- Main scraper ---
def main():
    categories = ['breaking', 'trending', 'top headlines']
    for cat in categories:
        all_articles = []
        all_articles += fetch_newsapi(cat)
        all_articles += fetch_currents(cat)
        all_articles += fetch_newsdata(cat)
        all_articles += fetch_gnews(cat)
        deduped = deduplicate_articles(all_articles)
        save_to_db(deduped, cat)
        if len(deduped) == 10:
            print(f"[INFO] Successfully saved 10 headlines for {cat}")
        else:
            print(f"[INFO] Only {len(deduped)} headlines available for {cat}")

if __name__ == "__main__":
    main()
