"""
news_scraper.py
===============
News Scraper V2 — scraping berita by keyword / issue / dork dari berbagai sumber.

Sumber yang di-support:
  1. Google News RSS           (paling reliable, no login needed)
  2. Google News via Playwright (bisa ambil lebih banyak, trending section)
  3. Bing News Search          (sebagai backup)
  4. NewsAPI.org               (butuh API key gratis)
  5. GNews API                 (butuh API key gratis)
  6. Wayback Machine CDX API   (ambil konten terhapus dari archive.org) ← NEW
  7. Google Cache              (ambil dari cache Google sebelum terhapus) ← NEW
  8. Google Dorking            (site:, "quoted", @username, dll) ← NEW

Cara install tambahan:
  pip install requests playwright newspaper3k lxml_html_clean readability-lxml colorama python-dotenv
"""

import os
import re
import json
import time
import random
import hashlib
import base64
import requests
import traceback
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Dict, Optional, Tuple
from urllib.parse import quote, urlencode, urlparse, urljoin, unquote, parse_qs
from concurrent.futures import ThreadPoolExecutor, as_completed

from dotenv import load_dotenv
from colorama import Fore, init
from playwright.sync_api import sync_playwright, Page, BrowserContext

_ENGINE_ROOT = os.path.dirname(os.path.abspath(__file__))
_BACKEND_ROOT = os.path.dirname(_ENGINE_ROOT)
load_dotenv(os.path.join(_BACKEND_ROOT, ".env"))
init(autoreset=True)

from platforms import SITE_PLATFORMS
from direct_scraper import scrape_sites as direct_scrape_sites, SUPPORTED_SITES as DIRECT_SUPPORTED_SITES

# ── CONFIG ─────────────────────────────────────────────────────────────────
HEADLESS        = os.getenv("HEADLESS", "true").lower() == "true"
PROXY           = os.getenv("PROXY", "")
PROFILE_DIR     = os.getenv("NEWS_PROFILE_DIR", "chrome_profile_news")
NEWSAPI_KEY     = os.getenv("NEWSAPI_KEY", "")
GNEWS_KEY       = os.getenv("GNEWS_KEY", "")
_raw_serp_key   = os.getenv("SERPAPI_KEY", "")


def _valid_serpapi_key(key: str) -> bool:
    """SerpAPI key harus string pendek; bukan URL placeholder."""
    if not key or not str(key).strip():
        return False
    k = str(key).strip()
    if k.startswith("http") or "serpapi.com" in k.lower():
        return False
    return len(k) >= 16


SERPAPI_KEY     = _raw_serp_key if _valid_serpapi_key(_raw_serp_key) else ""
DEFAULT_LANG    = os.getenv("NEWS_LANG", "id")
DEFAULT_REGION  = os.getenv("NEWS_REGION", "ID")

CHROME_PROFILE  = os.path.join(_BACKEND_ROOT, PROFILE_DIR)
OUTPUT_DIR      = os.path.join(_BACKEND_ROOT, "output")
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(CHROME_PROFILE, exist_ok=True)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent":      UA,
    "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br",
}
# Tanpa "br" — requests tidak decode Brotli tanpa paket tambahan
HTML_HEADERS = {**HEADERS, "Accept-Encoding": "gzip, deflate"}

GNEWS_RSS_BASE    = "https://news.google.com/rss/search"
BING_NEWS_BASE    = "https://www.bing.com/news/search"
WAYBACK_CDX_BASE  = "http://web.archive.org/cdx/search/cdx"
WAYBACK_BASE      = "https://web.archive.org/web"
GCACHE_BASE       = "https://webcache.googleusercontent.com/search?q=cache:"
SERPAPI_BASE      = "https://serpapi.com/search"


# ============================================================================
# HELPERS
# ============================================================================

def _article_id(url: str, title: str = "") -> str:
    raw = (url or title or "").strip().lower()
    raw = re.sub(r"[?&](utm_[^&]+|ref=[^&]+)", "", raw).rstrip("/")
    return hashlib.md5(raw.encode()).hexdigest()[:12]

def _clean_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text

