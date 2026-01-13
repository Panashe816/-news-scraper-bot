import requests
import psycopg2
import hashlib
import json
import random
import time
import re
from datetime import datetime, timedelta, timezone

# ---------------- CONFIG ----------------
DATABASE_URL = "postgresql://universalnews_user:V5niNC00UBFDXwyOvFJhCLjiYHFXZi8b@dpg-d4a28v7diees73cr0bm0-a.virginia-postgres.render.com/universalnews"

OPENROUTER_APIS = {
    0: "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",
    1: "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",
    2: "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",
    3: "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",
    4: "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",
}

MODEL = "mistralai/mistral-7b-instruct"
ARTICLES_PER_SITE = 10  # Number of articles per category
HISTORY_FILE = "generated_articles.json"

CATEGORY_KEYWORDS = { 
    "breaking": [
        "urgent news", "live updates", "emergency reports", "incident alerts", "breaking stories",
        "disaster news", "accident coverage", "live reporting", "immediate updates", "crisis coverage",
        "major events", "live developments", "news flash", "breaking headlines", "alert news",
        "on-the-spot news", "breaking now", "top stories", "live bulletin", "current events"
    ],
    "trending": [
        "viral news", "popular updates", "hot topics", "social buzz", "trending now",
        "top stories", "current trends", "news highlights", "online chatter", "breaking trends",
        "top headlines", "most shared", "trending headlines", "buzz updates", "viral stories",
        "popular articles", "most read", "internet news", "headline buzz", "media highlights"
    ],
    "top headlines": [
        "headline news", "major stories", "top stories", "editor's picks", "news roundup",
        "important updates", "leading news", "daily highlights", "top news", "featured stories",
        "key headlines", "breaking headlines", "headline coverage", "main stories", "headline report",
        "essential news", "news highlights", "top picks", "featured news", "current top stories"
    ]
}

# ---------------- UTILITY FUNCTIONS ----------------
def get_db_connection():
    return psycopg2.connect(DATABASE_URL)

def clean_text(text: str) -> str:
    if not text:
        return ""
    # Remove control characters
    text = re.sub(r'[\x00-\x09\x0B\x0C\x0E-\x1F\x7F-\x9F]', '', text)
    # Remove zero-width characters
    text = re.sub(r'[\u200B-\u200D\uFEFF]', '', text)
    # Remove junk tokens
    text = re.sub(r'(<s>|</s>|<o>|<B>|\[BOS\]|\[OUT\]|\$|\^|⬇️)', '', text)
    # Remove leftover Markdown or symbols
    text = re.sub(r'[*#"]', '', text)
    text = re.sub(r'\s{2,}', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()

def clean_headline(headline):
    if not headline:
        return ""
    # Remove incomplete headline prefixes and junk like **BREAKING:**
    headline = re.sub(r'^\**\s*(BREAKING|TRENDING|TOP HEADLINE)[:\-–—]?\s*', '', headline, flags=re.IGNORECASE)
    headline = re.sub(r'[\*\#"]', '', headline)
    headline = re.sub(r'\[RESPONSE\]|\[OUTST\]', '', headline, flags=re.IGNORECASE)
    headline = re.sub(r'\s*[-–—|]\s*[^-–—|]+$', '', headline)  # Remove trailing junk after dashes/pipes
    return clean_text(headline).strip()

def strip_html_wrapper(full_html):
    body_match = re.search(r"<body[^>]*>(.*?)</body>", full_html, re.DOTALL | re.IGNORECASE)
    if body_match:
        return body_match.group(1).strip()
    return full_html.strip()

def pick_keywords(category, count=3):
    keywords_list = CATEGORY_KEYWORDS.get(category, ["breaking", "news"])
    return random.sample(keywords_list, min(count, len(keywords_list)))

def hash_text(text):
    return hashlib.md5(text.encode()).hexdigest()

def is_duplicate(text):
    try:
        with open(HISTORY_FILE, 'r') as f:
            history = json.load(f)
    except:
        history = {}
    return hash_text(text) in history

def save_history(text):
    try:
        with open(HISTORY_FILE, 'r') as f:
            history = json.load(f)
    except:
        history = {}
    history[hash_text(text)] = str(datetime.utcnow())
    with open(HISTORY_FILE, 'w') as f:
        json.dump(history, f, indent=2)

def extract_title_from_content(content):
    match = re.search(r"<h1[^>]*>(.*?)</h1>", content, re.IGNORECASE)
    if match:
        return clean_text(match.group(1))
    match = re.search(r"^#\s*(.+)", content, re.MULTILINE)
    if match:
        return clean_text(match.group(1))
    words = content.split()
    return " ".join(words[:10]) + "..." if words else "Untitled Article"

def extract_first_image_url(html_content):
    match = re.search(r'<img\s+src="([^"]+)"', html_content)
    return match.group(1) if match else None

# ---------------- DATABASE FUNCTIONS ----------------
def fetch_unprocessed_headlines(category, limit=1):
    one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT id, headline, published_at, url, source, type, image_url, summary
            FROM highlighted_headlines
            WHERE type = %s AND generated = FALSE AND published_at >= %s AND image_url IS NOT NULL
            ORDER BY published_at ASC
            LIMIT %s
        """, (category, one_hour_ago, limit))
        rows = cur.fetchall()
        cur.close()
        conn.close()
        print(f"[DEBUG] Fetched {len(rows)} unprocessed headlines for {category}")
        return rows
    except Exception as e:
        print(f"[ERROR] Failed to fetch headlines: {e}")
        return []

def mark_headline_generated(headline_id):
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            UPDATE highlighted_headlines
            SET generated = TRUE
            WHERE id = %s
        """, (headline_id,))
        conn.commit()
        cur.close()
        conn.close()
        print(f"[INFO] Marked headline ID {headline_id} as generated.")
    except Exception as e:
        print(f"[ERROR] Failed to mark headline as generated: {e}")

