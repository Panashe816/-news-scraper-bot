# --- MUST BE FIRST (before any 3rd-party imports) ---
import sys, subprocess, os

def ensure_requirements():
    req = os.path.join(os.path.dirname(__file__), "requirements.txt")
    if os.path.exists(req):
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", req])

ensure_requirements()

# --- now safe to import installed packages ---
import requests
import psycopg as psycopg2
import hashlib
import json
import random
import time
import re
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

load_dotenv()



# ---------------- CONFIG ----------------
DATABASE_URL = "postgresql://universalnews_user:V5niNC00UBFDXwyOvFJhCLjiYHFXZi8b@dpg-d4a28v7diees73cr0bm0-a.virginia-postgres.render.com/universalnews"

# ✅ OpenRouter API keys moved to .env / environment variables
# Expected env vars:
# OPENROUTER_KEY_0 ... OPENROUTER_KEY_4
OPENROUTER_APIS = {
    0: os.getenv("OPENROUTER_KEY_0", "").strip(),
    1: os.getenv("OPENROUTER_KEY_1", "").strip(),
    2: os.getenv("OPENROUTER_KEY_2", "").strip(),
    3: os.getenv("OPENROUTER_KEY_3", "").strip(),
    4: os.getenv("OPENROUTER_KEY_4", "").strip(),
}

MODEL = "mistralai/mistral-7b-instruct"
ARTICLES_PER_SITE = 10  # Number of articles per category
ARTICLES_PER_SITE = 1  # Number of articles per category
HISTORY_FILE = "generated_articles.json"

# Buckets/categories produced by scraper2 (must match exactly)
ALL_BUCKETS = [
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
    ],
    "General News": ["general news", "latest updates", "today", "breaking", "report"],
    "World News": ["world news", "international", "global", "diplomacy", "conflict"],
    "Politics": ["politics", "election", "government", "parliament", "policy"],
    "Technology": ["technology", "ai", "software", "mobile", "cybersecurity"],
    "Sports": ["sports", "football", "soccer", "league", "tournament"],
    "Health & Fitness": ["health", "fitness", "workout", "nutrition", "wellness"],
    "Entertainment": ["entertainment", "celebrity", "music", "movie", "showbiz"],
}

# ---------------- UTILITY FUNCTIONS ----------------
def get_db_connection():
    return psycopg2.connect(DATABASE_URL)

def clean_text(text: str) -> str:
    """
    IMPORTANT: preserves paragraph breaks.
    We compress repeated SPACES/TABS but do NOT collapse newlines.
    """
    if not text:
        return ""

    # Remove control characters
    text = re.sub(r'[\x00-\x09\x0B\x0C\x0E-\x1F\x7F-\x9F]', '', text)

    # Remove zero-width characters
    text = re.sub(r'[\u200B-\u200D\uFEFF]', '', text)

    # Remove junk tokens
    text = re.sub(r'(<s>|</s>|<o>|<B>|\[BOS\]|\[OUT\]|\$|\^|⬇️)', '', text)

    # Remove leftover Markdown or symbols (keep exactly as you requested)
    text = re.sub(r'[*#"]', '', text)

    # Normalize line endings
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # Compress spaces/tabs only (DO NOT collapse newlines)
    text = re.sub(r'[ \t]{2,}', ' ', text)

    # Reduce excessive blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)

    return text.strip()

def clean_headline(headline):
    if not headline:
        return ""
    headline = re.sub(r'^\**\s*(BREAKING|TRENDING|TOP HEADLINE)[:\-–—]?\s*', '', headline, flags=re.IGNORECASE)
    headline = re.sub(r'[\*\#"]', '', headline)
    headline = re.sub(r'\[RESPONSE\]|\[OUTST\]', '', headline, flags=re.IGNORECASE)

    # ✅ FIX: only strip trailing source suffixes, not hyphens inside words (Ex-Florida, U.S.-China, etc.)
    headline = re.sub(r'\s*\|\s*[^|]+$', '', headline)          # "... | Source"
    headline = re.sub(r'\s+[–—-]\s+[^–—-]+$', '', headline)     # "... - Source" (requires spaces)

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
    history[hash_text(text)] = str(datetime.now(timezone.utc))
    with open(HISTORY_FILE, 'w') as f:
        json.dump(history, f, indent=2)