def _parse_rss_date(date_str: str) -> Tuple[str, int]:
    if not date_str:
        return "", 0
    formats = [
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S %Z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y%m%d%H%M%S",
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(date_str.strip(), fmt)
            return dt.isoformat(), int(dt.timestamp())
        except Exception:
            pass
    return date_str, 0

def _normalize_article(raw: Dict, source_name: str, query: str, rank: int) -> Dict:
    title     = _clean_text(raw.get("title", ""))
    url       = (raw.get("url") or raw.get("link") or "").strip()
    summary   = _clean_text(raw.get("summary") or raw.get("description") or raw.get("content", ""))[:1000]
    image_url = raw.get("image") or raw.get("urlToImage") or raw.get("image_url") or ""

    pub_date_raw = raw.get("publishedAt") or raw.get("published") or raw.get("publish_date") or ""
    if pub_date_raw:
        pub_iso, pub_ts = _parse_rss_date(pub_date_raw)
    else:
        pub_iso, pub_ts = "", 0

    author = raw.get("author") or raw.get("creator") or ""
    if isinstance(author, list):
        author = ", ".join(author)

    source = raw.get("source") or {}
    if isinstance(source, dict):
        source_label = source.get("name") or source_name
    else:
        source_label = str(source) or source_name

    return {
        "article_id":      _article_id(url, title),
        "rank":            rank,
        "title":           title,
        "url":             url,
        "archive_url":     raw.get("archive_url", ""),
        "cache_url":       raw.get("cache_url", ""),
        "summary":         summary,
        "image_url":       image_url,
        "author":          author,
        "source":          source_label,
        "source_type":     source_name,
        "publish_date":    pub_iso,
        "publish_ts":      pub_ts,
        "query":           query,
        "dork_query":      raw.get("dork_query", ""),
        "full_text":       raw.get("full_text", ""),
        "full_text_len":   len(raw.get("full_text", "")),
        "is_archived":     raw.get("is_archived", False),
        "is_cached":       raw.get("is_cached", False),
        "scraped_at":      datetime.now().isoformat(),
    }


# ============================================================================
# SOURCE 1: Google News RSS
# ============================================================================

def fetch_google_news_rss(
    query: str,
    lang: str = DEFAULT_LANG,
    region: str = DEFAULT_REGION,
    max_results: int = 100,
) -> List[Dict]:
    print(Fore.CYAN + f"\n📡 [Google RSS] '{query}' lang={lang}...")
    params = {
        "q":    query,
        "hl":   f"{lang}-{region}",
        "gl":   region,
        "ceid": f"{region}:{lang}",
    }
    url = f"{GNEWS_RSS_BASE}?{urlencode(params)}"
    articles = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            print(Fore.YELLOW + f"   ⚠️  Google RSS status {resp.status_code}")
            return []
        root  = ET.fromstring(resp.content)
        items = root.findall(".//item")
        for i, item in enumerate(items[:max_results], 1):
            title       = item.findtext("title", "")
            link        = item.findtext("link", "")
            pub_raw     = item.findtext("pubDate", "")
            desc        = item.findtext("description", "")
            source_el   = item.find("source")
            source_name = source_el.text if source_el is not None else ""
            desc = re.sub(r"<[^>]+>", " ", desc).strip()
            articles.append({
                "title": _clean_text(title), "url": link,
                "description": desc[:500], "source": source_name, "publishedAt": pub_raw,
            })
        print(Fore.GREEN + f"   ✅ Google RSS: {len(articles)} artikel")
        return articles
    except Exception as e:
        print(Fore.RED + f"   ❌ Google RSS error: {e}")
        return []

def fetch_google_news_rss_trending(region: str = DEFAULT_REGION) -> List[Dict]:
    lang = "id" if region == "ID" else "en"
    url  = f"https://news.google.com/rss?hl={lang}-{region}&gl={region}&ceid={region}:{lang}"
    print(Fore.CYAN + f"\n📡 [Google RSS Trending] region={region}...")
    articles = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return []
        root  = ET.fromstring(resp.content)
        items = root.findall(".//item")
        for i, item in enumerate(items[:50], 1):
            title       = item.findtext("title", "")
            link        = item.findtext("link", "")
            pub_raw     = item.findtext("pubDate", "")
            desc        = item.findtext("description", "")
            source_el   = item.find("source")
            source_name = source_el.text if source_el is not None else ""
            desc = re.sub(r"<[^>]+>", " ", desc).strip()
            articles.append({
                "title": _clean_text(title), "url": link,
                "description": desc[:500], "source": source_name, "publishedAt": pub_raw,
            })
        print(Fore.GREEN + f"   ✅ Google Trending: {len(articles)} artikel")
        return articles
    except Exception as e:
        print(Fore.RED + f"   ❌ Google Trending error: {e}")
        return []


# ── Google News Topic URLs ────────────────────────────────────────────────
GNEWS_TOPICS: Dict[str, str] = {
    "top":          "CAAqJggKIiBDQkFTRWdvSUwyMHZNRFZxYUdjU0JtVnVMVWRDR1FBUAE",
    "indonesia":    "CAAqJQgKIh9DQkFTRVFvSUwyMHZNRE55ZVc0U0JXVnVMVWRDS0FBUAE",
    "world":        "CAAqJggKIiBDQkFTRWdvSUwyMHZNRGx1YlY4U0JtVnVMVWRDS0FBUAE",
    "business":     "CAAqJggKIiBDQkFTRWdvSUwyMHZNRGx6TVdZU0JtVnVMVWRDR1FBUAE",
    "technology":   "CAAqJggKIiBDQkFTRWdvSUwyMHZNRGRqTVhZU0JtVnVMVWRDS0FBUAE",
    "entertainment":"CAAqJggKIiBDQkFTRWdvSUwyMHZNREpxYW5RU0JtVnVMVWRDS0FBUAE",
    "sports":       "CAAqJggKIiBDQkFTRWdvSUwyMHZNRFp1ZEdvU0JtVnVMVWRDS0FBUAE",
    "science":      "CAAqJggKIiBDQkFTRWdvSUwyMHZNRFp0Y1RjU0JtVnVMVWRDS0FBUAE",
    "health":       "CAAqJQgKIh9DQkFTRVFvSUwyMHZNR3QwTlRFU0JXVnVMVWRDS0FBUAE",
}

_GNEWS_EXTRACT_JS = """() => {
    const articles = [];
    const seen = new Set();

    // Ambil semua link artikel (class WwrzSb di topics page, VDXfz di stories page)
    const links = document.querySelectorAll('a.WwrzSb, a.VDXfz, a.JtKRv');
    for (const a of links) {
        const href = a.getAttribute('href') || '';
        if (!href.includes('/read/') && !href.includes('/articles/')) continue;

        const fullUrl = href.startsWith('http') ? href
            : href.startsWith('./') ? 'https://news.google.com' + href.slice(1)
            : 'https://news.google.com' + href;

        if (seen.has(fullUrl)) continue;
        seen.add(fullUrl);

        // Cari judul — bisa di dalam elemen itu sendiri atau parent
        let title = a.textContent.trim();
        const parentCard = a.closest('article, [class*="card"], div[class]');
        if (parentCard) {
            const h = parentCard.querySelector('h3, h4, [class*="title"]');
            if (h && h.textContent.trim().length > title.length) {
                title = h.textContent.trim();
            }
        }

        // Cari source/publisher
        let source = '';
        if (parentCard) {
            const srcEl = parentCard.querySelector('[data-n-tid], .vr1PYe, time + span, [class*="source"]');
            if (srcEl) source = srcEl.textContent.trim();
        }

        // Cari waktu
        let timeStr = '';
        if (parentCard) {
            const timeEl = parentCard.querySelector('time, [datetime]');
            if (timeEl) {
                timeStr = timeEl.getAttribute('datetime') || timeEl.textContent.trim();
            }
        }

        if (title.length > 10) {
            articles.push({ title, url: fullUrl, source, time: timeStr });
        }
    }
    return articles;
}"""

_GNEWS_STORIES_LINKS_JS = """() => {
    const links = [];
    const seen = new Set();
    const els = document.querySelectorAll('a.jKHa4e, a[href*="/stories/"]');
    for (const a of els) {
        const href = a.getAttribute('href') || '';
        if (!href.includes('/stories/')) continue;
        const fullUrl = href.startsWith('http') ? href
            : href.startsWith('./') ? 'https://news.google.com' + href.slice(1)
            : 'https://news.google.com' + href;
        if (!seen.has(fullUrl)) {
            seen.add(fullUrl);
            links.push(fullUrl);
        }
    }
    return links;
}"""


def fetch_google_news_trending_playwright(
    topics: Optional[List[str]] = None,
    include_perspectives: bool = True,
    max_articles: int = 300,
    region: str = DEFAULT_REGION,
) -> List[Dict]:
    """
    Scrape Google News Topics page via Playwright.
    Scroll infinite + klik semua "More headlines and perspectives".
    Return ratusan artikel trending.
    """
    topics = topics or ["top", "indonesia"]
    lang = "id" if region == "ID" else "en"
    all_articles: List[Dict] = []
    seen_urls: set = set()

    print(Fore.CYAN + f"\n🔥 [Google News Playwright] topics={topics} perspectives={include_perspectives}")

    pw = None
    ctx = None
    try:
        pw = sync_playwright().start()
        stealth = """
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.chrome = { runtime: {} };
            delete navigator.__proto__.webdriver;
            Object.defineProperty(navigator, 'languages', {get: () => ['id-ID','id','en-US','en']});
        """
        args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox", "--disable-notifications",
            "--window-size=1366,768",
        ]
        if PROXY:
            args.append(f"--proxy-server={PROXY}")

        ctx = pw.chromium.launch_persistent_context(
            os.path.join(CHROME_PROFILE, "chrome_trending"),
            headless=HEADLESS,
            args=args,
            user_agent=UA,
            locale="id-ID",
            timezone_id="Asia/Jakarta",
            viewport={"width": 1366, "height": 768},
        )
        ctx.on("page", lambda p: p.add_init_script(stealth))

        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        def smart_block(route):
            rt = route.request.resource_type
            url = route.request.url
            if rt in ("image", "media", "font") and "google" not in url:
                route.abort()
            else:
                route.continue_()
        page.route("**/*", smart_block)

        for topic_key in topics:
            topic_id = GNEWS_TOPICS.get(topic_key, topic_key)
            topic_url = (
                f"https://news.google.com/topics/{topic_id}"
                f"?hl={lang}-{region}&gl={region}&ceid={region}%3A{lang}"
            )
            print(Fore.YELLOW + f"\n   📰 Topic '{topic_key}': {topic_url[:80]}...")

            try:
                page.goto(topic_url, wait_until="domcontentloaded", timeout=30000)
                time.sleep(random.uniform(3.0, 5.0))

                # ── Infinite scroll untuk load semua cluster ──
                MAX_SCROLLS = 12
                for scroll_i in range(MAX_SCROLLS):
                    page.keyboard.press("End")
                    time.sleep(random.uniform(1.5, 2.5))
                    page.keyboard.press("End")
                    time.sleep(random.uniform(1.0, 2.0))

                    # Cek apakah konten baru muncul
                    current_height = page.evaluate("document.body.scrollHeight")
                    if scroll_i > 0:
                        if current_height == prev_height:
                            print(Fore.YELLOW + f"      Scroll {scroll_i+1}: no new content - stop")
                            break
                    prev_height = current_height
                    print(Fore.CYAN + f"      Scroll {scroll_i+1}: height={current_height}")

                # ── Extract artikel dari halaman utama topic ──
                main_results = page.evaluate(_GNEWS_EXTRACT_JS) or []
                added_main = 0
                for art in main_results:
                    url = art.get("url", "")
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        all_articles.append({
                            "title": art.get("title", ""),
                            "url": url,
                            "description": "",
                            "source": art.get("source", ""),
                            "publishedAt": art.get("time", ""),
                            "topic": topic_key,
                            "source_type": "google_news_trending",
                        })
                        added_main += 1
                print(Fore.GREEN + f"   +{added_main} artikel dari topic '{topic_key}' (main page)")

                # ── Klik semua "More headlines and perspectives" ──
                if include_perspectives:
                    story_links = page.evaluate(_GNEWS_STORIES_LINKS_JS) or []
                    print(Fore.CYAN + f"   Found {len(story_links)} 'More headlines' links")

                    for si, story_url in enumerate(story_links):
                        if len(all_articles) >= max_articles:
                            break
                        try:
                            page.goto(story_url, wait_until="domcontentloaded", timeout=25000)
                            time.sleep(random.uniform(2.5, 4.0))

                            # Scroll halaman stories
                            for _ in range(3):
                                page.keyboard.press("End")
                                time.sleep(random.uniform(0.8, 1.5))

                            story_results = page.evaluate(_GNEWS_EXTRACT_JS) or []
                            added_story = 0
                            for art in story_results:
                                url = art.get("url", "")
                                if url and url not in seen_urls:
                                    seen_urls.add(url)
                                    all_articles.append({
                                        "title": art.get("title", ""),
                                        "url": url,
                                        "description": "",
                                        "source": art.get("source", ""),
                                        "publishedAt": art.get("time", ""),
                                        "topic": topic_key,
                                        "source_type": "google_news_trending",
                                    })
                                    added_story += 1
                            if added_story > 0:
                                print(Fore.CYAN + f"      Story {si+1}/{len(story_links)}: +{added_story} artikel")
                        except Exception as e:
                            print(Fore.YELLOW + f"      Story {si+1} skip: {e}")
                            continue

                    # Kembali ke topic page untuk topic berikutnya
                    # (tidak perlu — loop topic_key akan goto baru)

            except Exception as e:
                print(Fore.RED + f"   ❌ Topic '{topic_key}' error: {e}")
                traceback.print_exc()
                continue

        print(Fore.GREEN + f"\n   ✅ Google News Playwright: total {len(all_articles)} artikel trending")

    except Exception as e:
        print(Fore.RED + f"   ❌ Google News Playwright fatal: {e}")
        traceback.print_exc()
    finally:
        try:
            if ctx: ctx.close()
            if pw:  pw.stop()
        except Exception:
            pass

    return all_articles[:max_articles]


# ============================================================================
# SOURCE 2: Bing News
# ============================================================================

def fetch_bing_news(
    query: str,
    lang: str = DEFAULT_LANG,
    region: str = DEFAULT_REGION,
    max_results: int = 50,
) -> List[Dict]:
    print(Fore.CYAN + f"\n📡 [Bing News] '{query}'...")
    mkt    = f"{lang}-{region}"
    params = {"q": query, "setlang": lang, "setmkt": mkt, "count": max_results, "first": 1}
    url    = f"{BING_NEWS_BASE}?{urlencode(params)}"
    articles = []
    try:
        resp = requests.get(url, headers={**HEADERS, "Referer": "https://www.bing.com/"}, timeout=20)
        if resp.status_code != 200:
            return []
        html     = resp.text
        titles   = re.findall(r'<a[^>]+class="title[^"]*"[^>]*>(.*?)</a>', html, re.S)
        urls     = re.findall(r'<a[^>]+class="title[^"]*"\s+href="([^"]+)"', html)
        descs    = re.findall(r'class="snippet[^"]*"[^>]*>(.*?)</(?:p|div|span)>', html, re.S)
        sources  = re.findall(r'class="source[^"]*"[^>]*>(.*?)</(?:span|div|a)>', html, re.S)
        dates    = re.findall(r'datetime="([^"]+)"', html)
        # JSON-LD fallback
        jsonlds = re.findall(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S)
        for jld in jsonlds:
            try:
                obj = json.loads(jld)
                if isinstance(obj, dict) and obj.get("@type") in ("NewsArticle", "Article"):
                    articles.append({
                        "title": obj.get("headline", ""), "url": obj.get("url", ""),
                        "description": obj.get("description", ""),
                        "source": obj.get("publisher", {}).get("name", "Bing"),
                        "publishedAt": obj.get("datePublished", ""),
                    })
            except Exception:
                pass
        for i in range(min(len(titles), len(urls), max_results)):
            title = _clean_text(titles[i]) if i < len(titles) else ""
            u     = urls[i] if i < len(urls) else ""
            if not title or not u or any(x in u for x in ["bing.com", "javascript:", "#"]):
                continue
            articles.append({
                "title":       title,
                "url":         u,
                "description": _clean_text(descs[i])[:500] if i < len(descs) else "",
                "source":      _clean_text(sources[i]) if i < len(sources) else "Bing",
                "publishedAt": dates[i] if i < len(dates) else "",
            })
        seen   = set()
        unique = []
        for a in articles:
            aid = _article_id(a["url"], a["title"])
            if aid not in seen:
                seen.add(aid)
                unique.append(a)
        print(Fore.GREEN + f"   ✅ Bing News: {len(unique)} artikel")
        return unique[:max_results]
    except Exception as e:
        print(Fore.RED + f"   ❌ Bing News error: {e}")
        return []


# ============================================================================
# SOURCE 3: NewsAPI.org
# ============================================================================