def save_article_to_db(headline_id, title, category, content, url, source, image_url):
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO highlighted_articles (
                headline_id, title, meta_title, meta_description, summary,
                category, content, url, source, image_url, published_at, created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            headline_id,
            title,
            title,
            title,
            content[:300],
            category,
            content,
            url,
            source,
            image_url,
            datetime.now(),
            datetime.now()
        ))
        conn.commit()
        cur.close()
        conn.close()
        print(f"[SUCCESS] Saved article for headline ID {headline_id}")
    except Exception as e:
        print(f"[ERROR] Failed to save article: {e}")

# ---------------- OPENROUTER FUNCTIONS ----------------
def rephrase_headline(original_headline, api_key, retries=3):
    prompt = f"Make this news headline more thrilling and emotional without changing its meaning: '{original_headline}'"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    data = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.9,
        "max_tokens": 80,
    }
    for attempt in range(retries):
        try:
            res = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=data, timeout=15)
            res_json = res.json()
            return res_json.get("choices", [{}])[0].get("message", {}).get("content", original_headline)
        except Exception as e:
            print(f"[WARN] Rephrase API attempt {attempt+1} failed: {e}")
            time.sleep(2)
    return original_headline

def generate_article(title, keywords, api_key, summary=None, image_url=None, retries=3):
    prompt = (
        f"Write a highly detailed, engaging, SEO-optimized news article of at least 1000 words "
        f"for the headline: {title}. Include keywords: {', '.join(keywords)}. "
        f"Use emotional subheadings, quotes, statistics. Include at least one <img> at top. "
        f"Include this summary as context: {summary if summary else ''}. "
        f"Do NOT include sources."
    )
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    data = {"model": MODEL, "messages": [{"role": "user", "content": prompt}], "temperature": 0.7, "max_tokens": 3000}

    for attempt in range(retries):
        try:
            res = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=data, timeout=30)
            html_content = res.json().get("choices", [{}])[0].get("message", {}).get("content", "")
            html_content = strip_html_wrapper(html_content)
            html_content = clean_text(html_content)
            if len(html_content) >= 1000:
                return html_content
            else:
                print(f"[WARN] Generated article too short ({len(html_content)} chars), retrying...")
        except Exception as e:
            print(f"[WARN] Article generation attempt {attempt+1} failed: {e}")
            time.sleep(2)
    return ""

# ---------------- BATCH GENERATOR ----------------
def generate_articles_batch():
    for category in ["breaking", "trending", "top headlines"]:
        print(f"\n[INFO] Generating articles for category: {category}")
        api_index = random.choice(list(OPENROUTER_APIS.keys()))
        api_key = OPENROUTER_APIS[api_index]

        headlines = fetch_unprocessed_headlines(category, limit=ARTICLES_PER_SITE)
        if not headlines:
            print(f"[INFO] No unprocessed headlines for {category}")
            continue

        for id, headline, published_at, url, source, cat, image_url, summary in headlines:
            print(f"[DEBUG] Processing headline ID {id}: {headline}")
            cleaned_headline = clean_headline(headline)
            if not cleaned_headline:
                print(f"[WARN] Skipping empty or invalid headline ID {id}")
                continue

            rephrased_title = rephrase_headline(cleaned_headline, api_key)
            rephrased_title = clean_text(rephrased_title)

            keywords = pick_keywords(category)
            article_html = generate_article(rephrased_title, keywords, api_key, summary=summary, image_url=image_url)

            if not article_html:
                print(f"[WARN] Skipping empty article for headline ID {id}")
                continue

            if is_duplicate(article_html):
                print(f"[WARN] Skipping duplicate article for headline ID {id}")
                continue

            final_title = rephrased_title or extract_title_from_content(article_html)

            if not image_url:
                extracted_image = extract_first_image_url(article_html)
                if extracted_image:
                    image_url = extracted_image
                    print(f"[INFO] Extracted image URL from content for headline ID {id}: {image_url}")

            save_article_to_db(id, final_title, category, article_html, url, source, image_url)
            save_history(article_html)
            mark_headline_generated(id)

        print(f"[INFO] Finished generating articles for category: {category}")
        time.sleep(2)

# ---------------- MAIN RUNNER ----------------
if __name__ == "__main__":
    print("[INFO] Starting highlighted articles generator batch...")
    generate_articles_batch()
    print("[DONE] Batch run finished!")
