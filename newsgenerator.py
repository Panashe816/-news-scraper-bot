import random
import os
import time
import json
from datetime import datetime
import psycopg2
import hashlib
import re
import requests


# ------------------- CONFIG -------------------
DATABASE_URL = "postgresql://universalnews_user:V5niNC00UBFDXwyOvFJhCLjiYHFXZi8b@dpg-d4a28v7diees73cr0bm0-a.virginia-postgres.render.com/universalnews"
PEXELS_API_KEY = "yhQHsF7l6qljnHqfluzpMWxsLrD6yTdqYlfF40fHKl5OWWaT1bUmBLl7"
PEXELS_URL = "https://api.pexels.com/v1/search"

OPENROUTER_APIS = {
    0: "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",
    1: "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",
    2: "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",
    3: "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",
    4: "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",
}

MODEL = "mistralai/mistral-7b-instruct"
ARTICLES_PER_SITE = 5
HISTORY_FILE = "generated_articles.json"

CATEGORIES = {
    "General News": "GlobePulse News",
    "Breaking News": "RapidBulletin",
    "World News": "PlanetScope News",
    "Politics": "PowerPlay Report",
    "Government & Policies": "CivicWire Daily",
    "Law & Crime": "JusticeScope",
    "Education News": "EduFlash Times",
    "Africa News": "AfricaBuzz",
    "Asia News": "AsiaScope",
    "Europe News": "EuroPulse News",
    "Middle East News": "MideastMonitor",
    "Stock Market": "MarketRadar",
    "Personal Finance": "WalletTrack",
    "Cryptocurrency": "CryptoPulse",
    "Real Estate": "PropTrends",
    "Economy & Inflation": "InflationBrief",
    "Gadgets & Reviews": "GadgetBinge",
    "Artificial Intelligence": "AIBeat",
    "Cybersecurity": "CyberDefender News",
    "Celebrity News 1": "CelebCentral",
    "Celebrity News 2": "FameRadar",
    "Celebrity News 3": "StarBuzz",
    "Soccer News 1": "GoalSide News",
    "Soccer News 2": "KickTrend",
    "Soccer News 3": "FootyFire",
    "Sports (General)": "AllStarReport",
    "Movies": "ReelTalk",
    "Music": "SonicVibe",
    "Health & Fitness": "FitBuzz",
    "Science & Research": "ScienceWave",
    "Local News": "Hometown Headlines",
    "Environment": "GreenChronicle",
    "Weather & Disasters": "StormSignal News",
    "Public Safety": "SafetyFirst Reports",
    "South America News": "LatinSphere News",
    "Software & Apps": "AppFlare",
    "Celebrity News 4": "GlitzFeed",
    "Basketball (NBA)": "SlamWire",
    "Cricket": "WicketWatch",
    "Tennis": "GrandSlamTimes",
    "Olympics": "OlympicSphere",
    "TV Shows": "TVJunkie",
    "Influencer News": "TrendSetters Today",
    "Climate Science": "ClimateScope",
    "Opinion & Editorials": "ThinkGrid",
    "Weekly Roundups": "WeekInFocus",
    "World News (Alt)": "GlobalEcho News",
    "General News (Alt)": "NewsScope Today",
    "Soccer News 4": "StrikerStream",
    "Breaking News (Alt)": "FlashPoint Daily"
}

# Distribute 50 categories evenly across 5 API keys (0 to 4)
CATEGORY_API_MAP = {
    "General News": 0,
    "Breaking News": 1,
    "World News": 2,
    "Politics": 3,
    "Government & Policies": 4,
    "Law & Crime": 0,
    "Education News": 1,
    "Africa News": 2,
    "Asia News": 3,
    "Europe News": 4,
    "Middle East News": 0,
    "Stock Market": 1,
    "Personal Finance": 2,
    "Cryptocurrency": 3,
    "Real Estate": 4,
    "Economy & Inflation": 0,
    "Gadgets & Reviews": 1,
    "Artificial Intelligence": 2,
    "Cybersecurity": 3,
    "Celebrity News 1": 4,
    "Celebrity News 2": 0,
    "Celebrity News 3": 1,
    "Soccer News 1": 2,
    "Soccer News 2": 3,
    "Soccer News 3": 4,
    "Sports (General)": 0,
    "Movies": 1,
    "Music": 2,
    "Health & Fitness": 3,
    "Science & Research": 4,
    "Local News": 0,
    "Environment": 1,
    "Weather & Disasters": 2,
    "Public Safety": 3,
    "South America News": 4,
    "Software & Apps": 0,
    "Celebrity News 4": 1,
    "Basketball (NBA)": 2,
    "Cricket": 3,
    "Tennis": 4,
    "Olympics": 0,
    "TV Shows": 1,
    "Influencer News": 2,
    "Climate Science": 3,
    "Opinion & Editorials": 4,
    "Weekly Roundups": 0,
    "World News (Alt)": 1,
    "General News (Alt)": 2,
    "Soccer News 4": 3,
    "Breaking News (Alt)": 4
}


