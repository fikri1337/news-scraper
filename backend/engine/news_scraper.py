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
import requests
import traceback
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Dict, Optional, Tuple
from urllib.parse import quote, urlencode, urlparse, urljoin
from concurrent.futures import ThreadPoolExecutor, as_completed

from dotenv import load_dotenv
from colorama import Fore, init
from playwright.sync_api import sync_playwright, Page, BrowserContext

load_dotenv()
init(autoreset=True)

# ── CONFIG ─────────────────────────────────────────────────────────────────
HEADLESS        = os.getenv("HEADLESS", "true").lower() == "true"
PROXY           = os.getenv("PROXY", "")
PROFILE_DIR     = os.getenv("NEWS_PROFILE_DIR", "chrome_profile_news")
NEWSAPI_KEY     = os.getenv("NEWSAPI_KEY", "")
GNEWS_KEY       = os.getenv("GNEWS_KEY", "")
SERPAPI_KEY     = os.getenv("SERPAPI_KEY", "")       # https://serpapi.com (gratis 100/bulan)
DEFAULT_LANG    = os.getenv("NEWS_LANG", "id")
DEFAULT_REGION  = os.getenv("NEWS_REGION", "ID")

CHROME_PROFILE  = os.path.join(os.getcwd(), PROFILE_DIR)
OUTPUT_DIR      = "output"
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
        search_url = domain_filter.strip().lstrip("site:").strip()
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


def fetch_dork_via_playwright(dork: str, max_results: int = 50) -> List[Dict]:
    """
    Google Dorking via Playwright browser — fallback kalau tidak ada SerpAPI key.
    Lebih lambat tapi gratis dan tidak ada batasan.
    Support: site:, "quoted", @username, dan kombinasi apapun.
    """
    print(Fore.CYAN + f"\n🎯 [Playwright Dork] '{dork[:60]}'...")
    articles = []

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
            os.path.join(CHROME_PROFILE, "dork_profile"),
            headless=HEADLESS,
            args=args,
            user_agent=UA,
            locale="id-ID",
            timezone_id="Asia/Jakarta",
            viewport={"width": 1366, "height": 768},
        )
        ctx.on("page", lambda p: p.add_init_script(stealth))

        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        # Block berat tapi izinkan semua yang penting untuk Google
        def smart_block(route):
            rt  = route.request.resource_type
            url = route.request.url
            if rt in ("image", "media", "font") and "google" not in url:
                route.abort()
            else:
                route.continue_()
        page.route("**/*", smart_block)

        # Navigasi ke Google dengan dork query
        encoded = quote(dork)
        search_url = f"https://www.google.com/search?q={encoded}&num={min(max_results, 100)}&hl={DEFAULT_LANG}&gl={DEFAULT_REGION.lower()}"
        print(Fore.YELLOW + f"   🌍 {search_url[:100]}...")
        page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(random.uniform(3, 5))

        # Scroll untuk load lebih banyak
        for _ in range(3):
            page.keyboard.press("End")
            time.sleep(random.uniform(1, 2))

        # Extract hasil pencarian Google
        results = page.evaluate("""() => {
            const items = [];
            // Google Search result cards — selector yang paling stabil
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
        }""")

        seen = set()
        for r in results:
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
                "dork_query":  dork,
            })
            if len(articles) >= max_results:
                break

        # Coba ambil halaman 2 kalau masih kurang
        if len(articles) < max_results:
            try:
                next_btn = page.locator("a#pnnext, a[aria-label='Next page']")
                if next_btn.count() > 0:
                    next_btn.first.click()
                    time.sleep(random.uniform(2, 4))
                    more = page.evaluate("""() => {
                        const items = [];
                        const cards = document.querySelectorAll('div.g, div[data-hveid]');
                        for (const card of cards) {
                            try {
                                const titleEl   = card.querySelector('h3');
                                const linkEl    = card.querySelector('a[href]');
                                const snippetEl = card.querySelector('.VwiC3b, .lEBKkf');
                                const title  = titleEl ? titleEl.textContent.trim() : '';
                                const link   = linkEl  ? linkEl.getAttribute('href') : '';
                                const snippet = snippetEl ? snippetEl.textContent.trim() : '';
                                if (title && link && link.startsWith('http') && !link.includes('google.com/search'))
                                    items.push({title, link, snippet});
                            } catch(e) {}
                        }
                        return items;
                    }""")
                    for r in more:
                        u = r.get("link", "")
                        t = r.get("title", "")
                        if not u or not t: continue
                        aid = _article_id(u, t)
                        if aid in seen: continue
                        seen.add(aid)
                        articles.append({
                            "title":       _clean_text(t),
                            "url":         u,
                            "description": _clean_text(r.get("snippet", ""))[:500],
                            "source":      urlparse(u).netloc,
                            "publishedAt": "",
                            "dork_query":  dork,
                        })
                        if len(articles) >= max_results: break
            except Exception:
                pass

    except Exception as e:
        print(Fore.RED + f"   ❌ Playwright Dork error: {e}")
    finally:
        try:
            if ctx: ctx.close()
            if pw:  pw.stop()
        except Exception: pass

    print(Fore.GREEN + f"   ✅ Playwright Dork: {len(articles)} hasil")
    return articles