def extract_title_from_content(content):
    match = re.search(r"<h1[^>]*>(.*?)</h1>", content, re.IGNORECASE)
    if match:
        return clean_text(match.group(1))
    match = re.search(r"^#\s*(.+)", content, re.MULTILINE)
    if match:
        return clean_text(match.group(1))
    words = re.sub(r"<[^>]+>", " ", content or "")
    words = clean_text(words).split()
    return " ".join(words[:10]) + "..." if words else "Untitled Article"

def extract_first_image_url(html_content):
    match = re.search(r'<img\s+src="([^"]+)"', html_content)
    return match.group(1) if match else None

def has_any_img_tag(html_content: str) -> bool:
    if not html_content:
        return False
    return re.search(r"<img\b", html_content, flags=re.IGNORECASE) is not None

def count_words_visible_text(html_or_text: str) -> int:
    """
    Counts words based on visible text (HTML tags stripped).
    This makes length checks reliable.
    """
    if not html_or_text:
        return 0
    text = re.sub(r"<[^>]+>", " ", html_or_text)  # strip tags
    text = clean_text(text)
    return len(re.findall(r"\w+", text))

# ✅ Fix: cap summary length to prevent huge prompt token usage
def clamp_summary(summary, max_chars=800):
    if not summary:
        return ""
    summary = clean_text(summary)
    return summary[:max_chars]

def sanitize_article_html(html_content: str, headline: str) -> str:
    if not html_content:
        return ""

    h = clean_text(headline or "").lower()

    # 1) Remove any heading tags the model may add
    html_content = re.sub(r"<h1[^>]*>.*?</h1>", "", html_content, flags=re.IGNORECASE | re.DOTALL)
    html_content = re.sub(r"<h2[^>]*>.*?</h2>", "", html_content, flags=re.IGNORECASE | re.DOTALL)
    html_content = re.sub(r"<h3[^>]*>.*?</h3>", "", html_content, flags=re.IGNORECASE | re.DOTALL)

    # 2) Remove links but keep text: <a ...>TEXT</a> -> TEXT
    html_content = re.sub(r'<a\s+[^>]*>(.*?)</a>', r'\1', html_content, flags=re.IGNORECASE | re.DOTALL)

    # 3) Remove common "byline / published" paragraphs
    def _strip_byline_paragraphs(match):
        p = match.group(0)
        visible = clean_text(re.sub(r"<[^>]+>", " ", p)).strip()
        vlow = visible.lower()

        if (
            vlow.startswith("by ")
            or vlow.startswith("published ")
            or vlow.startswith("updated ")
            or " correspondent" in vlow
            or " reporter" in vlow
            or " senior " in vlow
            or " | published" in vlow
        ):
            return ""
        return p

    html_content = re.sub(
        r"<p\b[^>]*>.*?</p>",
        _strip_byline_paragraphs,
        html_content,
        flags=re.IGNORECASE | re.DOTALL
    )

    # 4) Remove duplicated first paragraph if it repeats the headline
    m = re.search(r"<p\b[^>]*>(.*?)</p>", html_content, flags=re.IGNORECASE | re.DOTALL)
    if m:
        first_p_inner = m.group(1)
        first_p_visible = clean_text(re.sub(r"<[^>]+>", " ", first_p_inner)).strip()
        fp = first_p_visible.lower()

        if h and (fp == h or fp.startswith(h) or (len(h) > 20 and h in fp)):
            html_content = html_content[:m.start()] + html_content[m.end():]

    html_content = clean_text(html_content)
    return html_content