CATEGORY_KEYWORDS = {
    "General News": [
        "current affairs", "breaking headlines", "latest updates", "world events", "news today",
        "global news", "political updates", "economic trends", "social issues", "technology news",
        "climate change", "health news", "education updates", "sports news", "cultural events",
        "business news", "travel advisories", "environment news", "international relations", "local news"
    ],
    "Breaking News": [
        "urgent news", "emergency updates", "crisis coverage", "live reports", "breaking stories",
        "disaster news", "accident updates", "live incidents", "alert news", "breaking alerts",
        "major events", "live coverage", "news flash", "immediate updates", "incident reports",
        "breaking headlines", "news bulletin", "urgent updates", "live developments", "breaking now"
    ],
    "World News": [
        "international affairs", "global politics", "world conflicts", "diplomatic news", "UN updates",
        "foreign policy", "global economy", "world health", "international trade", "climate accords",
        "migration news", "peace talks", "international summits", "world disasters", "human rights",
        "global security", "international aid", "cross-border relations", "world markets", "global culture"
    ],
    "Politics": [
        "elections", "government policies", "political debates", "legislative updates", "campaign news",
        "party politics", "political scandals", "policy reforms", "parliament news", "voting updates",
        "political leaders", "international diplomacy", "political analysis", "government budgets", "public opinion",
        "political movements", "lawmaking process", "political rallies", "campaign strategies", "government programs"
    ],
    "Government & Policies": [
        "public policy", "legislation updates", "government initiatives", "regulatory changes", "budget plans",
        "social programs", "economic policies", "urban development", "healthcare reforms", "education policy",
        "tax reforms", "infrastructure projects", "environmental laws", "public safety", "transport policies",
        "government spending", "foreign policy", "labor laws", "housing policies", "energy policies"
    ],
    "Law & Crime": [
        "crime reports", "court cases", "legal reforms", "law enforcement", "justice system",
        "criminal investigations", "police news", "court rulings", "crime prevention", "public safety",
        "legal battles", "criminal law", "crime statistics", "judicial decisions", "law amendments",
        "crime trends", "lawyers news", "forensics updates", "crime scene", "prison news"
    ],
    "Education News": [
        "school updates", "university news", "education reforms", "academic research", "student affairs",
        "curriculum changes", "education technology", "scholarships", "teacher training", "exam results",
        "education policy", "distance learning", "school funding", "education conferences", "literacy programs",
        "education statistics", "higher education", "education grants", "online courses", "special education"
    ],
    "Africa News": [
        "African politics", "economic growth Africa", "African conflicts", "health issues Africa", "African culture",
        "Africa trade", "environment Africa", "African education", "infrastructure Africa", "African innovation",
        "African diaspora", "human rights Africa", "Africa agriculture", "African technology", "regional news Africa",
        "African summits", "African sports", "development Africa", "Africa tourism", "African elections"
    ],
    "Asia News": [
        "Asian politics", "economic growth Asia", "Asian conflicts", "health issues Asia", "Asian culture",
        "Asia trade", "environment Asia", "Asian education", "infrastructure Asia", "Asian innovation",
        "Asian diaspora", "human rights Asia", "Asia agriculture", "Asian technology", "regional news Asia",
        "Asian summits", "Asian sports", "development Asia", "Asia tourism", "Asian elections"
    ],
    "Europe News": [
        "European politics", "EU updates", "European economy", "migration Europe", "European culture",
        "environment Europe", "education Europe", "infrastructure Europe", "technology Europe", "European sports",
        "human rights Europe", "regional news Europe", "European summits", "trade Europe", "health Europe",
        "development Europe", "tourism Europe", "energy Europe", "European conflicts", "European elections"
    ],
    "Middle East News": [
        "Middle East politics", "conflicts Middle East", "economic Middle East", "health Middle East", "culture Middle East",
        "trade Middle East", "environment Middle East", "education Middle East", "technology Middle East", "infrastructure Middle East",
        "human rights Middle East", "regional news Middle East", "energy Middle East", "development Middle East", "tourism Middle East",
        "Middle East summits", "religious news Middle East", "Middle East diplomacy", "security Middle East", "Middle East elections"
    ],
    "Stock Market": [
        "stock prices", "market trends", "investment news", "financial analysis", "trading updates",
        "market forecasts", "stock exchanges", "dividends", "IPO news", "economic indicators",
        "market volatility", "stock tips", "investment strategies", "market news", "sector analysis",
        "market reports", "financial regulations", "portfolio management", "stock market crashes", "market capitalization"
    ],
    "Personal Finance": [
        "budgeting tips", "saving strategies", "investment advice", "credit management", "debt reduction",
        "retirement planning", "tax tips", "insurance advice", "financial planning", "money management",
        "personal loans", "mortgages", "financial goals", "wealth building", "expense tracking",
        "emergency funds", "financial literacy", "credit scores", "income streams", "financial apps"
    ],
    "Cryptocurrency": [
        "bitcoin news", "blockchain updates", "crypto prices", "altcoins", "crypto regulations",
        "defi news", "nft trends", "crypto exchanges", "wallet security", "crypto mining",
        "crypto market analysis", "token launches", "crypto adoption", "cryptocurrency scams", "stablecoins",
        "crypto investments", "crypto trading", "smart contracts", "crypto startups", "cryptocurrency trends"
    ],
    "Real Estate": [
        "property market", "housing prices", "real estate trends", "mortgage rates", "property investment",
        "commercial real estate", "housing development", "real estate policies", "property laws", "real estate financing",
        "rental market", "housing shortages", "real estate technology", "urban development", "housing affordability",
        "real estate agencies", "property taxes", "real estate auctions", "real estate contracts", "property management"
    ],
    "Economy & Inflation": [
        "inflation rates", "economic growth", "GDP reports", "monetary policy", "consumer prices",
        "economic forecasts", "interest rates", "labor market", "trade balance", "fiscal policy",
        "inflation impact", "cost of living", "economic indicators", "price stability", "currency exchange",
        "public debt", "economic reforms", "wage growth", "economic crisis", "economic development"
    ],
    "Gadgets & Reviews": [
        "smartphones", "laptops", "wearables", "tech reviews", "gadgets news",
        "product launches", "technology trends", "gaming devices", "audio equipment", "smart home",
        "camera gear", "software updates", "mobile apps", "device comparisons", "tech accessories",
        "innovation news", "gadget tips", "tech tutorials", "hardware news", "consumer electronics"
    ],
    "Artificial Intelligence": [
        "ai research", "machine learning", "neural networks", "ai ethics", "automation news",
        "deep learning", "ai startups", "natural language processing", "computer vision", "robotics",
        "ai applications", "ai regulations", "ai trends", "ai in healthcare", "ai software",
        "ai hardware", "ai education", "ai challenges", "ai conferences", "ai breakthroughs"
    ],
    "Cybersecurity": [
        "data breaches", "cyber attacks", "security tips", "malware news", "phishing scams",
        "network security", "cyber laws", "ransomware", "security software", "incident response",
        "encryption", "cyber defense", "vulnerability reports", "security audits", "threat intelligence",
        "cybersecurity trends", "security policies", "cybercrime news", "privacy issues", "security training"
    ],
    "Celebrity News 1": [
        "celebrity gossip", "red carpet", "celebrity interviews", "movie stars", "music artists",
        "award shows", "celebrity scandals", "fashion news", "celebrity weddings", "celebrity birthdays",
        "celebrity philanthropy", "TV stars", "celebrity endorsements", "celebrity social media", "celebrity lifestyle",
        "celebrity vacations", "celebrity relationships", "celebrity babies", "celebrity events", "celebrity controversies"
    ],
    "Celebrity News 2": [
        "hollywood news", "celebrity rumors", "celebrity fashion", "movie premieres", "celebrity health",
        "celebrity homes", "celebrity awards", "celebrity parties", "celebrity fitness", "celebrity quotes",
        "celebrity friendships", "celebrity charity", "celebrity pets", "celebrity feuds", "celebrity makeup",
        "celebrity travels", "celebrity agents", "celebrity directors", "celebrity photographers", "celebrity fans"
    ],
    "Celebrity News 3": [
        "music celebrities", "celebrity collaborations", "celebrity albums", "celebrity tours", "celebrity producers",
        "celebrity fashion lines", "celebrity activism", "celebrity documentaries", "celebrity net worth", "celebrity tattoos",
        "celebrity diets", "celebrity hair", "celebrity awards shows", "celebrity interviews", "celebrity controversies",
        "celebrity movies", "celebrity endorsements", "celebrity reality shows", "celebrity social causes", "celebrity influencers"
    ],
    "Soccer News 1": [
        "premier league", "champions league", "football transfers", "match highlights", "player injuries",
        "team tactics", "goal stats", "soccer rumors", "soccer coaches", "league standings",
        "soccer awards", "international matches", "soccer analysis", "player interviews", "soccer tournaments",
        "youth soccer", "soccer fan news", "soccer trades", "soccer controversies", "soccer history"
    ],
    "Soccer News 2": [
        "la liga", "serie a", "bundesliga", "soccer training", "soccer gear",
        "soccer clubs", "soccer sponsors", "soccer leagues", "soccer betting", "soccer transfers rumors",
        "soccer stats", "player profiles", "soccer injuries", "soccer tournaments", "soccer team news",
        "soccer match reports", "soccer fan reactions", "soccer player awards", "soccer youth leagues", "soccer controversies"
    ],
    "Soccer News 3": [
        "world cup", "africa cup", "copa america", "soccer highlights", "soccer predictions",
        "soccer rankings", "soccer history", "soccer coaches", "soccer players", "soccer events",
        "soccer news updates", "soccer fan interviews", "soccer documentaries", "soccer social media", "soccer training camps",
        "soccer equipment", "soccer rules", "soccer transfers news", "soccer marketing", "soccer charity events"
    ],
    "Sports (General)": [
        "sports highlights", "sports news", "athlete interviews", "sports transfers", "sports tournaments",
        "sports analysis", "team updates", "sports injuries", "sports awards", "sports controversies",
        "sports training", "sports equipment", "sports betting", "sports fan reactions", "sports history",
        "sports rankings", "sports marketing", "sports regulations", "sports documentaries", "sports charity"
    ],
    "Movies": [
        "movie releases", "film reviews", "box office", "movie trailers", "actor interviews",
        "film festivals", "movie awards", "movie rumors", "cinema trends", "director news",
        "movie genres", "film production", "movie soundtracks", "movie controversies", "cinematic techniques",
        "movie classics", "film technology", "movie fan theories", "movie marketing", "movie adaptations"
    ],
    "Music": [
        "album releases", "music reviews", "concert tours", "music awards", "artist interviews",
        "music festivals", "music genres", "music collaborations", "music videos", "music charts",
        "songwriting news", "music production", "music controversies", "music industry", "music streaming",
        "music marketing", "new artists", "music fan reactions", "music history", "music technology"
    ],
    "Health & Fitness": [
        "health tips", "fitness routines", "nutrition advice", "mental health", "workout plans",
        "healthy recipes", "fitness gear", "medical research", "wellness trends", "exercise science",
        "weight loss", "bodybuilding", "yoga practices", "healthcare news", "fitness challenges",
        "health apps", "fitness events", "sports medicine", "health supplements", "mindfulness"
    ],
    "Science & Research": [
        "scientific discoveries", "research studies", "space exploration", "medical advances", "technology breakthroughs",
        "environment science", "physics news", "biology updates", "chemistry news", "scientific conferences",
        "research funding", "scientific awards", "science education", "climate science", "neuroscience",
        "robotics research", "genetics news", "science policy", "energy research", "scientific controversies"
    ],
    "Local News": [
        "community updates", "city council", "neighborhood news", "local events", "town announcements",
        "regional developments", "municipal news", "county updates", "local government", "small town news",
        "urban affairs", "rural news", "local crime", "school district", "public transportation",
        "local business", "city planning", "parks and recreation", "local weather", "hometown stories"
    ],
    "Environment": [
        "climate action", "conservation news", "wildlife protection", "sustainability", "green energy",
        "pollution control", "eco-friendly", "biodiversity", "renewable resources", "carbon footprint",
        "deforestation", "ocean conservation", "environmental policy", "clean air", "water conservation",
        "recycling initiatives", "climate research", "endangered species", "habitat restoration", "earth day"
    ],
    "Weather & Disasters": [
        "hurricane update", "flood warning", "tornado alert", "earthquake report", "wildfire news",
        "storm tracking", "blizzard forecast", "drought conditions", "tsunami warning", "heatwave advisory",
        "severe weather", "natural disasters", "meteorology news", "climate extremes", "avalanche risk",
        "typhoon update", "monsoon season", "weather emergency", "disaster relief", "extreme temperatures"
    ],
    "Public Safety": [
        "crime prevention", "police updates", "fire department", "emergency response", "neighborhood watch",
        "traffic safety", "missing persons", "amber alert", "public health alert", "community policing",
        "disaster preparedness", "cybersecurity tips", "fraud awareness", "road closures", "evacuation orders",
        "safety regulations", "first responders", "hazard alerts", "child safety", "workplace safety"
    ],
    "South America News": [
        "Latin America updates", "Brazil news", "Argentina politics", "Colombia economy", "Chile developments",
        "Peru current affairs", "Venezuela crisis", "Ecuador elections", "Bolivia news", "Paraguay updates",
        "Uruguay business", "Guyana oil", "Suriname events", "Falkland Islands", "Amazon rainforest",
        "Andes region", "Mercosur trade", "South American sports", "cultural festivals", "indigenous rights"
    ],
    "Software & Apps": [
        "new software", "app updates", "tech releases", "programming tools", "mobile applications",
        "software reviews", "coding news", "AI tools", "productivity apps", "gaming software",
        "open source", "cloud computing", "cybersecurity software", "UI/UX design", "blockchain apps",
        "developer news", "beta testing", "software bugs", "patch updates", "best apps 2024"
    ],
    "Celebrity News 4": [
        "Hollywood gossip", "celebrity breakups", "red carpet looks", "star interviews", "entertainment news",
        "celebrity feuds", "award shows", "famous couples", "celebrity babies", "star scandals",
        "VIP lifestyle", "movie premieres", "celebrity fashion", "social media stars", "influencer drama",
        "celebrity weddings", "star net worth", "exclusive interviews", "celebrity homes", "latest rumors"
    ],
    "Basketball (NBA)": [
        "NBA scores", "basketball highlights", "playoff race", "draft picks", "player trades",
        "Lebron James", "Stephen Curry", "NBA finals", "all-star game", "basketball analysis",
        "team standings", "injury reports", "coaching news", "basketball stats", "NBA rumors",
        "WNBA updates", "basketball history", "slam dunk contest", "NBA awards", "fantasy basketball"
    ],
    "Cricket": [
        "cricket scores", "IPL updates", "Test matches", "T20 World Cup", "cricket highlights",
        "Virat Kohli", "Steve Smith", "cricket rankings", "bowling stats", "batting records",
        "cricket news", "ODI series", "cricket injuries", "umpire decisions", "cricket transfers",
        "domestic cricket", "cricket analysis", "live commentary", "cricket controversies", "ICC updates"
    ],
    "Tennis": [
        "Grand Slam news", "Wimbledon updates", "US Open tennis", "French Open", "Australian Open",
        "Novak Djokovic", "Serena Williams", "tennis rankings", "match highlights", "tennis injuries",
        "ATP tour", "WTA news", "tennis rivalries", "tennis predictions", "tennis equipment",
        "tennis coaching", "doubles tennis", "tennis records", "live scores", "tennis fashion"
    ],
    "Olympics": [
        "Olympic Games", "Paris 2024", "Olympic trials", "gold medalists", "Olympic sports",
        "Team USA", "Olympic torch", "opening ceremony", "Olympic records", "athlete profiles",
        "Winter Olympics", "Summer Olympics", "Olympic controversies", "Paralympics news", "Olympic bids",
        "Olympic history", "sportsmanship", "Olympic doping", "Olympic villages", "fan experiences"
    ],
    "TV Shows": [
        "new series", "TV ratings", "season premieres", "show cancellations", "binge-worthy",
        "streaming shows", "award-winning series", "TV reviews", "cast interviews", "season finales",
        "Netflix originals", "HBO Max shows", "Disney+ series", "Amazon Prime shows", "reality TV",
        "sitcom updates", "drama series", "sci-fi shows", "crime documentaries", "animated series"
    ],
    "Influencer News": [
        "social media trends", "TikTok stars", "YouTube updates", "Instagram influencers", "viral challenges",
        "content creators", "brand collaborations", "influencer scandals", "followers count", "sponsored posts",
        "digital marketing", "influencer awards", "creator economy", "live streaming", "merchandise launches",
        "platform updates", "algorithm changes", "influencer meetups", "cancel culture", "beauty gurus"
    ],
    "Climate Science": [
        "global warming", "climate data", "carbon emissions", "climate models", "rising sea levels",
        "extreme weather", "climate summits", "scientific research", "ice melt", "ocean acidification",
        "climate activism", "greenhouse gases", "climate solutions", "renewable energy", "climate reports",
        "temperature records", "climate adaptation", "climate policy", "Paris Agreement", "climate education"
    ],
    "Opinion & Editorials": [
        "opinion pieces", "editorial columns", "political commentary", "analysis articles", "expert views",
        "thought leadership", "guest essays", "perspective pieces", "debate topics", "critical reviews",
        "social commentary", "ethical discussions", "cultural critiques", "policy debates", "reader opinions",
        "media bias", "satirical takes", "public discourse", "philosophical essays", "current affairs analysis"
    ],
    "Weekly Roundups": [
        "week in review", "news recap", "top stories", "weekly highlights", "trending topics",
        "event summaries", "news digest", "biggest moments", "viral content", "social media recap",
        "sports roundup", "entertainment recap", "business updates", "tech news roundup", "health summary",
        "political week", "celebrity week", "science breakthroughs", "weather recap", "global events summary"
    ],
    "World News (Alt)": [
        "international updates", "global affairs", "diplomatic news", "UN reports", "world leaders",
        "geopolitical tensions", "foreign policy", "humanitarian crises", "refugee news", "trade agreements",
        "global economy", "cross-border conflicts", "international summits", "world health news", "cultural exchanges",
        "space exploration", "global security", "world history", "international travel", "world population"
    ],
    "General News (Alt)": [
        "daily headlines", "news roundup", "top stories", "current events", "breaking developments",
        "trending news", "major announcements", "public interest stories", "news analysis", "feature articles",
        "investigative reports", "exclusive coverage", "human interest", "news briefings", "press releases",
        "media coverage", "journalism updates", "news aggregator", "fact-checking", "news alerts"
    ],
    "Soccer News 4": [
        "transfer rumors", "Champions League", "Premier League", "La Liga updates", "Bundesliga news",
        "Serie A highlights", "World Cup qualifiers", "soccer injuries", "manager changes", "tactical analysis",
        "young talents", "derby matches", "soccer scandals", "fan reactions", "stadium news",
        "soccer history", "women's soccer", "soccer statistics", "referee decisions", "soccer documentaries"
    ],
    "Breaking News (Alt)": [
        "urgent developments", "live incidents", "crisis alerts", "emergency broadcasts", "major accidents",
        "terror attacks", "political upheavals", "market crashes", "natural calamities", "health emergencies",
        "war updates", "hostage situations", "evacuation news", "police operations", "fire outbreaks",
        "plane crashes", "cyberattacks", "celebrity deaths", "sporting emergencies", "last-minute announcements"
    ]
    
}

