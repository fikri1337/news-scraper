"""
news_scraper.py
===============
News Scraper V1 — scraping berita by keyword / issue dari berbagai sumber.
Sekarang mendukung FULL TEXT extraction menggunakan ArticleParser.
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
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from urllib.parse import quote, urlencode
from concurrent.futures import ThreadPoolExecutor, as_completed

from dotenv import load_dotenv
from colorama import Fore, init
from playwright.sync_api import sync_playwright, Page, BrowserContext

load_dotenv()
init(autoreset=True)

# ── CONFIG ─────────────────────────────────────────────────────────────────
HEADLESS       = os.getenv("HEADLESS", "true").lower() == "true"
PROXY          = os.getenv("PROXY", "")
PROFILE_DIR    = os.getenv("NEWS_PROFILE_DIR", "chrome_profile_news")
NEWSAPI_KEY    = os.getenv("NEWSAPI_KEY", "")
GNEWS_KEY      = os.getenv("GNEWS_KEY", "")
DEFAULT_LANG   = os.getenv("NEWS_LANG", "id")
DEFAULT_REGION = os.getenv("NEWS_REGION", "ID")

CHROME_PROFILE = os.path.join(os.getcwd(), PROFILE_DIR)
OUTPUT_DIR     = "output"
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(CHROME_PROFILE, exist_ok=True)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
}

GNEWS_RSS_BASE = "https://news.google.com/rss/search"
BING_NEWS_BASE = "https://www.bing.com/news/search"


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
        "article_id":    _article_id(url, title),
        "rank":          rank,
        "title":         title,
        "url":           url,
        "summary":       summary,
        "image_url":     image_url,
        "author":        author,
        "source":        source_label,
        "source_type":   source_name,
        "publish_date":  pub_iso,
        "publish_ts":    pub_ts,
        "query":         query,
        "full_text":     raw.get("full_text", ""),
        "full_text_len": len(raw.get("full_text", "")),
        "scraped_at":    datetime.now().isoformat(),
    }


# ============================================================================
# FULL TEXT EXTRACTION (menggunakan ArticleParser)
# ============================================================================

_article_parser = None

def _get_article_parser():
    """Lazy import ArticleParser"""
    global _article_parser
    if _article_parser is None:
        try:
            from article_parser import ArticleParser
            _article_parser = ArticleParser()
            print(Fore.GREEN + "✅ ArticleParser siap untuk ekstraksi full text")
        except ImportError:
            print(Fore.YELLOW + "⚠️  article_parser.py tidak ditemukan. Full text tidak akan diambil.")
            _article_parser = False
    return _article_parser if _article_parser is not False else None

def extract_full_text_article(url: str) -> Tuple[str, str]:
    """
    Extract full text dari satu URL.
    Return (text, method_used)
    """
    parser = _get_article_parser()
    if not parser:
        return "", "no_parser"
    try:
        text, meta = parser.extract(url)
        if text and len(text) > 100:
            return text, meta.get("method", "unknown")
        return "", "failed"
    except Exception as e:
        print(Fore.YELLOW + f"   ⚠️  Full text gagal [{url[:50]}]: {e}")
        return "", "error"

def batch_extract_full_text(articles: List[Dict], max_articles: int = 50, delay: float = 1.0) -> List[Dict]:
    """
    Ekstrak full text untuk daftar artikel (maksimal max_articles).
    """
    if not articles:
        return articles
    to_process = [a for a in articles[:max_articles] if not a.get("full_text")]
    if not to_process:
        return articles
    print(Fore.CYAN + f"\n📖 Mengekstrak full text untuk {len(to_process)} artikel...")
    success = 0
    for i, art in enumerate(to_process, 1):
        url = art.get("url")
        if not url:
            continue
        text, method = extract_full_text_article(url)
        if text:
            art["full_text"] = text
            art["full_text_len"] = len(text)
            art["extract_method"] = method
            success += 1
            if i % 10 == 0:
                print(Fore.CYAN + f"   [{i}/{len(to_process)}] {success} berhasil")
        time.sleep(random.uniform(delay*0.5, delay*1.5))
    print(Fore.GREEN + f"   ✅ Full text: {success}/{len(to_process)} artikel berhasil")
    return articles


# ============================================================================
# SOURCE 1: Google News RSS
# ============================================================================

def fetch_google_news_rss(query: str, lang: str = DEFAULT_LANG, region: str = DEFAULT_REGION, max_results: int = 100) -> List[Dict]:
    print(Fore.CYAN + f"\n📡 [Google RSS] '{query}' lang={lang}...")
    params = {"q": query, "hl": f"{lang}-{region}", "gl": region, "ceid": f"{region}:{lang}"}
    url = f"{GNEWS_RSS_BASE}?{urlencode(params)}"
    articles = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.content)
        items = root.findall(".//item")
        for i, item in enumerate(items[:max_results], 1):
            title   = item.findtext("title", "")
            link    = item.findtext("link", "")
            pub_raw = item.findtext("pubDate", "")
            desc    = item.findtext("description", "")
            source_el = item.find("source")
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
    url = f"https://news.google.com/rss?hl={lang}-{region}&gl={region}&ceid={region}:{lang}"
    print(Fore.CYAN + f"\n📡 [Google RSS Trending] region={region}...")
    articles = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.content)
        items = root.findall(".//item")
        for i, item in enumerate(items[:50], 1):
            title   = item.findtext("title", "")
            link    = item.findtext("link", "")
            pub_raw = item.findtext("pubDate", "")
            desc    = item.findtext("description", "")
            source_el = item.find("source")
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

def fetch_bing_news(query: str, lang: str = DEFAULT_LANG, region: str = DEFAULT_REGION, max_results: int = 50) -> List[Dict]:
    print(Fore.CYAN + f"\n📡 [Bing News] '{query}'...")
    mkt = f"{lang}-{region}"
    params = {"q": query, "setlang": lang, "setmkt": mkt, "count": max_results, "first": 1}
    url = f"{BING_NEWS_BASE}?{urlencode(params)}"
    articles = []
    try:
        resp = requests.get(url, headers={**HEADERS, "Referer": "https://www.bing.com/"}, timeout=20)
        if resp.status_code != 200:
            return []
        html = resp.text
        titles = re.findall(r'<a[^>]+class="title[^"]*"[^>]*>(.*?)</a>', html, re.S)
        urls   = re.findall(r'<a[^>]+class="title[^"]*"\s+href="([^"]+)"', html)
        descs  = re.findall(r'class="snippet[^"]*"[^>]*>(.*?)</(?:p|div|span)>', html, re.S)
        sources = re.findall(r'class="source[^"]*"[^>]*>(.*?)</(?:span|div|a)>', html, re.S)
        dates   = re.findall(r'datetime="([^"]+)"', html)
        for i in range(min(len(titles), len(urls), max_results)):
            title = _clean_text(titles[i]) if i < len(titles) else ""
            u     = urls[i] if i < len(urls) else ""
            if not title or not u or any(x in u for x in ["bing.com", "javascript:", "#"]):
                continue
            articles.append({
                "title": title, "url": u,
                "description": _clean_text(descs[i])[:500] if i < len(descs) else "",
                "source": _clean_text(sources[i]) if i < len(sources) else "Bing",
                "publishedAt": dates[i] if i < len(dates) else "",
            })
        seen = set()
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
    url = "https://newsapi.org/v2/everything"
    params = {"q": query, "language": lang, "sortBy": "publishedAt", "pageSize": min(max_results, 100), "apiKey": api_key}
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return []
        data = resp.json()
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
    url = "https://gnews.io/api/v4/search"
    params = {"q": query, "lang": lang, "country": region.lower(), "max": min(max_results, 100), "sortby": "publishedAt", "apikey": api_key}
    try:
        resp = requests.get(url, params=params, timeout=20)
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
        self.context = None
        self.page = None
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
        args = ["--disable-blink-features=AutomationControlled", "--disable-notifications", "--no-sandbox"]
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
        print(Fore.CYAN + "\n🌐 Membuka browser untuk Google News...")
        self.context = self._build_context()
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        def block_heavy(route):
            if route.request.resource_type in ("image", "media", "font"):
                route.abort()
            else:
                route.continue_()
        self.page.route("**/*", block_heavy)
        print(Fore.GREEN + "✅ Browser siap")
    def close(self):
        try:
            if self.context:
                self.context.close()
            if self.playwright:
                self.playwright.stop()
        except Exception:
            pass
    def scrape_topic(self, query: str, max_articles: int = 80) -> List[Dict]:
        self.initialize()
        lang = DEFAULT_LANG
        region = DEFAULT_REGION
        url = f"https://news.google.com/search?q={quote(query)}&hl={lang}-{region}&gl={region}&ceid={region}:{lang}"
        print(Fore.YELLOW + f"\n🌍 Buka Google News: {url[:80]}...")
        self.page.goto(url)
        time.sleep(4)
        articles_raw = []
        last_count = 0
        for scroll in range(5):
            try:
                items = self.page.evaluate("""() => {
                    const results = [];
                    const cards = document.querySelectorAll('article');
                    for (const card of cards) {
                        try {
                            const titleEl = card.querySelector('[class*="title"], h3, h4');
                            const linkEl  = card.querySelector('a[href]');
                            const srcEl   = card.querySelector('[class*="source"], [class*="publisher"]');
                            const timeEl  = card.querySelector('time');
                            const imgEl   = card.querySelector('img[src]');
                            let title = titleEl ? titleEl.textContent.trim() : '';
                            let link = linkEl ? linkEl.getAttribute('href') : '';
                            if (link && link.startsWith('./')) link = 'https://news.google.com/' + link.slice(2);
                            if (title && link) {
                                results.push({
                                    title, link,
                                    source: srcEl ? srcEl.textContent.trim() : '',
                                    publishedAt: timeEl ? (timeEl.getAttribute('datetime') || timeEl.textContent.trim()) : '',
                                    image: imgEl ? imgEl.getAttribute('src') : ''
                                });
                            }
                        } catch(e) {}
                    }
                    return results;
                }""")
                if items:
                    articles_raw = items
            except Exception:
                pass
            new_count = len(articles_raw)
            if new_count >= max_articles:
                break
            if scroll > 1 and new_count == last_count:
                break
            last_count = new_count
            self.page.keyboard.press("End")
            time.sleep(random.uniform(1.5, 2.5))
        parsed = []
        for a in articles_raw[:max_articles]:
            title = _clean_text(a.get("title", ""))
            url_  = a.get("link", "")
            if not title or not url_:
                continue
            parsed.append({
                "title": title, "url": url_, "description": "",
                "source": a.get("source", "Google News"), "publishedAt": a.get("publishedAt", ""),
                "image": a.get("image", ""),
            })
        print(Fore.GREEN + f"   ✅ Playwright: {len(parsed)} artikel")
        return parsed


# ============================================================================
# MAIN SCRAPER CLASS (DENGAN FULL TEXT)
# ============================================================================

class NewsScraperV1:
    def __init__(self, use_playwright: bool = False, fetch_full_text: bool = True):
        """
        fetch_full_text default True: akan mengambil isi penuh artikel.
        """
        self.use_playwright = use_playwright
        self.fetch_full_text = fetch_full_text
        self._playwright_scraper = None

    def __enter__(self): return self
    def __exit__(self, *_): self.close()
    def close(self):
        if self._playwright_scraper:
            self._playwright_scraper.close()

    def _get_playwright(self) -> GoogleNewsPlaywright:
        if not self._playwright_scraper:
            self._playwright_scraper = GoogleNewsPlaywright()
        return self._playwright_scraper

    def _expand_issue(self, issue: str) -> List[str]:
        issue = issue.strip()
        expansions = [issue, f"{issue} terbaru", f"{issue} hari ini", f"berita {issue}", f"{issue} update"]
        issue_lower = issue.lower()
        if any(w in issue_lower for w in ["harga", "ekonomi", "bbm", "inflasi"]):
            expansions += [f"{issue} dampak", f"{issue} solusi"]
        elif any(w in issue_lower for w in ["pemilu", "pilkada", "politik", "presiden"]):
            expansions += [f"{issue} hasil", f"{issue} quick count"]
        elif any(w in issue_lower for w in ["bencana", "gempa", "banjir", "tsunami"]):
            expansions += [f"{issue} korban", f"{issue} penanganan"]
        elif any(w in issue_lower for w in ["covid", "virus", "penyakit"]):
            expansions += [f"{issue} kasus", f"{issue} vaksin"]
        return list(dict.fromkeys(expansions))

    def _fetch_all_sources(self, query: str, max_per_source: int = 100) -> Dict[str, List[Dict]]:
        results = {}
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {}
            futures["google_rss"] = executor.submit(fetch_google_news_rss, query, DEFAULT_LANG, DEFAULT_REGION, max_per_source)
            futures["bing"] = executor.submit(fetch_bing_news, query, DEFAULT_LANG, DEFAULT_REGION, max_per_source)
            if NEWSAPI_KEY:
                futures["newsapi"] = executor.submit(fetch_newsapi, query, DEFAULT_LANG, max_per_source, NEWSAPI_KEY)
            if GNEWS_KEY:
                futures["gnews_api"] = executor.submit(fetch_gnews_api, query, DEFAULT_LANG, DEFAULT_REGION, max_per_source, GNEWS_KEY)
            if self.use_playwright:
                futures["playwright"] = executor.submit(self._get_playwright().scrape_topic, query, max_per_source)
            for name, fut in futures.items():
                try:
                    results[name] = fut.result(timeout=60)
                except Exception as e:
                    print(Fore.YELLOW + f"   ⚠️ {name} error: {e}")
                    results[name] = []
        return results

    def _merge_and_dedup(self, results_map: Dict[str, List[Dict]], query: str) -> List[Dict]:
        seen = set()
        all_arts = []
        rank = 1
        priority = ["google_rss", "newsapi", "gnews_api", "bing", "playwright"]
        for src in priority:
            for raw in results_map.get(src, []):
                norm = _normalize_article(raw, src, query, rank)
                aid = norm["article_id"]
                if aid in seen:
                    continue
                seen.add(aid)
                all_arts.append(norm)
                rank += 1
        all_arts.sort(key=lambda x: x["publish_ts"] if x["publish_ts"] > 0 else -1, reverse=True)
        for i, a in enumerate(all_arts, 1):
            a["rank"] = i
        return all_arts

    def search_keyword(self, keyword: str, max_articles: int = 200, fetch_full_text: Optional[bool] = None) -> Dict:
        fetch_ft = self.fetch_full_text if fetch_full_text is None else fetch_full_text
        result = {
            "mode": "keyword", "query": keyword, "scraped_at": datetime.now().isoformat(),
            "total_fetched": 0, "sources_used": [], "articles": [], "success": False, "error": None
        }
        kw = keyword.strip()
        if not kw:
            result["error"] = "Keyword kosong"
            return result
        print(Fore.CYAN + "\n" + "="*70)
        print(Fore.CYAN + f"🔎 SEARCH KEYWORD: '{kw}'  (max={max_articles})")
        print(Fore.CYAN + "="*70)
        try:
            max_per = min(max_articles, 100)
            raw_map = self._fetch_all_sources(kw, max_per)
            articles = self._merge_and_dedup(raw_map, kw)[:max_articles]
            if fetch_ft:
                articles = batch_extract_full_text(articles, max_articles=max_articles)
            result.update({
                "total_fetched": len(articles), "sources_used": [s for s, r in raw_map.items() if r],
                "articles": articles, "success": True
            })
            print(Fore.GREEN + f"\n✅ '{kw}': {len(articles)} artikel unik")
            if fetch_ft:
                with_full = sum(1 for a in articles if a.get("full_text"))
                print(Fore.CYAN + f"   📖 Full text berhasil: {with_full}/{len(articles)}")
        except Exception as e:
            traceback.print_exc()
            result["error"] = str(e)
        return result

    def search_issue(self, issue: str, max_articles: int = 300, fetch_full_text: Optional[bool] = None) -> Dict:
        fetch_ft = self.fetch_full_text if fetch_full_text is None else fetch_full_text
        result = {
            "mode": "issue", "query": issue, "sub_queries": [], "scraped_at": datetime.now().isoformat(),
            "total_fetched": 0, "sources_used": [], "articles": [], "success": False, "error": None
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
            seen = set()
            all_arts = []
            all_sources = set()
            max_per_sub = max(50, max_articles // len(sub_queries))
            for idx, sq in enumerate(sub_queries, 1):
                if len(all_arts) >= max_articles:
                    break
                raw_map = self._fetch_all_sources(sq, max_per_sub)
                all_sources.update(s for s, r in raw_map.items() if r)
                sub_arts = self._merge_and_dedup(raw_map, sq)
                added = 0
                for a in sub_arts:
                    aid = a["article_id"]
                    if aid in seen:
                        continue
                    seen.add(aid)
                    a["sub_query"] = sq
                    all_arts.append(a)
                    added += 1
                    if len(all_arts) >= max_articles:
                        break
                print(Fore.CYAN + f"   [{idx}] +{added} artikel (total: {len(all_arts)})")
                if idx < len(sub_queries):
                    time.sleep(random.uniform(1.5, 3.0))
            all_arts.sort(key=lambda x: x["publish_ts"] if x["publish_ts"] > 0 else -1, reverse=True)
            for i, a in enumerate(all_arts, 1):
                a["rank"] = i
            if fetch_ft:
                all_arts = batch_extract_full_text(all_arts, max_articles=max_articles)
            result.update({
                "total_fetched": len(all_arts), "sources_used": list(all_sources),
                "articles": all_arts, "success": True
            })
            print(Fore.GREEN + f"\n✅ Issue '{iss}': {len(all_arts)} artikel unik")
        except Exception as e:
            traceback.print_exc()
            result["error"] = str(e)
        return result

    def get_trending(self, region: str = DEFAULT_REGION) -> Dict:
        result = {
            "mode": "trending", "region": region, "scraped_at": datetime.now().isoformat(),
            "total_fetched": 0, "articles": [], "success": False, "error": None
        }
        print(Fore.CYAN + f"\n🔥 TRENDING NEWS: region={region}")
        try:
            raw = fetch_google_news_rss_trending(region)
            articles = [_normalize_article(a, "google_rss_trending", "trending", i+1) for i, a in enumerate(raw)]
            if self.fetch_full_text:
                articles = batch_extract_full_text(articles, max_articles=len(articles))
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
        print(Fore.CYAN + "  NEWS SCRAPER V1 — Search by Keyword / Issue (Dengan Full Text)")
        print(Fore.CYAN + "="*70)
        while True:
            print(Fore.CYAN + "\n📋 MENU")
            print("  1. Search by Keyword")
            print("  2. Search by Issue (expand otomatis)")
            print("  3. Trending News")
            print("  4. Exit")
            choice = input(Fore.WHITE + "\nPilih [1-4]: ").strip()
            if choice == "1":
                kw = input("\n🔑 Keyword: ").strip()
                if not kw:
                    continue
                mx = int(input("Max artikel [200]: ").strip() or "200")
                ft_input = input("Fetch full text? [Y/n]: ").strip().lower()
                ft = ft_input != "n"  # default Y
                result = self.search_keyword(kw, mx, fetch_full_text=ft)
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                self.save(result, f"news_keyword_{ts}.json")
            elif choice == "2":
                iss = input("\n📰 Issue/Topik: ").strip()
                if not iss:
                    continue
                mx = int(input("Max artikel [300]: ").strip() or "300")
                ft_input = input("Fetch full text? [Y/n]: ").strip().lower()
                ft = ft_input != "n"
                result = self.search_issue(iss, mx, fetch_full_text=ft)
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                self.save(result, f"news_issue_{ts}.json")
            elif choice == "3":
                result = self.get_trending()
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                self.save(result, f"news_trending_{ts}.json")
            elif choice == "4":
                print(Fore.CYAN + "\n👋 Bye!")
                break
            else:
                print(Fore.RED + "❌ Pilihan tidak valid")


if __name__ == "__main__":
    scraper = NewsScraperV1(use_playwright=False, fetch_full_text=True)
    scraper.run()