def fetch_newsapi(query: str, lang: str = DEFAULT_LANG, max_results: int = 100, api_key: str = NEWSAPI_KEY) -> List[Dict]:
    if not api_key:
        return []
    print(Fore.CYAN + f"\n📡 [NewsAPI] '{query}'...")
    params = {"q": query, "language": lang, "sortBy": "publishedAt", "pageSize": min(max_results, 100), "apiKey": api_key}
    try:
        resp = requests.get("https://newsapi.org/v2/everything", params=params, headers=HEADERS, timeout=20)
        if resp.status_code not in (200,):
            return []
        data     = resp.json()
        articles = data.get("articles", [])
        print(Fore.GREEN + f"   ✅ NewsAPI: {len(articles)} artikel")
        return articles
    except Exception as e:
        print(Fore.RED + f"   ❌ NewsAPI error: {e}")
        return []


# ============================================================================
# SOURCE 4: GNews API
# ============================================================================

def fetch_gnews_api(query: str, lang: str = DEFAULT_LANG, region: str = DEFAULT_REGION, max_results: int = 100, api_key: str = GNEWS_KEY) -> List[Dict]:
    if not api_key:
        return []
    print(Fore.CYAN + f"\n📡 [GNews API] '{query}'...")
    params = {"q": query, "lang": lang, "country": region.lower(), "max": min(max_results, 100), "sortby": "publishedAt", "apikey": api_key}
    try:
        resp = requests.get("https://gnews.io/api/v4/search", params=params, timeout=20)
        if resp.status_code != 200:
            return []
        data = resp.json()
        articles = data.get("articles", [])
        print(Fore.GREEN + f"   ✅ GNews API: {len(articles)} artikel")
        return articles
    except Exception as e:
        print(Fore.RED + f"   ❌ GNews API error: {e}")
        return []


# ============================================================================
# SOURCE 5: Google News via Playwright
# ============================================================================

class GoogleNewsPlaywright:
    def __init__(self):
        self.playwright = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None

    def __enter__(self): return self
    def __exit__(self, *_): self.close()

    def _build_context(self) -> BrowserContext:
        self.playwright = sync_playwright().start()
        stealth_script = """
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
            window.chrome = { runtime: {} };
            Object.defineProperty(navigator, 'languages', {get: () => ['id-ID', 'id', 'en-US']});
            delete navigator.__proto__.webdriver;
        """
        args = ["--disable-blink-features=AutomationControlled", "--disable-notifications", "--no-sandbox", "--mute-audio"]
        if PROXY:
            args.append(f"--proxy-server={PROXY}")
        context = self.playwright.chromium.launch_persistent_context(
            CHROME_PROFILE, headless=HEADLESS, args=args,
            viewport={"width": 1366, "height": 768}, user_agent=UA,
            locale="id-ID", timezone_id="Asia/Jakarta",
        )
        context.on("page", lambda p: p.add_init_script(stealth_script))
        return context

    def initialize(self):
        if self.context:
            return
        print(Fore.CYAN + "\n🌐 Browser Google News...")
        self.context = self._build_context()
        self.page    = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
        print(Fore.GREEN + "✅ Browser siap")

    def close(self):
        try:
            if self.context: self.context.close()
            if self.playwright: self.playwright.stop()
        except Exception: pass

    def scrape_topic(self, query: str, max_articles: int = 80) -> List[Dict]:
        self.initialize()
        url = f"https://news.google.com/search?q={quote(query)}&hl={DEFAULT_LANG}-{DEFAULT_REGION}&gl={DEFAULT_REGION}&ceid={DEFAULT_REGION}:{DEFAULT_LANG}"
        print(Fore.YELLOW + f"\n🌍 Google News PW: {url[:80]}...")
        self.page.goto(url)
        time.sleep(4)
        articles_raw = []
        last_count   = 0
        for scroll in range(5):
            try:
                items = self.page.evaluate(r"""() => {
                    const results = [];
                    const cards = document.querySelectorAll('article');
                    for (const card of cards) {
                        try {
                            const titleEl = card.querySelector('[class*="title"], h3, h4');
                            const linkEl  = card.querySelector('a[href]');
                            const srcEl   = card.querySelector('[class*="source"], [class*="publisher"]');
                            const timeEl  = card.querySelector('time');
                            const imgEl   = card.querySelector('img[src]');
                            const title   = titleEl ? titleEl.textContent.trim() : '';
                            let link      = linkEl ? linkEl.getAttribute('href') : '';
                            if (link && link.startsWith('./')) link = 'https://news.google.com/' + link.slice(2);
                            if (title && link)
                                results.push({
                                    title, link,
                                    source: srcEl ? srcEl.textContent.trim() : '',
                                    publishedAt: timeEl ? (timeEl.getAttribute('datetime') || timeEl.textContent.trim()) : '',
                                    image: imgEl ? imgEl.getAttribute('src') : '',
                                });
                        } catch(e) {}
                    }
                    return results;
                }""")
                if items:
                    articles_raw = items
            except Exception: pass
            if len(articles_raw) >= max_articles: break
            if scroll > 1 and len(articles_raw) == last_count: break
            last_count = len(articles_raw)
            self.page.keyboard.press("End")
            time.sleep(random.uniform(1.5, 2.5))
        parsed = []
        for a in articles_raw[:max_articles]:
            title = _clean_text(a.get("title", ""))
            u     = a.get("link", "")
            if not title or not u:
                continue
            parsed.append({"title": title, "url": u, "description": "", "source": a.get("source", "Google News"), "publishedAt": a.get("publishedAt", ""), "image": a.get("image", "")})
        print(Fore.GREEN + f"   ✅ Playwright: {len(parsed)} artikel")
        return parsed


# ============================================================================
# SOURCE 6: Wayback Machine (archive.org) — artikel terhapus
# ============================================================================

def fetch_wayback_machine(
    query: str,
    max_results: int = 50,
    domain_filter: str = "",   # misal "detik.com" untuk filter domain
    from_date: str = "",        # format YYYYMMDD, misal "20200101"
    to_date: str   = "",        # format YYYYMMDD, misal "20241231"
) -> List[Dict]:
    """
    Cari artikel di Wayback Machine (archive.org) berdasarkan keyword.
    Bisa ambil konten yang sudah TERHAPUS dari sumber aslinya.

    Strategy:
    1. Query CDX API untuk cari URL yang pernah di-snapshot
    2. Ambil snapshot terbaru tiap URL
    3. Return link arsip + link asli
    """
    print(Fore.CYAN + f"\n🕰️  [Wayback] '{query}' domain={domain_filter or 'all'}...")
    articles = []

    # ── Build CDX query ───────────────────────────────────────────────────
    # Kalau ada domain filter (misal site:instagram.com), pakai matchType=domain
    if domain_filter:
        df = domain_filter.strip()
        search_url = df[5:].strip() if df.lower().startswith("site:") else df
        params = {
            "url":         f"*.{search_url}/*",
            "matchType":   "domain",
            "output":      "json",
            "fl":          "original,timestamp,statuscode,mimetype,length",
            "filter":      ["statuscode:200", "mimetype:text/html"],
            "limit":       max_results * 3,  # ambil lebih, filter nanti
            "collapse":    "urlkey",          # dedup by URL
            "from":        from_date,
            "to":          to_date,
        }
        # Tambah keyword sebagai filter di URL kalau ada
        if query and not any(c in query for c in ["site:", "\"", "@"]):
            # Pure keyword → filter URL yang mengandung keyword
            keyword_slug = re.sub(r"[^a-z0-9\-]", "", query.lower().replace(" ", "-"))
            if keyword_slug:
                params["filter"].append(f"original:.*{keyword_slug}.*")
    else:
        # Cari berdasarkan keyword di URL (Google-style: keyword in URL path)
        # Gunakan query langsung ke CDX dengan keyword sebagai part of URL
        kw_slug = re.sub(r'[^\w\-]', '*', query.lower().replace(" ", "*"))
        params  = {
            "url":       f"*{kw_slug}*",
            "matchType": "prefix",
            "output":    "json",
            "fl":        "original,timestamp,statuscode,mimetype,length",
            "filter":    ["statuscode:200", "mimetype:text/html"],
            "limit":     max_results * 2,
            "collapse":  "urlkey",
            "from":      from_date,
            "to":        to_date,
        }

    # Hapus param kosong
    params = {k: v for k, v in params.items() if v and v != []}
    if "filter" in params and isinstance(params["filter"], list):
        # requests tidak support list values langsung untuk CDX → manual join
        filter_list = params.pop("filter")
    else:
        filter_list = []

    try:
        # Build URL manual untuk multiple filter params
        base_params  = urlencode({k: v for k, v in params.items()})
        filter_str   = "&".join(f"filter={quote(f)}" for f in filter_list)
        full_url     = f"{WAYBACK_CDX_BASE}?{base_params}"
        if filter_str:
            full_url += f"&{filter_str}"

        print(Fore.CYAN + f"   🔍 CDX query: {full_url[:100]}...")
        resp = requests.get(full_url, headers=HEADERS, timeout=30)

        if resp.status_code != 200:
            print(Fore.YELLOW + f"   ⚠️  Wayback CDX status {resp.status_code}")
            return []

        lines = resp.json()
        if not lines or len(lines) < 2:
            print(Fore.YELLOW + "   ⚠️  Wayback: tidak ada hasil")
            return []

        # Baris pertama adalah header
        headers_row = lines[0]  # ["original","timestamp","statuscode","mimetype","length"]
        col_map     = {h: i for i, h in enumerate(headers_row)}

        seen_urls = set()
        count     = 0

        for row in lines[1:]:
            if count >= max_results:
                break
            try:
                original  = row[col_map["original"]]
                timestamp = row[col_map["timestamp"]]
                status    = row[col_map.get("statuscode", -1)] if "statuscode" in col_map else "200"
                mimetype  = row[col_map.get("mimetype", -1)] if "mimetype" in col_map else "text/html"

                if original in seen_urls:
                    continue
                if "text/html" not in str(mimetype):
                    continue
                seen_urls.add(original)

                # Build archive URL
                archive_url = f"{WAYBACK_BASE}/{timestamp}/{original}"
                # Parse tanggal dari timestamp (format: YYYYMMDDHHMMSS)
                pub_date = ""
                if len(timestamp) >= 8:
                    try:
                        pub_date = datetime.strptime(timestamp[:14], "%Y%m%d%H%M%S").isoformat()
                    except Exception:
                        pub_date = timestamp

                # Extract judul dari URL (best-effort sebelum full-text)
                path  = urlparse(original).path
                slugs = [s for s in path.split("/") if len(s) > 10 and not s.isdigit()]
                title_guess = slugs[-1].replace("-", " ").replace("_", " ").title() if slugs else original

                articles.append({
                    "title":       title_guess,
                    "url":         original,
                    "archive_url": archive_url,
                    "description": f"Archived: {timestamp[:8]}",
                    "source":      urlparse(original).netloc,
                    "publishedAt": pub_date,
                    "is_archived": True,
                })
                count += 1
            except Exception as e:
                continue

        print(Fore.GREEN + f"   ✅ Wayback Machine: {len(articles)} snapshot")
        return articles

    except Exception as e:
        print(Fore.RED + f"   ❌ Wayback error: {e}")
        traceback.print_exc()
        return []