# Utility functions
# Utility functions

# -------------------------------------------------------
# ⭐ NEW FIX: Clean all text while preserving paragraphs
# -------------------------------------------------------
def clean_text(text: str) -> str:
    if not text:
        return ""

    # Remove control characters EXCEPT newlines
    text = re.sub(r'[\x00-\x09\x0B\x0C\x0E-\x1F\x7F-\x9F]', '', text)

    # Remove zero-width characters
    text = re.sub(r'[\u200B-\u200D\uFEFF]', '', text)

    # Remove unwanted AI junk tokens
    text = re.sub(r'(<s>|</s>|<o>|<B>|\[BOS\]|\[OUT\]|\$|\^|⬇️)', '', text)

    # Collapse extra spaces (but do NOT remove newlines)
    text = re.sub(r'[ ]{2,}', ' ', text)

    # Normalize paragraph spacing
    text = re.sub(r'\n{3,}', '\n\n', text)

    return text.strip()
# -------------------------------------------------------


def clean_headline(headline):
    return re.sub(r'\s*[-–—|]\s*[^-–—|]+$', '', headline).strip()

def clean_body_sources(html_content):
    return re.sub(r'(Source[s]?:\s*.*(?:\n|$))', '', html_content, flags=re.IGNORECASE)

def strip_html_wrapper(full_html):
    body_match = re.search(r"<body[^>]*>(.*?)</body>", full_html, re.DOTALL | re.IGNORECASE)
    if body_match:
        return body_match.group(1).strip()
    return full_html.strip()