# ---------------- DATABASE FUNCTIONS ----------------
def fetch_unprocessed_headlines(category, limit=1):
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT id, headline, published_at, url, source, type, image_url, summary
            FROM highlighted_headlines
            WHERE type = %s AND generated = FALSE
            ORDER BY published_at DESC
            LIMIT %s
        """, (category, limit))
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

def save_article_to_db(headline_id, title, category, content, url, source, image_url, summary_text):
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
            summary_text or title,
            summary_text or "",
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
        return True
    except Exception as e:
        print(f"[ERROR] Failed to save article: {e}")
        return False

# ---------------- OPENROUTER FUNCTIONS ----------------
def generate_article(title, keywords, api_key, summary=None, image_url=None, retries=1):
    """
    Fixes applied (only):
    - max_tokens reduced to 1100
    - retry only if under 400 words
    - continue with 300-400 tokens (uses 350) instead of more full retries
    - shortened prompt: 8-10 paragraphs, target 700-900 words
    - reduced retries count (default 1)
    - token usage logging preserved
    - prompt updated to forbid: headline repetition, bylines/dates, hyperlinks
    """
    summary = clamp_summary(summary, 800)

    prompt = (
        f"Write a professional, SEO-optimized news article in clean HTML for this headline:\n"
        f"{title}\n\n"
        f"Include these keywords naturally: {', '.join(keywords)}.\n"
        f"Use a professional news tone.\n"
        f"Include quotes and statistics where reasonable.\n"
        f"Use this summary only as background context (do not copy it verbatim): {summary if summary else ''}\n\n"
        f"STRICT FORMAT RULES:\n"
        f"- Output ONLY HTML (no markdown fences).\n"
        f"- Do NOT include any subheadings at all.\n"
        f"- Do NOT write labels like: Title:, Main Stories:, Featured News:, Major Stories:, Subheading:, etc.\n"
        f"- Use ONLY <p> paragraphs (8 to 10 paragraphs).\n"
        f"- No bullet lists.\n"
        f"- Do NOT include sources or citations.\n"
        f"- Do NOT repeat the headline anywhere in the body.\n"
        f"- Do NOT include author/byline/date lines.\n"
        f"- Do NOT include hyperlinks or <a> tags.\n"
        f"- Target length: 700 to 900 words.\n"
    )

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    def _call_openrouter(user_prompt: str, max_tokens: int):
        data = {
            "model": MODEL,
            "messages": [{"role": "user", "content": user_prompt}],
            "temperature": 0.7,
            "max_tokens": max_tokens
        }

        res = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=headers,
            json=data,
            timeout=45
       )

# ================= DEBUG =================
print("\n========== OPENROUTER DEBUG ==========")
print(f"HTTP Status : {res.status_code}")
print(f"Headers     : {dict(res.headers)}")
print("Response:")
print(res.text)
print("======================================\n")

try:
    res.raise_for_status()
except Exception as e:
    print(f"[ERROR] HTTP request failed: {e}")
    return ""

try:
    j = res.json()
except Exception as e:
    print(f"[ERROR] Failed to parse JSON: {e}")
    print(res.text)
    return ""

print(f"[DEBUG] Parsed JSON keys: {list(j.keys())}")
# ========================================

        j = res.json()

        # ✅ Token usage logging
        usage = j.get("usage", {})
        if usage:
            print(
                f"[USAGE] prompt={usage.get('prompt_tokens')} "
                f"completion={usage.get('completion_tokens')} "
                f"total={usage.get('total_tokens')}"
            )

        raw = j.get("choices", [{}])[0].get("message", {}).get("content", "") or ""
        html_content = strip_html_wrapper(raw)
        html_content = clean_text(html_content)

        # Safety net: ensure <p> tags exist
        if "<p" not in html_content.lower():
            parts = [p.strip() for p in html_content.split("\n\n") if p.strip()]
            if parts:
                html_content = "".join([f"<p>{p}</p>" for p in parts])

        return html_content

    best_html = ""
    best_wc = 0

    # First attempt (max_tokens=1100)
    html_content = _call_openrouter(prompt, max_tokens=1100)
    wc = count_words_visible_text(html_content)
    print(f"[DEBUG] Generated word count (visible text): {wc}")

    if wc > best_wc:
        best_wc = wc
        best_html = html_content

    # Full retry ONLY if under 400 words
    for attempt in range(retries):
        if wc >= 400:
            break
        print(f"[WARN] Generated article too short ({wc} words), retrying (under 400)...")
        time.sleep(1.5)
        html_content = _call_openrouter(prompt, max_tokens=1100)
        wc = count_words_visible_text(html_content)
        print(f"[DEBUG] Generated word count (visible text): {wc}")
        if wc > best_wc:
            best_wc = wc
            best_html = html_content

    # Continue with 300-400 tokens (uses 350) if still below target range
    continues = 0
    while wc < 700 and continues < 2:
        continues += 1
        print(f"[WARN] Under target ({wc} words). Continuing ({continues}/2) with 350 tokens...")

        # Provide a small tail excerpt for continuity (keeps prompt tokens down)
        tail_text = re.sub(r"<[^>]+>", " ", html_content)
        tail_text = clean_text(tail_text)
        tail_text = tail_text[-800:] if len(tail_text) > 800 else tail_text

        continue_prompt = (
            f"You are continuing the SAME article.\n"
            f"Output ONLY additional HTML <p> paragraphs.\n"
            f"Do NOT repeat earlier paragraphs.\n"
            f"Do NOT include author/byline/date lines.\n"
            f"Do NOT include hyperlinks or <a> tags.\n"
            f"Add 2 to 4 paragraphs to help reach 700-900 words total.\n\n"
            f"ARTICLE END (context only):\n"
            f"{tail_text}\n"
        )

        extra_html = _call_openrouter(continue_prompt, max_tokens=350)
        if extra_html:
            html_content = (html_content.strip() + "\n" + extra_html.strip()).strip()

        wc = count_words_visible_text(html_content)
        print(f"[DEBUG] Word count after continue: {wc}")

        if wc > best_wc:
            best_wc = wc
            best_html = html_content

    # Accept logic:
    # - >=700: accept
    # - 600-699: accept with warning (to keep throughput high)
    # - <600: return best available (prevents pipeline break)
    if wc >= 700:
        return html_content
    elif wc >= 600:
        print(f"[WARN] Slightly under target ({wc} words) but accepting to avoid filtering.")
        return html_content

    if best_html:
        print(f"[WARN] Returning best available article ({best_wc} words) after retries/continues.")
        return best_html

    return ""

# ---------------- BATCH GENERATOR ----------------
def generate_articles_batch():
    # ✅ Basic env validation (prevents running with missing keys)
    if not any(OPENROUTER_APIS.values()):
        raise RuntimeError("No OpenRouter keys found. Set OPENROUTER_KEY_0..OPENROUTER_KEY_4 in your environment/.env")

    for category in ALL_BUCKETS:
        print(f"\n[INFO] Generating articles for category: {category}")
        api_index = random.choice(list(OPENROUTER_APIS.keys()))
        api_key = OPENROUTER_APIS[api_index]

        if not api_key:
            print(f"[WARN] Missing OPENROUTER_KEY_{api_index} — picking another key.")
            available = [k for k in OPENROUTER_APIS.values() if k]
            if not available:
                raise RuntimeError("All OpenRouter keys are missing/empty. Fix your .env/environment variables.")
            api_key = random.choice(available)

        headlines = fetch_unprocessed_headlines(category, limit=ARTICLES_PER_SITE)
        if not headlines:
            print(f"[INFO] No unprocessed headlines for {category}")
            continue

        for id, headline, published_at, url, source, cat_type, image_url, summary in headlines:
            print(f"[DEBUG] Processing headline ID {id}: {headline}")

            final_title = clean_headline(headline)
            if not final_title:
                print(f"[WARN] Skipping empty or invalid headline ID {id}")
                continue

            keywords = pick_keywords(category)
            article_html = generate_article(final_title, keywords, api_key, summary=summary, image_url=image_url)

            if not article_html:
                print(f"[WARN] Skipping empty article for headline ID {id}")
                continue

            article_html = sanitize_article_html(article_html, final_title)

            if not article_html:
                print(f"[WARN] Skipping empty article after sanitize for headline ID {id}")
                continue

            if is_duplicate(article_html):
                print(f"[WARN] Skipping duplicate article for headline ID {id}")
                continue

            # Inject <img> at top ONLY if content has no <img> and we have image_url from scraper
            if not has_any_img_tag(article_html):
                if image_url:
                    article_html = (
                        f'<img src="{image_url}" alt="{final_title}" style="width:100%;border-radius:10px;">\n\n'
                        + article_html
                    )
                else:
                    extracted_image = extract_first_image_url(article_html)
                    if extracted_image:
                        image_url = extracted_image
                        print(f"[INFO] Extracted image URL from content for headline ID {id}: {image_url}")
            else:
                # If the model already included images, still try to set image_url for DB if missing
                if not image_url:
                    extracted_image = extract_first_image_url(article_html)
                    if extracted_image:
                        image_url = extracted_image
                        print(f"[INFO] Extracted image URL from content for headline ID {id}: {image_url}")

            ok = save_article_to_db(
                id,
                final_title or extract_title_from_content(article_html),
                category,
                article_html,
                url,
                source,
                image_url,
                summary
            )
            if not ok:
                print(f"[WARN] Not marking generated because DB save failed for headline ID {id}")
                continue

            save_history(article_html)
            mark_headline_generated(id)

        print(f"[INFO] Finished generating articles for category: {category}")
        time.sleep(2)

# ---------------- MAIN RUNNER ----------------
if __name__ == "__main__":
    print("[INFO] Starting highlighted articles generator batch...")
    generate_articles_batch()
    print("[DONE] Batch run finished!")