def fetch_wayback_full_text(archive_url: str) -> str:
    """
    Ambil full text dari URL arsip Wayback Machine.
    Strip toolbar Wayback sebelum parse.
    """
    try:
        resp = requests.get(archive_url, headers=HEADERS, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return ""
        html = resp.text
        # Hapus Wayback toolbar (<!-- BEGIN WAYBACK TOOLBAR ... END WAYBACK TOOLBAR -->)
        html = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR.*?END WAYBACK TOOLBAR -->', '', html, flags=re.S)
        # Hapus script tag Wayback
        html = re.sub(r'<script[^>]*>\s*window\.__wm.*?</script>', '', html, flags=re.S)
        # Extract paragraphs
        paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.S)
        texts = []
        for p in paragraphs:
            clean = re.sub(r"<[^>]+>", " ", p)
            clean = re.sub(r"\s+", " ", clean).strip()
            if len(clean) > 40:
                texts.append(clean)
        return "\n\n".join(texts)
    except Exception as e:
        print(Fore.YELLOW + f"   ⚠️  Wayback full text error: {e}")
        return ""


# ============================================================================
# SOURCE 7: Google Cache — artikel yang belum terhapus dari cache Google
# ============================================================================

def fetch_google_cache(url: str) -> Tuple[str, str]:
    """
    Ambil versi cache Google dari sebuah URL.
    Return (cache_url, full_text).
    Cache URL format: https://webcache.googleusercontent.com/search?q=cache:URL
    """
    cache_url = f"{GCACHE_BASE}{quote(url)}"
    try:
        headers = {**HEADERS, "Referer": "https://www.google.com/"}
        resp    = requests.get(cache_url, headers=headers, timeout=20)
        if resp.status_code != 200:
            return cache_url, ""
        html = resp.text
        # Hapus Google cache header
        html = re.sub(r'<div[^>]+id="google-cache-hdr"[^>]*>.*?</div>', '', html, flags=re.S)
        paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.S)
        texts = []
        for p in paragraphs:
            clean = re.sub(r"<[^>]+>", " ", p)
            clean = re.sub(r"\s+", " ", clean).strip()
            if len(clean) > 40:
                texts.append(clean)
        full_text = "\n\n".join(texts)
        return cache_url, full_text
    except Exception as e:
        print(Fore.YELLOW + f"   ⚠️  Google Cache error [{url[:50]}]: {e}")
        return cache_url, ""


def enrich_with_cache(articles: List[Dict], max_enrich: int = 30) -> List[Dict]:
    """
    Untuk setiap artikel yang full_text-nya kosong,
    coba ambil dari Google Cache atau Wayback.
    """
    enriched = 0
    print(Fore.CYAN + f"\n🗂️  Cache enrichment untuk {min(max_enrich, len(articles))} artikel...")
    for art in articles[:max_enrich]:
        if art.get("full_text") and len(art["full_text"]) > 100:
            continue
        url = art.get("url", "")
        if not url:
            continue
        # Coba archive dulu kalau ada archive_url
        if art.get("archive_url"):
            text = fetch_wayback_full_text(art["archive_url"])
            if text and len(text) > 100:
                art["full_text"]     = text
                art["full_text_len"] = len(text)
                art["is_archived"]   = True
                enriched += 1
                time.sleep(random.uniform(0.5, 1.0))
                continue
        # Coba Google Cache
        cache_url, text = fetch_google_cache(url)
        if text and len(text) > 100:
            art["full_text"]     = text
            art["full_text_len"] = len(text)
            art["cache_url"]     = cache_url
            art["is_cached"]     = True
            enriched += 1
        time.sleep(random.uniform(0.5, 1.5))
    print(Fore.GREEN + f"   ✅ Cache enriched: {enriched} artikel")
    return articles


# ============================================================================
# SOURCE 8: Google Dorking
# ============================================================================

def parse_dork_query(dork: str) -> Dict:
    """
    Parse Google dork query dan extract komponen-komponennya.
    Contoh: 'site:instagram.com "@91lived" "bola"'
    Return: {"site": "instagram.com", "quoted": ["@91lived", "bola"], "raw": dork}
    """
    result = {
        "raw":      dork,
        "site":     "",
        "inurl":    "",
        "intitle":  "",
        "intext":   "",
        "filetype": "",
        "quoted":   [],
        "plain":    [],
    }
    # Extract site:
    m = re.search(r'\bsite:([\w\.\-]+)', dork)
    if m:
        result["site"] = m.group(1)

    # Extract inurl:, intitle:, intext:, filetype:
    for key in ("inurl", "intitle", "intext", "filetype"):
        m = re.search(rf'\b{key}:([\w\.\-/]+)', dork)
        if m:
            result[key] = m.group(1)

    # Extract quoted strings
    result["quoted"] = re.findall(r'"([^"]+)"', dork)

    # Sisa (plain keywords) — hapus semua operator
    plain_str = re.sub(r'\b(?:site|inurl|intitle|intext|filetype):\S+', '', dork)
    plain_str = re.sub(r'"[^"]*"', '', plain_str)
    result["plain"] = [w.strip() for w in plain_str.split() if len(w.strip()) > 1]

    return result


def fetch_dork_via_serpapi(dork: str, max_results: int = 100, api_key: str = SERPAPI_KEY) -> List[Dict]:
    """
    Google Dorking via SerpAPI (gratis 100 query/bulan).
    Daftar: https://serpapi.com/
    """
    if not api_key:
        return []
    print(Fore.CYAN + f"\n🎯 [SerpAPI Dork] '{dork[:60]}'...")
    params = {
        "q":       dork,
        "engine":  "google",
        "num":     min(max_results, 100),
        "hl":      DEFAULT_LANG,
        "gl":      DEFAULT_REGION.lower(),
        "api_key": api_key,
    }
    articles = []
    try:
        resp = requests.get(SERPAPI_BASE, params=params, timeout=30)
        if resp.status_code != 200:
            print(Fore.YELLOW + f"   ⚠️  SerpAPI status {resp.status_code}")
            return []
        data    = resp.json()
        results = data.get("organic_results", [])
        for i, r in enumerate(results, 1):
            articles.append({
                "title":       r.get("title", ""),
                "url":         r.get("link", ""),
                "description": r.get("snippet", ""),
                "source":      urlparse(r.get("link", "")).netloc,
                "publishedAt": r.get("date", ""),
                "dork_query":  dork,
            })
        print(Fore.GREEN + f"   ✅ SerpAPI: {len(articles)} hasil")
        return articles
    except Exception as e:
        print(Fore.RED + f"   ❌ SerpAPI error: {e}")
        return []


VALID_SEARCH_ENGINES = frozenset({"google", "bing", "duckduckgo"})
DEFAULT_SEARCH_ENGINES = ["google", "bing", "duckduckgo"]
MAX_AUTO_PAGES = 50  # batas aman — pagination otomatis berhenti sebelum ini
RESULTS_PER_PAGE = 10

_GOOGLE_EXTRACT_JS = """() => {
    const items = [];
    const cards = document.querySelectorAll('div.g, div[data-hveid]');
    for (const card of cards) {
        try {
            const titleEl   = card.querySelector('h3');
            const linkEl    = card.querySelector('a[href]');
            const snippetEl = card.querySelector('.VwiC3b, span[data-ved], .lEBKkf');
            const dateEl    = card.querySelector('.LEwnzc, span[class*="date"]');
            const title   = titleEl   ? titleEl.textContent.trim()   : '';
            const link    = linkEl    ? linkEl.getAttribute('href')   : '';
            const snippet = snippetEl ? snippetEl.textContent.trim() : '';
            const date    = dateEl    ? dateEl.textContent.trim()    : '';
            if (title && link && link.startsWith('http') && !link.includes('google.com/search')) {
                items.push({title, link, snippet, date});
            }
        } catch(e) {}
    }
    return items;
}"""


def _append_google_results(
    raw: List[Dict], query: str, seen: set, articles: List[Dict], max_results: int,
) -> None:
    for r in raw:
        u = r.get("link", "")
        t = r.get("title", "")
        if not u or not t:
            continue
        aid = _article_id(u, t)
        if aid in seen:
            continue
        seen.add(aid)
        articles.append({
            "title":       _clean_text(t),
            "url":         u,
            "description": _clean_text(r.get("snippet", ""))[:500],
            "source":      urlparse(u).netloc,
            "publishedAt": r.get("date", ""),
            "dork_query":  query,
        })
        if len(articles) >= max_results:
            break


def fetch_google_via_chrome(
    query: str,
    max_results: int = 50,
    is_dork: bool = True,
) -> List[Dict]:
    """
    Google search via Chrome — pagination OTOMATIS sampai max_results
    atau tidak ada hasil baru lagi.
    """
    mode_label = "Dork" if is_dork else "Search"
    print(Fore.CYAN + f"\n🌐 [Chrome {mode_label}] '{query[:60]}'... (auto pagination → max {max_results})")
    articles: List[Dict] = []
    seen: set = set()
    page_num = 0

    pw = None
    ctx = None
    try:
        pw  = sync_playwright().start()
        stealth = """
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.chrome = { runtime: {} };
            delete navigator.__proto__.webdriver;
            Object.defineProperty(navigator, 'languages', {get: () => ['id-ID','id','en-US','en']});
        """
        args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox", "--disable-notifications",
            "--window-size=1366,768",
        ]
        if PROXY:
            args.append(f"--proxy-server={PROXY}")

        ctx = pw.chromium.launch_persistent_context(
            os.path.join(CHROME_PROFILE, "chrome_dork" if is_dork else "chrome_web"),
            headless=HEADLESS,
            args=args,
            user_agent=UA,
            locale="id-ID",
            timezone_id="Asia/Jakarta",
            viewport={"width": 1366, "height": 768},
        )
        ctx.on("page", lambda p: p.add_init_script(stealth))

        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        def smart_block(route):
            rt  = route.request.resource_type
            url = route.request.url
            if rt in ("image", "media", "font") and "google" not in url:
                route.abort()
            else:
                route.continue_()
        page.route("**/*", smart_block)

        encoded = quote(query)
        while len(articles) < max_results and page_num < MAX_AUTO_PAGES:
            start = page_num * RESULTS_PER_PAGE
            search_url = (
                f"https://www.google.com/search?q={encoded}"
                f"&num={RESULTS_PER_PAGE}&start={start}"
                f"&hl={DEFAULT_LANG}&gl={DEFAULT_REGION.lower()}"
            )
            print(Fore.YELLOW + f"   📄 Auto hal {page_num + 1}: start={start} (total: {len(articles)}/{max_results})")
            page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            time.sleep(random.uniform(2.5, 4.5))
            for _ in range(2):
                page.keyboard.press("End")
                time.sleep(random.uniform(0.8, 1.5))

            before = len(articles)
            results = page.evaluate(_GOOGLE_EXTRACT_JS)
            _append_google_results(results, query, seen, articles, max_results)
            added = len(articles) - before
            print(Fore.CYAN + f"      +{added} hasil baru")
            if added == 0:
                print(Fore.YELLOW + f"      ⏹ Halaman kosong — stop pagination")
                break
            page_num += 1
            if len(articles) < max_results:
                time.sleep(random.uniform(1.5, 3.0))

    except Exception as e:
        print(Fore.RED + f"   ❌ Chrome {mode_label} error: {e}")
    finally:
        try:
            if ctx: ctx.close()
            if pw:  pw.stop()
        except Exception: pass

    print(Fore.GREEN + f"   ✅ Chrome {mode_label}: {len(articles)} hasil ({page_num} hal)")
    return articles