def limit_title_words(title, min_words=10, max_words=12):
    words = title.split()
    if len(words) < min_words:
        return title
    elif len(words) > max_words:
        return ' '.join(words[:max_words])
    return title

def pick_keywords(category, count=3):
    keywords_list = CATEGORY_KEYWORDS.get(category, ["breaking", "news"])
    return random.sample(keywords_list, min(count, len(keywords_list)))

def get_db_connection():
    print("[DEBUG] Connecting to database...")
    return psycopg2.connect(DATABASE_URL)

def fetch_unprocessed_headlines(category, limit=1):
    try:
        print(f"[DEBUG] Fetching unprocessed headlines for category: {category}")
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT id, headline, published_at, url, source, category "
            "FROM headlines WHERE generated = FALSE AND category = %s "
            "ORDER BY published_at ASC LIMIT %s",
            (category, limit)
        )
        rows = cur.fetchall()
        print(f"[DEBUG] Retrieved {len(rows)} headlines for category {category}")
        cur.close()
        conn.close()
        return rows
    except Exception as e:
        print(f"[ERROR] Failed to fetch headlines: {e}")
        return []

def rephrase_headline(original_headline, api_key):
    print(f"[DEBUG] Rephrasing headline: {original_headline}")
    prompt = f"Make this news headline more thrilling and emotional without changing its meaning. Do NOT include any source names: '{original_headline}'"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    data = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.9,
        "max_tokens": 80,
    }
    try:
        res = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=data)
        res_json = res.json()
        print(f"[DEBUG] Rephrase API response: {res_json}")
        return res_json.get("choices", [{}])[0].get("message", {}).get("content", original_headline)
    except Exception as e:
        print(f"[ERROR] Rephrase API failed: {e}")
        return original_headline