def fetch_dork(dork: str, max_results: int = 100) -> List[Dict]:
    """
    Smart dork fetch — pakai SerpAPI kalau ada key, fallback ke Playwright.
    Selalu juga coba Wayback Machine kalau ada site: operator.
    """
    all_results = []

    # ── SerpAPI / Playwright untuk live results ──────────────────────────
    if SERPAPI_KEY:
        all_results = fetch_dork_via_serpapi(dork, max_results, SERPAPI_KEY)
    else:
        all_results = fetch_dork_via_playwright(dork, max_results)

    # ── Wayback Machine untuk archived results ───────────────────────────
    parsed = parse_dork_query(dork)
    if parsed["site"]:
        print(Fore.CYAN + f"   🕰️  Tambah Wayback untuk site:{parsed['site']}...")
        # Build keyword dari quoted strings + plain terms
        kw_parts = parsed["quoted"] + parsed["plain"]
        kw = " ".join(kw_parts) if kw_parts else ""
        archived = fetch_wayback_machine(
            query=kw,
            max_results=max_results // 2,
            domain_filter=parsed["site"],
        )
        all_results.extend(archived)

    # Dedup
    seen    = set()
    unique  = []
    for a in all_results:
        aid = _article_id(a.get("url", ""), a.get("title", ""))
        if aid not in seen:
            seen.add(aid)
            unique.append(a)

    return unique[:max_results]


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
    Default max_articles=999999 artinya semua artikel diproses.
    """
    to_process = [
        a for a in articles[:max_articles]
        if not (a.get("full_text") and len(a.get("full_text", "")) > 100)
    ]
    if not to_process:
        print(Fore.CYAN + "   ✅ Semua artikel sudah punya full text")
        return articles

    print(Fore.CYAN + f"\n📖 Auto extract full text: {len(to_process)} artikel...")
    success = 0
    for i, art in enumerate(to_process, 1):
        url         = art.get("url", "")
        archive_url = art.get("archive_url", "")
        cache_url   = art.get("cache_url", "")
        if not url and not archive_url and not cache_url:
            continue
        text, method = extract_full_text(url, archive_url, cache_url)
        if text:
            art["full_text"]     = text
            art["full_text_len"] = len(text)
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
            raw_articles  = fetch_dork(d, max_articles)
            sources_used  = list(set(a.get("source_type", "dork") for a in raw_articles))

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

    # ── PUBLIC: get_trending ──────────────────────────────────────────────
    def get_trending(self, region: str = DEFAULT_REGION) -> Dict:
        result: Dict = {
            "mode": "trending", "region": region,
            "scraped_at": datetime.now().isoformat(),
            "total_fetched": 0, "articles": [],
            "success": False, "error": None,
        }
        print(Fore.CYAN + f"\n🔥 TRENDING NEWS: region={region}")
        try:
            raw      = fetch_google_news_rss_trending(region)
            articles = [_normalize_article(a, "google_rss_trending", "trending", i+1) for i, a in enumerate(raw)]
            if self.fetch_full_text:
                articles = batch_extract_full_text(articles)
            result.update({"total_fetched": len(articles), "articles": articles, "success": True})
            print(Fore.GREEN + f"✅ Trending: {len(articles)} artikel")
        except Exception as e:
            result["error"] = str(e)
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