fetch_dork_via_playwright = lambda q, n=50: fetch_google_via_chrome(q, n, is_dork=True)


def _resolve_redirect_url(href: str) -> str:
    """Unwrap redirect links (Bing, DuckDuckGo, dll) ke URL asli."""
    if not href:
        return ""
    href = href.replace("&amp;", "&")
    if href.startswith("//"):
        href = "https:" + href
    if "duckduckgo.com/l/" in href:
        qs = parse_qs(urlparse(href).query)
        if "uddg" in qs:
            return unquote(qs["uddg"][0])
    if "bing.com/ck/a" in href:
        m = re.search(r"[?&]u=([^&]+)", href)
        if m:
            try:
                raw = m.group(1)
                if raw.startswith("a1"):
                    raw = raw[2:]
                padded = raw + "=" * (-len(raw) % 4)
                decoded = base64.urlsafe_b64decode(padded).decode("utf-8", errors="ignore")
                if decoded.startswith("http"):
                    return decoded
            except Exception:
                pass
    return href


def _search_result_article(
    title: str, url: str, snippet: str, query: str, engine: str, is_dork: bool,
) -> Optional[Dict]:
    url = _resolve_redirect_url(url)
    if not url.startswith("http") or "bing.com/ck/a" in url:
        return None
    mode = "dork" if is_dork else "web"
    return {
        "title":         _clean_text(title),
        "url":           url,
        "description":   _clean_text(snippet)[:500],
        "source":        urlparse(url).netloc,
        "publishedAt":   "",
        "dork_query":    query,
        "source_type":   f"{mode}_{engine}",
        "search_engine": engine,
        "search_mode":   mode,
    }


def fetch_via_bing(
    query: str, max_results: int = 50, is_dork: bool = False,
) -> List[Dict]:
    """Web search via Bing HTML — pagination otomatis."""
    articles: List[Dict] = []
    label = "Dork" if is_dork else "Search"
    print(Fore.CYAN + f"   🔍 Bing {label}: {query[:80]}... (auto pagination → max {max_results})")
    page_num = 0
    try:
        while len(articles) < max_results and page_num < MAX_AUTO_PAGES:
            first = page_num * RESULTS_PER_PAGE + 1
            url = (
                f"https://www.bing.com/search?q={quote(query)}"
                f"&count={RESULTS_PER_PAGE}&first={first}"
            )
            print(Fore.CYAN + f"      📄 Auto hal {page_num + 1}: first={first} ({len(articles)}/{max_results})")
            resp = requests.get(
                url,
                headers={**HTML_HEADERS, "Referer": "https://www.bing.com/"},
                timeout=25,
            )
            resp.raise_for_status()
            html = resp.text
            before = len(articles)
            blocks = re.findall(
                r'<li[^>]*class="[^"]*b_algo[^"]*"[^>]*>(.*?)</li>',
                html, re.S | re.I,
            )
            for block in blocks:
                m = re.search(
                    r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                    block, re.S | re.I,
                )
                if not m:
                    continue
                link, title_raw = m.group(1), m.group(2)
                m_snip = re.search(r'class="b_lineclamp[^"]*"[^>]*>(.*?)</', block, re.S | re.I)
                if not m_snip:
                    m_snip = re.search(r'<p[^>]*>(.*?)</p>', block, re.S | re.I)
                snippet = m_snip.group(1) if m_snip else ""
                item = _search_result_article(title_raw, link, snippet, query, "bing", is_dork)
                if item:
                    articles.append(item)
                if len(articles) >= max_results:
                    break
            if len(articles) == before:
                print(Fore.YELLOW + f"      ⏹ Halaman kosong — stop pagination")
                break
            page_num += 1
            time.sleep(random.uniform(0.8, 1.5))
    except Exception as e:
        print(Fore.RED + f"   ❌ Bing {label} error: {e}")
    print(Fore.GREEN + f"   ✅ Bing {label}: {len(articles)} hasil")
    return articles


def fetch_via_duckduckgo(
    query: str, max_results: int = 50, is_dork: bool = False,
) -> List[Dict]:
    """Web search via DuckDuckGo HTML — pagination otomatis."""
    articles: List[Dict] = []
    label = "Dork" if is_dork else "Search"
    print(Fore.CYAN + f"   🔍 DuckDuckGo {label}: {query[:80]}... (auto pagination → max {max_results})")
    s_offset = ""
    page_num = 0
    try:
        while len(articles) < max_results and page_num < MAX_AUTO_PAGES:
            data: Dict[str, str] = {"q": query, "b": "", "kl": "wt-wt"}
            if s_offset:
                data["s"] = s_offset
            print(Fore.CYAN + f"      📄 Auto hal {page_num + 1}: s={s_offset or '0'} ({len(articles)}/{max_results})")
            resp = requests.post(
                "https://html.duckduckgo.com/html/",
                data=data,
                headers={**HTML_HEADERS, "Referer": "https://html.duckduckgo.com/"},
                timeout=25,
            )
            resp.raise_for_status()
            html = resp.text
            before = len(articles)
            for m in re.finditer(
                r'<a rel="nofollow" class="result__a" href="([^"]+)"[^>]*>(.*?)</a>',
                html, re.S | re.I,
            ):
                link, title_raw = m.group(1), m.group(2)
                snippet = ""
                snip_m = re.search(
                    r'class="result__snippet"[^>]*>(.*?)</',
                    html[m.end():m.end() + 600], re.S | re.I,
                )
                if snip_m:
                    snippet = snip_m.group(1)
                item = _search_result_article(title_raw, link, snippet, query, "duckduckgo", is_dork)
                if item:
                    articles.append(item)
                if len(articles) >= max_results:
                    break
            if len(articles) == before:
                print(Fore.YELLOW + f"      ⏹ Halaman kosong — stop pagination")
                break
            nxt_vals = re.findall(r'name="s"\s+value="(\d+)"', html)
            nxt_val = nxt_vals[-1] if nxt_vals else None
            if not nxt_val or nxt_val == s_offset:
                break
            s_offset = nxt_val
            page_num += 1
            time.sleep(random.uniform(0.8, 1.5))
    except Exception as e:
        print(Fore.RED + f"   ❌ DuckDuckGo {label} error: {e}")
    print(Fore.GREEN + f"   ✅ DuckDuckGo {label}: {len(articles)} hasil")
    return articles


# Alias backward-compat
fetch_dork_via_bing = fetch_via_bing
fetch_dork_via_duckduckgo = lambda q, n=50: fetch_via_duckduckgo(q, n, is_dork=True)


def _fetch_google_search(
    query: str, max_results: int, is_dork: bool = True,
) -> List[Dict]:
    """Google via Chrome — dork atau keyword biasa (selalu Playwright)."""
    articles = fetch_google_via_chrome(query, max_results, is_dork=is_dork)
    mode = "dork" if is_dork else "web"
    for a in articles:
        a["source_type"] = f"{mode}_google"
        a["search_engine"] = "google"
        a["search_mode"] = mode
    return articles


_fetch_google_dork = lambda q, n: _fetch_google_search(q, n, is_dork=True)