def generate_article(title, keywords, api_key):
    print(f"[DEBUG] Generating article for: {title}")
    prompt = (
        f"Write a highly detailed, engaging, and SEO-optimized news article of at least 1000 words "
        f"for the headline: {title}.\n"
        f"Category keywords to include naturally: {', '.join(keywords)}.\n"
        f"Use emotional subheadings, in-depth background, quotes, statistics, and real-world context.\n"
        f"Include at least one <img> tag at the top and a few throughout the article.\n"
        f"Do NOT mention any sources or credits. Return the article in clean HTML starting with <h1>."
    )
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    data = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7,
        "max_tokens": 3000,
    }
    try:
        res = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=data)
        print(f"[DEBUG] Article API status: {res.status_code}")
        res_json = res.json()
        print(f"[DEBUG] Article API response keys: {list(res_json.keys())}")
        html_content = res_json.get("choices", [{}])[0].get("message", {}).get("content", "")

        # Fix: Clean source junk
        html_content = clean_body_sources(html_content)
        html_content = strip_html_wrapper(html_content)

        # ⭐ FIX: Clean article text BEFORE saving
        html_content = clean_text(html_content)

        print(f"[DEBUG] Generated article length: {len(html_content)} characters")
        return html_content
    except Exception as e:
        print(f"[ERROR] Article generation failed: {e}")
        return ""

def fetch_cover_image(query):
    print(f"[DEBUG] Fetching cover image for query: {query}")
    headers = {"Authorization": PEXELS_API_KEY}
    params = {"query": query, "per_page": 1}
    try:
        res = requests.get(PEXELS_URL, headers=headers, params=params)
        res_json = res.json()
        print(f"[DEBUG] Pexels API response keys: {list(res_json.keys())}")
        return res_json['photos'][0]['src']['original']
    except Exception as e:
        print(f"[ERROR] Failed to fetch cover image: {e}")
        return None

def sprinkle_images_in_article(article_text, image_urls):
    print(f"[DEBUG] Sprinkling {len(image_urls)} images into article")
    paragraphs = article_text.split('\n\n')
    if len(paragraphs) < 3 or not image_urls:
        return article_text
    spaced_indices = list(range(1, len(paragraphs), max(1, len(paragraphs)//(len(image_urls)+1))))
    for i, img_url in zip(spaced_indices, image_urls):
        img_tag = f'<img src="{img_url}" alt="Related image" style="width:100%;margin:15px 0;border-radius:10px;">'
        paragraphs.insert(i, img_tag)
    return "\n\n".join(paragraphs)

def save_article_to_db(title, category, html_content):
    print(f"[DEBUG] Saving article to DB: {title}")

    # ⭐ FIX: clean title + clean article before saving
    title = clean_text(title)
    html_content = clean_text(html_content)

    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                id SERIAL PRIMARY KEY,
                title TEXT,
                category TEXT,
                content TEXT,
                created_at TIMESTAMP
            )
        """)
        cur.execute("""
            INSERT INTO articles (title, category, content, created_at)
            VALUES (%s, %s, %s, %s)
        """, (title, category, html_content, datetime.now()))
        conn.commit()
        cur.close()
        conn.close()
        print(f"[✅] Saved article: {title!r}")
    except Exception as e:
        print(f"[❌] Error saving article: {e}")

def mark_headline_as_processed(id):
    print(f"[DEBUG] Marking headline as processed: {id}")
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("UPDATE headlines SET generated = TRUE WHERE id = %s", (id,))
        conn.commit()
        cur.close()
        conn.close()
        print(f"[DEBUG] Headline {id} marked as processed.")
    except Exception as e:
        print(f"[ERROR] Failed to mark headline as processed: {e}")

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
    print(f"[DEBUG] Added article hash to history file")

# ------------------- BATCH GENERATOR -------------------
def generate_articles_batch():
    for category, site_name in CATEGORIES.items():
        print(f"\n[INFO] Generating article for category '{category}' ({site_name})")
        api_index = CATEGORY_API_MAP.get(category, 0)
        api_key = OPENROUTER_APIS[api_index]
        print(f"[DEBUG] Using API key index {api_index}")

        headlines = fetch_unprocessed_headlines(category, limit=1)
        if not headlines:
            print(f"[INFO] No unprocessed headlines for category '{category}'")
            continue

        for id, original_headline, published_at, url, source, cat in headlines:
            print(f"[DEBUG] Processing headline ID {id}: {original_headline}")
            rephrased_title = rephrase_headline(original_headline, api_key)
            rephrased_title = clean_headline(rephrased_title)
            rephrased_title = limit_title_words(rephrased_title, min_words=10, max_words=12)

            # ⭐ FIX: Clean title after transformations
            rephrased_title = clean_text(rephrased_title)

            print(f"[DEBUG] Final rephrased title: {rephrased_title}")

            keywords = pick_keywords(category)
            print(f"[DEBUG] Picked keywords: {keywords}")
            article_html = generate_article(rephrased_title, keywords, api_key)

            if not article_html or len(article_html) < 100:
                print(f"[SKIP] Article too short for headline: {rephrased_title!r} (Length: {len(article_html)})")
                continue

            if is_duplicate(article_html):
                print(f"[SKIP] Duplicate article for headline: {rephrased_title!r}")
                continue

            image_urls = []
            cover_image_url = fetch_cover_image(rephrased_title)
            if cover_image_url:
                image_urls.append(cover_image_url)
            print(f"[DEBUG] Image URLs: {image_urls}")

            article_with_images = sprinkle_images_in_article(article_html, image_urls)
            if cover_image_url:
                article_with_images = f'<img src="{cover_image_url}" alt="{rephrased_title}" style="width:100%;border-radius:10px;">\n' + article_with_images

            save_article_to_db(rephrased_title, category, article_with_images)
            mark_headline_as_processed(id)
            save_history(article_with_images)

            print(f"[✅] Article generated and saved for headline: {rephrased_title!r}")

        print("-" * 60)
        time.sleep(2)

# ------------------ MAIN RUNNER ------------------
if __name__ == "__main__":
    print("[INFO] Starting article generator batch run...\n")
    generate_articles_batch()
    print("[DONE] Batch run finished]")   ,