def fetch_multi_engine(
    dork_query: str,
    regular_query: str,
    max_results: int = 100,
    engines: Optional[List[str]] = None,
    dork_engines: Optional[List[str]] = None,
    include_wayback: bool = True,
    chrome_dork: Optional[bool] = None,
    chrome_keyword: Optional[bool] = None,
) -> List[Dict]:
    """
    Dua sistem Google Chrome (Playwright) — paralel, profil terpisah:
      1. chrome_dork   → site:platform + keyword  (Playwright)
      2. chrome_web    → keyword saja, tanpa site: (Playwright)

    Bing/DDG hanya keyword biasa (requests HTML).
    """
    engines = engines or DEFAULT_SEARCH_ENGINES
    engines = [e.lower() for e in engines if e.lower() in VALID_SEARCH_ENGINES]
    if not engines:
        engines = ["google"]

    google_on = "google" in engines
    has_site_dork = bool(dork_query.strip()) and "site:" in dork_query
    has_keywords = bool(regular_query.strip())

    # Default: dork aktif kalau ada site:, keyword aktif kalau ada keyword
    run_dork = chrome_dork if chrome_dork is not None else (
        google_on and has_site_dork and (
            not dork_engines or "google" in {e.lower() for e in dork_engines}
        )
    )
    run_keyword = chrome_keyword if chrome_keyword is not None else (google_on and has_keywords)

    tasks: List[Tuple[str, str, bool, str]] = []

    if run_keyword:
        tasks.append(("google", regular_query.strip(), False, "chrome_keyword"))

    if run_dork:
        tasks.append(("google", dork_query.strip(), True, "chrome_dork"))

    for eng in ("bing", "duckduckgo"):
        if eng in engines and has_keywords:
            tasks.append((eng, regular_query.strip(), False, eng))

    if not tasks:
        return []

    max_per = max(max_results // len(tasks), 10)
    all_results: List[Dict] = []

    def _run_task(eng: str, q: str, is_dork: bool) -> List[Dict]:
        if eng == "google":
            return _fetch_google_search(q, max_per, is_dork)
        if eng == "bing":
            return fetch_via_bing(q, max_per, is_dork)
        return fetch_via_duckduckgo(q, max_per, is_dork)

    print(Fore.CYAN + f"   🌐 Chrome: dork={'ON' if run_dork else 'off'} | keyword={'ON' if run_keyword else 'off'} | auto pagination")
    for eng, q, is_dork, key in tasks:
        mode = "dork" if is_dork else "keyword"
        print(Fore.CYAN + f"      · {key}: {mode} → {q[:70]}...")

    with ThreadPoolExecutor(max_workers=min(len(tasks), 4)) as ex:
        futs = {
            ex.submit(_run_task, eng, q, is_dork): key
            for eng, q, is_dork, key in tasks
        }
        for fut in as_completed(futs):
            key = futs[fut]
            try:
                arts = fut.result(timeout=600) or []
                all_results.extend(arts)
            except Exception as e:
                print(Fore.RED + f"   ❌ Task {key} error: {e}")

    if include_wayback and run_dork:
        parsed = parse_dork_query(dork_query)
        if parsed["site"]:
            print(Fore.CYAN + f"   🕰️  Tambah Wayback untuk site:{parsed['site']}...")
            kw_parts = parsed["quoted"] + parsed["plain"]
            kw = " ".join(kw_parts) if kw_parts else ""
            archived = fetch_wayback_machine(
                query=kw,
                max_results=max_results // 2,
                domain_filter=parsed["site"],
            )
            all_results.extend(archived)

    seen: set = set()
    unique: List[Dict] = []
    for a in all_results:
        aid = _article_id(a.get("url", ""), a.get("title", ""))
        if aid not in seen:
            seen.add(aid)
            unique.append(a)

    return unique[:max_results]


def fetch_dork(
    dork: str,
    max_results: int = 100,
    engines: Optional[List[str]] = None,
    dork_engines: Optional[List[str]] = None,
    include_wayback: bool = True,
) -> List[Dict]:
    """Backward-compat wrapper — semua engine dork jika dork_engines tidak diisi."""
    de = dork_engines if dork_engines is not None else engines
    return fetch_multi_engine(
        dork_query=dork,
        regular_query=dork,
        max_results=max_results,
        engines=engines,
        dork_engines=de,
        include_wayback=include_wayback,
    )


# ============================================================================
# DORK BUILDER — gabung platform + keyword (semua AND)
# ============================================================================


def format_dork_term(keyword: str) -> str:
    """Quote keyword agar Google treat sebagai AND (exact/phrase)."""
    clean = (keyword or "").strip().replace('"', "")
    if not clean:
        return ""
    return f'"{clean}"'


def build_dork_query(platform: str, keywords: List[str]) -> str:
    """
    Bangun dork: site:domain "kw1" "kw2" ...
    Semua keyword di-AND (bukan OR).
    """
    domain = SITE_PLATFORMS.get(platform, "")
    if not domain:
        return ""
    parts = [f"site:{domain}"]
    for kw in keywords:
        term = format_dork_term(kw)
        if term:
            parts.append(term)
    return " ".join(parts)


def build_regular_query(keywords: List[str]) -> str:
    """Keyword biasa (quoted AND) tanpa site: — untuk search web umum."""
    terms = [format_dork_term(k) for k in keywords if k and k.strip()]
    return " ".join(terms)


# ============================================================================
# AUTO FULL TEXT EXTRACTOR — pakai newspaper3k + readability + regex
# ============================================================================

def extract_full_text(url: str, archive_url: str = "", cache_url: str = "") -> Tuple[str, str]:
    """
    Extract full text dari URL artikel.
    Return (full_text, method_used).
    Urutan: newspaper3k → readability → regex.
    Kalau URL asli gagal, coba archive/cache URL.
    """
    target_urls = [u for u in [url, archive_url, cache_url] if u]

    for target_url in target_urls:
        # ── Strategy 1: newspaper3k ──────────────────────────────────────
        try:
            import newspaper
            art = newspaper.Article(target_url, language="id")
            art.download()
            art.parse()
            if art.text and len(art.text) > 100:
                return art.text, f"newspaper3k:{target_url[:30]}"
        except Exception:
            pass

        # ── Strategy 2: requests + readability ──────────────────────────
        try:
            resp = requests.get(target_url, headers=HEADERS, timeout=15, allow_redirects=True)
            if resp.status_code == 200:
                html = resp.text

                # Wayback Machine: strip toolbar dulu
                if "web.archive.org" in target_url:
                    html = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR.*?END WAYBACK TOOLBAR -->', '', html, flags=re.S)
                    html = re.sub(r'<script[^>]*>\s*window\.__wm.*?</script>', '', html, flags=re.S)

                try:
                    from readability import Document
                    doc     = Document(html)
                    content = doc.summary(html_partial=True)
                    text    = re.sub(r"<[^>]+>", " ", content)
                    text    = re.sub(r"\s+", " ", text).strip()
                    if len(text) > 100:
                        return text, f"readability:{target_url[:30]}"
                except ImportError:
                    pass

                # ── Strategy 3: regex paragraphs ────────────────────────
                # Cari <article> atau <main> dulu
                for pattern in [
                    r'<article[^>]*>(.*?)</article>',
                    r'<main[^>]*>(.*?)</main>',
                    r'<div[^>]*class="[^"]*(?:content|article|body|text)[^"]*"[^>]*>(.*?)</div>',
                ]:
                    m = re.search(pattern, html, re.S | re.I)
                    if m:
                        block = m.group(1)
                        break
                else:
                    block = html

                paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', block, re.S)
                texts = []
                for p in paragraphs:
                    clean = re.sub(r"<[^>]+>", " ", p)
                    clean = re.sub(r"\s+", " ", clean).strip()
                    if len(clean) > 40:
                        texts.append(clean)
                if texts:
                    return "\n\n".join(texts), f"regex:{target_url[:30]}"
        except Exception:
            pass

    return "", "failed"


def batch_extract_full_text(
    articles: List[Dict],
    max_articles: int = 999999,
    delay_min: float = 0.5,
    delay_max: float = 1.5,
) -> List[Dict]:
    """
    Extract full text untuk semua artikel yang belum punya teks.
    Instagram/TikTok diproses dengan cookies via social_extractor.
    """
    to_process = [
        a for a in articles[:max_articles]
        if not (a.get("full_text") and len(a.get("full_text", "")) > 100)
    ]
    if not to_process:
        print(Fore.CYAN + "   ✅ Semua artikel sudah punya full text")
        return articles

    social_ext = None
    print(Fore.CYAN + f"\n📖 Auto extract full text: {len(to_process)} artikel...")
    success = 0
    for i, art in enumerate(to_process, 1):
        url         = art.get("url", "")
        archive_url = art.get("archive_url", "")
        cache_url   = art.get("cache_url", "")
        if not url and not archive_url and not cache_url:
            continue

        text, method = "", "failed"
        try:
            from social_extractor import is_social_url, get_social_extractor
            if is_social_url(url):
                if social_ext is None:
                    social_ext = get_social_extractor()
                text, method, meta = social_ext.extract(url)
                if meta.get("author") and not art.get("author"):
                    art["author"] = meta["author"]
                if meta.get("title") and (not art.get("title") or len(art.get("title", "")) < 5):
                    art["title"] = meta["title"]
        except ImportError:
            pass

        if not text:
            text, method = extract_full_text(url, archive_url, cache_url)

        if text:
            art["full_text"]      = text
            art["full_text_len"]  = len(text)
            art["extract_method"] = method
            success += 1
            if i % 10 == 0 or i == len(to_process):
                print(Fore.CYAN + f"   📖 {i}/{len(to_process)} — berhasil: {success}")
        time.sleep(random.uniform(delay_min, delay_max))

    print(Fore.GREEN + f"   ✅ Full text extracted: {success}/{len(to_process)}")
    return articles


# ============================================================================
# MAIN SCRAPER CLASS
# ============================================================================

class NewsScraperV2:
    """
    News Scraper V2 — search by keyword / issue / dork.

    Cara pakai:
        scraper = NewsScraperV2()
        result  = scraper.search_keyword("kenaikan harga BBM")
        result  = scraper.search_issue("pemilu")
        result  = scraper.search_dork('site:instagram.com "@91lived" "bola"')
    """

    def __init__(
        self,
        use_playwright: bool  = False,
        fetch_full_text: bool = True,   # DEFAULT TRUE — semua artikel di-extract full text
    ):
        self.use_playwright  = use_playwright
        self.fetch_full_text = fetch_full_text
        self._playwright_scraper: Optional[GoogleNewsPlaywright] = None

    def __enter__(self): return self
    def __exit__(self, *_): self.close()

    def close(self):
        if self._playwright_scraper:
            self._playwright_scraper.close()
        try:
            from social_extractor import close_social_extractor
            close_social_extractor()
        except ImportError:
            pass

    def _get_playwright(self) -> GoogleNewsPlaywright:
        if not self._playwright_scraper:
            self._playwright_scraper = GoogleNewsPlaywright()
        return self._playwright_scraper

    @staticmethod
    def _expand_issue(issue: str) -> List[str]:
        issue = issue.strip()
        expansions = [issue, f"{issue} terbaru", f"{issue} hari ini", f"berita {issue}", f"{issue} update"]
        issue_lower = issue.lower()
        if any(w in issue_lower for w in ["harga", "ekonomi", "bbm", "inflasi"]):
            expansions += [f"{issue} dampak", f"{issue} solusi"]
        elif any(w in issue_lower for w in ["pemilu", "pilkada", "politik", "presiden"]):
            expansions += [f"{issue} hasil", f"{issue} quick count"]
        elif any(w in issue_lower for w in ["bencana", "gempa", "banjir", "tsunami"]):
            expansions += [f"{issue} korban", f"{issue} penanganan"]
        elif any(w in issue_lower for w in ["covid", "virus", "penyakit", "wabah"]):
            expansions += [f"{issue} kasus", f"{issue} vaksin"]
        return list(dict.fromkeys(expansions))

    def _fetch_all_sources(self, query: str, max_per_source: int = 100) -> Dict[str, List[Dict]]:
        results_map = {}
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {}
            futures["google_rss"] = executor.submit(fetch_google_news_rss, query, DEFAULT_LANG, DEFAULT_REGION, max_per_source)
            futures["bing"]       = executor.submit(fetch_bing_news, query, DEFAULT_LANG, DEFAULT_REGION, max_per_source)
            if NEWSAPI_KEY:
                futures["newsapi"]   = executor.submit(fetch_newsapi, query, DEFAULT_LANG, max_per_source, NEWSAPI_KEY)
            if GNEWS_KEY:
                futures["gnews_api"] = executor.submit(fetch_gnews_api, query, DEFAULT_LANG, DEFAULT_REGION, max_per_source, GNEWS_KEY)
            if self.use_playwright:
                futures["playwright"] = executor.submit(self._get_playwright().scrape_topic, query, max_per_source)
            # Selalu tambah Wayback untuk keyword biasa
            futures["wayback"] = executor.submit(fetch_wayback_machine, query, max_per_source // 2)
            for name, fut in futures.items():
                try:
                    results_map[name] = fut.result(timeout=60)
                except Exception as e:
                    print(Fore.YELLOW + f"   ⚠️  {name} error: {e}")
                    results_map[name] = []
        return results_map

    def _merge_and_dedup(self, results_map: Dict[str, List[Dict]], query: str) -> List[Dict]:
        seen      = set()
        all_arts  = []
        rank      = 1
        priority  = ["google_rss", "newsapi", "gnews_api", "bing", "playwright", "wayback", "dork"]
        for src in priority:
            for raw in results_map.get(src, []):
                norm  = _normalize_article(raw, src, query, rank)
                aid   = norm["article_id"]
                if aid in seen:
                    continue
                seen.add(aid)
                all_arts.append(norm)
                rank += 1
        all_arts.sort(key=lambda x: x["publish_ts"] if x["publish_ts"] > 0 else -1, reverse=True)
        for i, a in enumerate(all_arts, 1):
            a["rank"] = i
        return all_arts

    # ── PUBLIC: search_keyword ────────────────────────────────────────────
    def search_keyword(self, keyword: str, max_articles: int = 200, fetch_full_text: Optional[bool] = None) -> Dict:
        fetch_ft = self.fetch_full_text if fetch_full_text is None else fetch_full_text
        result: Dict = {
            "mode": "keyword", "query": keyword,
            "scraped_at": datetime.now().isoformat(),
            "total_fetched": 0, "sources_used": [],
            "articles": [], "success": False, "error": None,
        }
        kw = keyword.strip()
        if not kw:
            result["error"] = "Keyword kosong"
            return result
        print(Fore.CYAN + "\n" + "="*70)
        print(Fore.CYAN + f"🔎 SEARCH KEYWORD: '{kw}'  (max={max_articles})")
        print(Fore.CYAN + "="*70)
        try:
            raw_map  = self._fetch_all_sources(kw, min(max_articles, 100))
            articles = self._merge_and_dedup(raw_map, kw)[:max_articles]
            if fetch_ft:
                articles = batch_extract_full_text(articles)
            result.update({
                "total_fetched": len(articles),
                "sources_used":  [s for s, r in raw_map.items() if r],
                "articles":      articles,
                "success":       True,
            })
            print(Fore.GREEN + f"\n✅ '{kw}': {len(articles)} artikel unik")
        except Exception as e:
            traceback.print_exc()
            result["error"] = str(e)
        return result

    # ── PUBLIC: search_issue ──────────────────────────────────────────────
    def search_issue(self, issue: str, max_articles: int = 300, fetch_full_text: Optional[bool] = None) -> Dict:
        fetch_ft = self.fetch_full_text if fetch_full_text is None else fetch_full_text
        result: Dict = {
            "mode": "issue", "query": issue, "sub_queries": [],
            "scraped_at": datetime.now().isoformat(),
            "total_fetched": 0, "sources_used": [],
            "articles": [], "success": False, "error": None,
        }
        iss = issue.strip()
        if not iss:
            result["error"] = "Issue kosong"
            return result
        print(Fore.CYAN + "\n" + "="*70)
        print(Fore.CYAN + f"📰 SEARCH ISSUE: '{iss}'  (max={max_articles})")
        print(Fore.CYAN + "="*70)
        try:
            sub_queries = self._expand_issue(iss)
            result["sub_queries"] = sub_queries
            seen        = set()
            all_arts    = []
            all_sources = set()
            max_per_sub = max(50, max_articles // len(sub_queries))
            for idx, sq in enumerate(sub_queries, 1):
                if len(all_arts) >= max_articles:
                    break
                raw_map  = self._fetch_all_sources(sq, max_per_sub)
                sub_arts = self._merge_and_dedup(raw_map, sq)
                all_sources.update(s for s, r in raw_map.items() if r)
                added = 0
                for a in sub_arts:
                    aid = a["article_id"]
                    if aid in seen: continue
                    seen.add(aid)
                    a["sub_query"] = sq
                    all_arts.append(a)
                    added += 1
                    if len(all_arts) >= max_articles: break
                print(Fore.CYAN + f"   [{idx}] +{added} artikel (total: {len(all_arts)})")
                if idx < len(sub_queries):
                    time.sleep(random.uniform(1.5, 3.0))
            all_arts.sort(key=lambda x: x["publish_ts"] if x["publish_ts"] > 0 else -1, reverse=True)
            for i, a in enumerate(all_arts, 1):
                a["rank"] = i
            if fetch_ft:
                all_arts = batch_extract_full_text(all_arts)
            result.update({
                "total_fetched": len(all_arts),
                "sources_used":  list(all_sources),
                "articles":      all_arts,
                "success":       True,
            })
            print(Fore.GREEN + f"\n✅ Issue '{iss}': {len(all_arts)} artikel unik")
        except Exception as e:
            traceback.print_exc()
            result["error"] = str(e)
        return result

    # ── PUBLIC: search_dork ───────────────────────────────────────────────
    def search_dork(
        self,
        dork: str,
        max_articles: int   = 100,
        fetch_full_text: Optional[bool] = None,
        include_wayback: bool = True,
        search_engines: Optional[List[str]] = None,
        dork_engines: Optional[List[str]] = None,
    ) -> Dict:
        """
        Search menggunakan Google dork query.
        Support: site:, "quoted", @username, inurl:, intitle:, intext:, dll.

        Contoh:
          'site:instagram.com "@91lived" "bola"'
          'site:detik.com "korupsi" "pejabat" 2024'
          '"banjir" "Jakarta" site:kompas.com'
          'inurl:instagram.com/p/ "@username"'
        """
        fetch_ft = self.fetch_full_text if fetch_full_text is None else fetch_full_text
        result: Dict = {
            "mode":          "dork",
            "query":         dork,
            "dork_parsed":   parse_dork_query(dork),
            "scraped_at":    datetime.now().isoformat(),
            "total_fetched": 0,
            "sources_used":  [],
            "articles":      [],
            "success":       False,
            "error":         None,
        }
        d = dork.strip()
        if not d:
            result["error"] = "Dork query kosong"
            return result
        print(Fore.CYAN + "\n" + "="*70)
        print(Fore.CYAN + f"🎯 GOOGLE DORK: '{d}'")
        print(Fore.CYAN + f"   Parsed: {result['dork_parsed']}")
        print(Fore.CYAN + "="*70)
        try:
            engines = search_engines or DEFAULT_SEARCH_ENGINES
            de = dork_engines if dork_engines is not None else engines
            raw_articles = fetch_dork(
                d, max_articles,
                engines=engines,
                dork_engines=de,
                include_wayback=include_wayback,
            )
            sources_used = list(dict.fromkeys(
                a.get("source_type", "dork")
                for a in raw_articles
                if a.get("source_type")
            ))
            if not sources_used:
                sources_used = [f"dork_{e}" for e in engines if e in VALID_SEARCH_ENGINES]
            parsed = result["dork_parsed"]
            if include_wayback and parsed.get("site") and "wayback" not in sources_used:
                sources_used.append("wayback")

            # Normalize
            normalized = []
            for i, raw in enumerate(raw_articles, 1):
                norm = _normalize_article(raw, raw.get("source_type", "dork"), d, i)
                normalized.append(norm)

            if fetch_ft:
                normalized = batch_extract_full_text(normalized)
            # Tambah cache/archive enrichment untuk yang masih kosong
            if include_wayback:
                normalized = enrich_with_cache(normalized, max_enrich=min(30, len(normalized)))

            result.update({
                "total_fetched": len(normalized),
                "sources_used":  sources_used,
                "articles":      normalized,
                "success":       True,
            })
            print(Fore.GREEN + f"\n✅ Dork '{d}': {len(normalized)} hasil")
        except Exception as e:
            traceback.print_exc()
            result["error"] = str(e)
        return result

    # ── PUBLIC: search_builder ────────────────────────────────────────────
    def search_builder(
        self,
        platforms: List[str],
        keywords: List[str],
        max_articles: int = 100,
        fetch_full_text: Optional[bool] = None,
        include_wayback: bool = True,
        use_playwright: bool = False,
        search_engines: Optional[List[str]] = None,
        dork_engines: Optional[List[str]] = None,
        chrome_dork: Optional[bool] = None,
        chrome_keyword: Optional[bool] = None,
        direct_scrape: bool = False,
        direct_sites: Optional[List[str]] = None,
    ) -> Dict:
        """
        Unified search dari builder UI.
        - Keyword: unlimited, semua di-AND (quoted)
        - Platform: Chrome dork (site:) + Chrome keyword (paralel, 2 profil)
        - Bing/DDG: keyword saja
        """
        fetch_ft = self.fetch_full_text if fetch_full_text is None else fetch_full_text
        kws = [k.strip() for k in keywords if k and k.strip()]
        plats = list(dict.fromkeys(p for p in platforms if p in SITE_PLATFORMS))

        display_query = ""
        sub_queries: List[str] = []

        result: Dict = {
            "mode":          "builder",
            "query":           "",
            "sub_queries":     [],
            "scraped_at":      datetime.now().isoformat(),
            "total_fetched":   0,
            "sources_used":    [],
            "articles":        [],
            "success":         False,
            "error":           None,
        }

        if not kws and not plats:
            result["error"] = "Tambahkan minimal satu platform atau keyword"
            return result

        engines = search_engines or DEFAULT_SEARCH_ENGINES
        dork_eng = dork_engines if dork_engines is not None else (["google"] if plats else [])
        regular_q = build_regular_query(kws)

        print(Fore.CYAN + "\n" + "=" * 70)
        print(Fore.CYAN + f"🔧 SEARCH BUILDER  platforms={plats}  keywords={kws}")
        print(Fore.CYAN + f"   engines={engines}  pagination=auto (max {max_articles})")
        if regular_q:
            print(Fore.CYAN + f"   keyword_query={regular_q}")
        print(Fore.CYAN + "=" * 70)

        try:
            if plats:
                max_per = max(max_articles // len(plats), 15)
                seen: set = set()
                all_arts: List[Dict] = []
                sources_used: List[str] = []

                for plat in plats:
                    dork_q = build_dork_query(plat, kws)
                    if not dork_q:
                        continue
                    sub_queries.append(f"[chrome-dork] {dork_q}")
                    if regular_q:
                        sub_queries.append(f"[chrome-keyword] {regular_q}")
                    print(Fore.YELLOW + f"\n   → [{plat}] dork={dork_q}  keyword={regular_q or '(kosong)'}")

                    raw_articles = fetch_multi_engine(
                        dork_query=dork_q,
                        regular_query=regular_q,
                        max_results=max_per,
                        engines=engines,
                        dork_engines=dork_eng,
                        include_wayback=include_wayback,
                        chrome_dork=chrome_dork,
                        chrome_keyword=chrome_keyword,
                    )
                    for st in dict.fromkeys(
                        a.get("source_type") for a in raw_articles if a.get("source_type")
                    ):
                        if st and st not in sources_used:
                            sources_used.append(st)
                    if include_wayback and "wayback" not in sources_used:
                        parsed = parse_dork_query(dork_q)
                        if parsed.get("site"):
                            sources_used.append("wayback")

                    for raw in raw_articles:
                        st = raw.get("source_type", "web")
                        norm = _normalize_article(raw, st, raw.get("dork_query", dork_q), 0)
                        aid = norm["article_id"]
                        if aid in seen:
                            continue
                        seen.add(aid)
                        norm["sub_query"] = raw.get("dork_query", dork_q)
                        norm["platform"] = plat
                        all_arts.append(norm)

                # ── Direct Scraping — langsung ke search endpoint situs berita ──
                if direct_scrape:
                    ds_sites = (
                        [s for s in direct_sites if s in DIRECT_SUPPORTED_SITES]
                        if direct_sites
                        else [p for p in plats if p in DIRECT_SUPPORTED_SITES]
                    )
                    ds_keyword = " ".join(kws) if kws else ""
                    if ds_sites and ds_keyword:
                        print(Fore.CYAN + f"\n   \U0001F310 DIRECT SCRAPE: sites={ds_sites} keyword='{ds_keyword}'")
                        sub_queries.append(f"[direct] {ds_keyword}")
                        try:
                            ds_results = direct_scrape_sites(
                                keyword=ds_keyword,
                                sites=ds_sites,
                                max_articles_per_site=max(max_per, 30),
                                max_pages=5,
                            )
                            ds_added = 0
                            for site_key, site_arts in ds_results.items():
                                for art in site_arts:
                                    norm = _normalize_article(
                                        art,
                                        art.get("source_type", f"direct_{site_key}"),
                                        ds_keyword,
                                        0,
                                    )
                                    aid = norm["article_id"]
                                    if aid not in seen:
                                        seen.add(aid)
                                        norm["sub_query"] = f"[direct] {site_key}: {ds_keyword}"
                                        norm["platform"] = site_key
                                        all_arts.append(norm)
                                        ds_added += 1
                                src_label = f"direct_{site_key}"
                                if src_label not in sources_used:
                                    sources_used.append(src_label)
                            print(Fore.GREEN + f"   \u2705 Direct scrape: +{ds_added} artikel baru")
                        except Exception as e:
                            print(Fore.RED + f"   \u274C Direct scrape error: {e}")
                            traceback.print_exc()

                all_arts.sort(key=lambda x: x.get("publish_ts") or 0, reverse=True)
                all_arts = all_arts[:max_articles]
                for i, a in enumerate(all_arts, 1):
                    a["rank"] = i

                if fetch_ft:
                    all_arts = batch_extract_full_text(all_arts)
                if include_wayback:
                    all_arts = enrich_with_cache(all_arts, max_enrich=min(30, len(all_arts)))

                display_query = " AND ".join(sub_queries)
                result.update({
                    "query":         display_query,
                    "sub_queries":   sub_queries,
                    "total_fetched": len(all_arts),
                    "sources_used":  sources_used,
                    "articles":      all_arts,
                    "success":       True,
                })
                print(Fore.GREEN + f"\n✅ Builder: {len(all_arts)} hasil dari {len(plats)} platform")
            else:
                # Tanpa platform → web search multi-engine (keyword biasa)
                web_q = regular_q or " ".join(kws)
                sub_queries = [f"[web] {web_q}"]
                display_query = web_q
                seen: set = set()
                all_arts: List[Dict] = []
                sources_used: List[str] = []

                raw_articles = fetch_multi_engine(
                    dork_query=web_q,
                    regular_query=web_q,
                    max_results=max_articles,
                    engines=engines,
                    dork_engines=[],
                    include_wayback=False,
                    chrome_dork=False,
                    chrome_keyword=chrome_keyword,
                )
                for st in dict.fromkeys(
                    a.get("source_type") for a in raw_articles if a.get("source_type")
                ):
                    if st and st not in sources_used:
                        sources_used.append(st)
                for raw in raw_articles:
                    st = raw.get("source_type", "web")
                    norm = _normalize_article(raw, st, web_q, 0)
                    aid = norm["article_id"]
                    if aid in seen:
                        continue
                    seen.add(aid)
                    norm["sub_query"] = web_q
                    all_arts.append(norm)

                all_arts.sort(key=lambda x: x.get("publish_ts") or 0, reverse=True)
                all_arts = all_arts[:max_articles]
                for i, a in enumerate(all_arts, 1):
                    a["rank"] = i

                if fetch_ft:
                    all_arts = batch_extract_full_text(all_arts)

                result.update({
                    "query":         display_query,
                    "sub_queries":   sub_queries,
                    "total_fetched": len(all_arts),
                    "sources_used":  sources_used,
                    "articles":      all_arts,
                    "success":       len(all_arts) > 0,
                })
                print(Fore.GREEN + f"\n✅ Builder web search: {len(all_arts)} hasil")

        except Exception as e:
            traceback.print_exc()
            result["error"] = str(e)

        return result

    # ── PUBLIC: get_trending ──────────────────────────────────────────────
    def get_trending(
        self,
        region: str = DEFAULT_REGION,
        topics: Optional[List[str]] = None,
        include_perspectives: bool = True,
        max_articles: int = 300,
    ) -> Dict:
        from ai_summarizer import summarize_trending, is_ai_available

        result: Dict = {
            "mode": "trending", "region": region,
            "scraped_at": datetime.now().isoformat(),
            "total_fetched": 0, "articles": [],
            "sources_used": [], "success": False, "error": None,
            "ai_summary": None,
        }
        print(Fore.CYAN + f"\n[TRENDING] region={region} topics={topics} perspectives={include_perspectives}")
        try:
            all_raw: List[Dict] = []
            sources_used: List[str] = []

            # ── Source 1: Google News RSS (selalu jalan) ──
            try:
                rss_raw = fetch_google_news_rss_trending(region)
                if rss_raw:
                    all_raw.extend(rss_raw)
                    sources_used.append("google_rss_trending")
                    print(Fore.GREEN + f"   RSS: {len(rss_raw)} artikel")
            except Exception as e:
                print(Fore.YELLOW + f"   RSS error: {e}")

            # ── Source 2: Playwright (full Google News Topics page) ──
            try:
                pw_raw = fetch_google_news_trending_playwright(
                    topics=topics,
                    include_perspectives=include_perspectives,
                    max_articles=max_articles,
                    region=region,
                )
                if pw_raw:
                    all_raw.extend(pw_raw)
                    sources_used.append("google_news_playwright")
                    print(Fore.GREEN + f"   Playwright: {len(pw_raw)} artikel")
            except Exception as e:
                print(Fore.YELLOW + f"   Playwright error: {e}")

            # ── Normalize + dedup ──
            seen: set = set()
            articles: List[Dict] = []
            for i, a in enumerate(all_raw):
                src_type = a.get("source_type", "google_news_trending")
                norm = _normalize_article(a, src_type, "trending", i + 1)
                aid = norm["article_id"]
                if aid not in seen:
                    seen.add(aid)
                    if a.get("topic"):
                        norm["topic"] = a["topic"]
                    articles.append(norm)

            articles = articles[:max_articles]

            if self.fetch_full_text:
                articles = batch_extract_full_text(articles)

            result.update({
                "total_fetched": len(articles),
                "articles": articles,
                "sources_used": sources_used,
                "success": True,
            })
            print(Fore.GREEN + f"[TRENDING] Total: {len(articles)} artikel unik")

            # ── AI Summary ──
            if is_ai_available() and articles:
                try:
                    ai_result = summarize_trending(
                        articles=articles,
                        region=region,
                        topics_scraped=topics,
                    )
                    result["ai_summary"] = ai_result
                    print(Fore.GREEN + f"[AI] Summary generated ({ai_result.get('articles_analyzed', 0)} articles analyzed)")
                except Exception as e:
                    print(Fore.YELLOW + f"[AI] Summary error: {e}")
                    traceback.print_exc()

        except Exception as e:
            result["error"] = str(e)
            traceback.print_exc()
        return result

    def save(self, data: Dict, filename: str) -> str:
        fp = os.path.join(OUTPUT_DIR, filename)
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        print(Fore.GREEN + f"\n💾 Tersimpan: {fp}")
        return fp

    def run(self):
        print(Fore.CYAN + "\n" + "="*70)
        print(Fore.CYAN + "  NEWS SCRAPER V2 — Keyword / Issue / Dork / Archive")
        print(Fore.CYAN + "="*70)
        while True:
            print(Fore.CYAN + "\n📋 MENU")
            print("  1. Search by Keyword")
            print("  2. Search by Issue (expand otomatis)")
            print("  3. Google Dork (site:, \"quoted\", @username, dll)")
            print("  4. Trending News")
            print("  5. Exit")
            choice = input(Fore.WHITE + "\nPilih [1-5]: ").strip()
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            if choice == "1":
                kw = input("\n🔑 Keyword: ").strip()
                if not kw: continue
                mx = int(input("Max artikel [200]: ").strip() or "200")
                result = self.search_keyword(kw, mx)
                self.save(result, f"news_keyword_{ts}.json")
            elif choice == "2":
                iss = input("\n📰 Issue/Topik: ").strip()
                if not iss: continue
                mx = int(input("Max artikel [300]: ").strip() or "300")
                result = self.search_issue(iss, mx)
                self.save(result, f"news_issue_{ts}.json")
            elif choice == "3":
                print(Fore.CYAN + "\nContoh dork:")
                print('  site:instagram.com "@username" "keyword"')
                print('  site:tiktok.com "@username" "keyword"')
                print('  site:detik.com "korupsi" 2024')
                print('  "nama orang" "jabatan" site:kompas.com')
                dork = input("\n🎯 Dork query: ").strip()
                if not dork: continue
                mx = int(input("Max hasil [100]: ").strip() or "100")
                result = self.search_dork(dork, mx)
                self.save(result, f"news_dork_{ts}.json")
            elif choice == "4":
                result = self.get_trending()
                self.save(result, f"news_trending_{ts}.json")
            elif choice == "5":
                print(Fore.CYAN + "\n👋 Bye!")
                break
            else:
                print(Fore.RED + "❌ Pilihan tidak valid")


# Backward compat alias
NewsScraperV1 = NewsScraperV2


if __name__ == "__main__":
    scraper = NewsScraperV2(use_playwright=False, fetch_full_text=True)
    scraper.run()