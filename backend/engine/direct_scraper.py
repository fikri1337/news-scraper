"""
direct_scraper.py
=================
Direct Site Scraper — buka langsung website berita, cari di search bar,
extract artikel + handle pagination otomatis.

Situs yang didukung:
  - Kompas        (search.kompas.com — Google CSE, Playwright)
  - Tempo         (tempo.co/search — client-side, Playwright)
  - Media Indonesia (mediaindonesia.com — requests + BeautifulSoup)
  - Bisnis Indonesia (bisnis.com — requests + regex)
  - Kontan        (kontan.co.id — requests + regex)
  - Katadata      (katadata.co.id — Playwright)
  - Antara News   (antaranews.com — requests + regex)
  - Jakarta Post  (thejakartapost.com — Playwright)
"""

import os
import re
import time
import random
import hashlib
import requests
import traceback
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from urllib.parse import quote, urlencode, urlparse

from colorama import Fore

# ── Config ─────────────────────────────────────────────────────────────────
_ENGINE_ROOT  = os.path.dirname(os.path.abspath(__file__))
_BACKEND_ROOT = os.path.dirname(_ENGINE_ROOT)

HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
PROXY    = os.getenv("PROXY", "")

CHROME_PROFILE = os.path.join(_BACKEND_ROOT, os.getenv("NEWS_PROFILE_DIR", "chrome_profile_news"))
os.makedirs(CHROME_PROFILE, exist_ok=True)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36"
)
HTML_HEADERS = {
    "User-Agent":      UA,
    "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
}

MAX_PAGES_PER_SITE = 5   # max pagination per situs
DEFAULT_PER_PAGE   = 10  # jumlah artikel per halaman

# ── Helpers ────────────────────────────────────────────────────────────────

def _article_id(url: str, title: str = "") -> str:
    raw = (url or title or "").strip().lower()
    raw = re.sub(r"[?&](utm_[^&]+|ref=[^&]+)", "", raw).rstrip("/")
    return hashlib.md5(raw.encode()).hexdigest()[:12]


def _clean(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _make_article(
    title: str, url: str, summary: str, source: str,
    publish_date: str = "", query: str = "",
) -> Dict:
    return {
        "article_id":   _article_id(url, title),
        "title":        _clean(title),
        "url":          url.strip(),
        "summary":      _clean(summary)[:1000],
        "source":       source,
        "source_type":  f"direct_{source.lower().replace(' ', '_')}",
        "publish_date": publish_date,
        "publish_ts":   0,
        "query":        query,
        "author":       "",
        "image_url":    "",
        "full_text":    "",
        "full_text_len": 0,
        "scraped_at":   datetime.now().isoformat(),
    }


def _dedup(articles: List[Dict]) -> List[Dict]:
    seen = set()
    unique = []
    for a in articles:
        aid = a.get("article_id", _article_id(a.get("url", ""), a.get("title", "")))
        if aid not in seen:
            seen.add(aid)
            unique.append(a)
    return unique


# ============================================================================
# PLAYWRIGHT HELPER — shared browser context
# ============================================================================

class _BrowserManager:
    """Manages a single Playwright browser context for all direct scrapers."""

    def __init__(self):
        self._pw = None
        self._ctx = None

    def get_page(self):
        """Return a new page from the persistent browser context."""
        if not self._ctx:
            self._start()
        return self._ctx.new_page()

    def _start(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        stealth = """
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.chrome = { runtime: {} };
            delete navigator.__proto__.webdriver;
            Object.defineProperty(navigator, 'languages', {get: () => ['id-ID','id','en-US','en']});
            Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3]});
        """
        args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox", "--disable-notifications", "--mute-audio",
        ]
        if PROXY:
            args.append(f"--proxy-server={PROXY}")
        profile = os.path.join(CHROME_PROFILE, "direct_scrape")
        os.makedirs(profile, exist_ok=True)
        self._ctx = self._pw.chromium.launch_persistent_context(
            profile,
            headless=HEADLESS,
            args=args,
            user_agent=UA,
            locale="id-ID",
            timezone_id="Asia/Jakarta",
            viewport={"width": 1366, "height": 768},
        )
        self._ctx.on("page", lambda p: p.add_init_script(stealth))

    def close(self):
        try:
            if self._ctx:
                self._ctx.close()
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._pw = None
        self._ctx = None


# ============================================================================
# SITE SCRAPERS
# ============================================================================

# ── Antara News (requests — server-rendered) ──────────────────────────────

def scrape_antaranews(keyword: str, max_pages: int = MAX_PAGES_PER_SITE, max_articles: int = 50) -> List[Dict]:
    """
    Scrape antaranews.com/search?q={keyword}&page={n}
    Server-rendered, bisa pakai requests.
    """
    print(Fore.CYAN + f"\n🌐 [Direct] Antara News: '{keyword}'...")
    articles = []
    for page_num in range(1, max_pages + 1):
        if len(articles) >= max_articles:
            break
        url = f"https://www.antaranews.com/search?q={quote(keyword)}&page={page_num}"
        print(Fore.YELLOW + f"   📄 Halaman {page_num}: {url[:80]}...")
        try:
            resp = requests.get(url, headers=HTML_HEADERS, timeout=20)
            if resp.status_code != 200:
                print(Fore.YELLOW + f"   ⚠️ Status {resp.status_code}")
                break
            html = resp.text

            # Extract articles: <h2><a href="...">Title</a></h2>
            # Antara uses /berita/ or /video/ URL pattern
            pattern = r'<a\s+href="(https://www\.antaranews\.com/(?:berita|video|foto)/\d+/[^"]+)"[^>]*>\s*([^<]+?)\s*</a>'
            matches = re.findall(pattern, html, re.S)

            # Extract dates (relative like "4 menit lalu")
            date_pattern = r'(\d+\s+(?:menit|jam|hari|minggu|bulan)\s+lalu)'
            dates = re.findall(date_pattern, html)

            added = 0
            seen_urls = set(a.get("url") for a in articles)
            for i, (link, title) in enumerate(matches):
                title = _clean(title)
                if not title or len(title) < 10 or link in seen_urls:
                    continue
                seen_urls.add(link)
                date_str = dates[i] if i < len(dates) else ""
                articles.append(_make_article(title, link, "", "Antara News", date_str, keyword))
                added += 1
                if len(articles) >= max_articles:
                    break

            print(Fore.CYAN + f"      +{added} artikel")
            if added == 0:
                break
        except Exception as e:
            print(Fore.RED + f"   ❌ Antara error hal {page_num}: {e}")
            break
        time.sleep(random.uniform(1.0, 2.0))

    print(Fore.GREEN + f"   ✅ Antara News: {len(articles)} artikel")
    return _dedup(articles)


# ── Bisnis Indonesia (requests — server-rendered) ─────────────────────────

def scrape_bisnis(keyword: str, max_pages: int = MAX_PAGES_PER_SITE, max_articles: int = 50) -> List[Dict]:
    """
    Scrape bisnis.com/index?q={keyword}&per_page=10&page={n}
    """
    print(Fore.CYAN + f"\n🌐 [Direct] Bisnis Indonesia: '{keyword}'...")
    articles = []
    for page_num in range(1, max_pages + 1):
        if len(articles) >= max_articles:
            break
        url = f"https://www.bisnis.com/index?c=&q={quote(keyword)}&per_page=10&page={page_num}"
        print(Fore.YELLOW + f"   📄 Halaman {page_num}...")
        try:
            resp = requests.get(url, headers=HTML_HEADERS, timeout=20)
            if resp.status_code != 200:
                break
            html = resp.text

            # Bisnis.com article links pattern
            link_pattern = r'<a\s+href="(https://[a-z]+\.bisnis\.com/read/\d+/[^"]+)"[^>]*>\s*(?:<[^>]+>)*\s*([^<]+)'
            matches = re.findall(link_pattern, html, re.S)

            # Date pattern: DD/MM/YYYY or similar
            date_pattern = r'(\d{1,2}\s+\w+\s+\d{4}\s*\|?\s*\d{2}:\d{2}\s*WIB)'
            dates = re.findall(date_pattern, html)

            added = 0
            seen_urls = set(a.get("url") for a in articles)
            for i, (link, title) in enumerate(matches):
                title = _clean(title)
                if not title or len(title) < 10 or link in seen_urls:
                    continue
                seen_urls.add(link)
                date_str = _clean(dates[i]) if i < len(dates) else ""
                articles.append(_make_article(title, link, "", "Bisnis Indonesia", date_str, keyword))
                added += 1
                if len(articles) >= max_articles:
                    break

            print(Fore.CYAN + f"      +{added} artikel")
            if added == 0:
                break
        except Exception as e:
            print(Fore.RED + f"   ❌ Bisnis error hal {page_num}: {e}")
            break
        time.sleep(random.uniform(1.0, 2.0))

    print(Fore.GREEN + f"   ✅ Bisnis Indonesia: {len(articles)} artikel")
    return _dedup(articles)


# ── Kontan (requests — server-rendered) ───────────────────────────────────

def scrape_kontan(keyword: str, max_pages: int = MAX_PAGES_PER_SITE, max_articles: int = 50) -> List[Dict]:
    """
    Scrape kontan.co.id/search/?search={keyword}&per_page=10&page={n}
    """
    print(Fore.CYAN + f"\n🌐 [Direct] Kontan: '{keyword}'...")
    articles = []
    for page_num in range(1, max_pages + 1):
        if len(articles) >= max_articles:
            break
        url = f"https://www.kontan.co.id/search/?search={quote(keyword)}&per_page=10&page={page_num}"
        print(Fore.YELLOW + f"   📄 Halaman {page_num}...")
        try:
            resp = requests.get(url, headers=HTML_HEADERS, timeout=20)
            if resp.status_code != 200:
                break
            html = resp.text

            # Kontan article pattern
            link_pattern = r'<a\s+href="(https://[a-z]*\.?kontan\.co\.id/news/[^"]+)"[^>]*>\s*([^<]+)'
            matches = re.findall(link_pattern, html, re.S)

            added = 0
            seen_urls = set(a.get("url") for a in articles)
            for link, title in matches:
                title = _clean(title)
                if not title or len(title) < 10 or link in seen_urls:
                    continue
                seen_urls.add(link)
                articles.append(_make_article(title, link, "", "Kontan", "", keyword))
                added += 1
                if len(articles) >= max_articles:
                    break

            print(Fore.CYAN + f"      +{added} artikel")
            if added == 0:
                break
        except Exception as e:
            print(Fore.RED + f"   ❌ Kontan error hal {page_num}: {e}")
            break
        time.sleep(random.uniform(1.0, 2.0))

    print(Fore.GREEN + f"   ✅ Kontan: {len(articles)} artikel")
    return _dedup(articles)


# ── Media Indonesia (requests — server-rendered) ──────────────────────────

def scrape_mediaindonesia(keyword: str, max_pages: int = MAX_PAGES_PER_SITE, max_articles: int = 50) -> List[Dict]:
    """
    Scrape mediaindonesia.com/search?q={keyword}&page={n}
    """
    print(Fore.CYAN + f"\n🌐 [Direct] Media Indonesia: '{keyword}'...")
    articles = []
    for page_num in range(1, max_pages + 1):
        if len(articles) >= max_articles:
            break
        url = f"https://mediaindonesia.com/search?q={quote(keyword)}&page={page_num}"
        print(Fore.YELLOW + f"   📄 Halaman {page_num}...")
        try:
            resp = requests.get(url, headers=HTML_HEADERS, timeout=20)
            if resp.status_code != 200:
                break
            html = resp.text

            # Media Indonesia article pattern
            link_pattern = r'<a\s+href="(https://mediaindonesia\.com/[^"]+)"[^>]*>\s*(?:<[^>]+>)*\s*([^<]{15,})'
            matches = re.findall(link_pattern, html, re.S)

            added = 0
            seen_urls = set(a.get("url") for a in articles)
            for link, title in matches:
                title = _clean(title)
                # Filter out nav/menu links
                if not title or len(title) < 15 or link in seen_urls:
                    continue
                if any(x in link for x in ["/search", "/tag/", "/page/", "/category/"]):
                    continue
                seen_urls.add(link)
                articles.append(_make_article(title, link, "", "Media Indonesia", "", keyword))
                added += 1
                if len(articles) >= max_articles:
                    break

            print(Fore.CYAN + f"      +{added} artikel")
            if added == 0:
                break
        except Exception as e:
            print(Fore.RED + f"   ❌ Media Indonesia error hal {page_num}: {e}")
            break
        time.sleep(random.uniform(1.0, 2.0))

    print(Fore.GREEN + f"   ✅ Media Indonesia: {len(articles)} artikel")
    return _dedup(articles)


# ── Kompas (Playwright — Google Custom Search Engine) ─────────────────────

def scrape_kompas(keyword: str, browser: _BrowserManager, max_pages: int = MAX_PAGES_PER_SITE, max_articles: int = 50) -> List[Dict]:
    """
    Scrape search.kompas.com — uses Google CSE, needs Playwright.
    """
    print(Fore.CYAN + f"\n🌐 [Direct] Kompas: '{keyword}'...")
    articles = []
    page = None
    try:
        page = browser.get_page()
        page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("media", "font") else r.continue_())

        for page_num in range(1, max_pages + 1):
            if len(articles) >= max_articles:
                break
            url = f"https://search.kompas.com/search/?q={quote(keyword)}&per=10&page={page_num}"
            print(Fore.YELLOW + f"   📄 Halaman {page_num}...")
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            time.sleep(random.uniform(3.0, 5.0))  # Wait for CSE to load

            # Extract from Google CSE rendered results
            results = page.evaluate("""() => {
                const items = [];
                // Google CSE results
                const gcseResults = document.querySelectorAll('.gsc-result, .gs-result, .gsc-webResult');
                for (const el of gcseResults) {
                    const titleEl = el.querySelector('.gs-title a, a.gs-title');
                    const snippetEl = el.querySelector('.gs-snippet, .gs-bidi-start-align');
                    if (titleEl) {
                        items.push({
                            title: titleEl.textContent.trim(),
                            url: titleEl.href || '',
                            summary: snippetEl ? snippetEl.textContent.trim() : '',
                        });
                    }
                }
                // Fallback: normal article list
                if (items.length === 0) {
                    const cards = document.querySelectorAll('article, .article__list, .latest--news .article__asset');
                    for (const card of cards) {
                        const a = card.querySelector('a[href]');
                        const titleEl = card.querySelector('h3, h2, .article__title, .article__link');
                        if (a && titleEl) {
                            items.push({
                                title: titleEl.textContent.trim(),
                                url: a.href || '',
                                summary: '',
                            });
                        }
                    }
                }
                return items;
            }""")

            added = 0
            seen_urls = set(a.get("url") for a in articles)
            for r in results:
                title = _clean(r.get("title", ""))
                link = r.get("url", "")
                if not title or len(title) < 10 or not link or link in seen_urls:
                    continue
                if "google.com" in link:
                    continue
                seen_urls.add(link)
                articles.append(_make_article(title, link, r.get("summary", ""), "Kompas", "", keyword))
                added += 1
                if len(articles) >= max_articles:
                    break

            print(Fore.CYAN + f"      +{added} artikel")
            if added == 0:
                break
            time.sleep(random.uniform(1.5, 3.0))

    except Exception as e:
        print(Fore.RED + f"   ❌ Kompas error: {e}")
        traceback.print_exc()
    finally:
        if page:
            try:
                page.close()
            except Exception:
                pass

    print(Fore.GREEN + f"   ✅ Kompas: {len(articles)} artikel")
    return _dedup(articles)


# ── Tempo (Playwright — client-side rendering) ───────────────────────────

def scrape_tempo(keyword: str, browser: _BrowserManager, max_pages: int = MAX_PAGES_PER_SITE, max_articles: int = 50) -> List[Dict]:
    """
    Scrape tempo.co/search — client-side, needs Playwright.
    Uses scroll + extract pattern.
    """
    print(Fore.CYAN + f"\n🌐 [Direct] Tempo: '{keyword}'...")
    articles = []
    page = None
    try:
        page = browser.get_page()
        page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("media", "font") else r.continue_())

        url = f"https://www.tempo.co/search?q={quote(keyword)}"
        print(Fore.YELLOW + f"   📄 Loading: {url[:80]}...")
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(random.uniform(3.0, 5.0))

        # Scroll to load more articles
        for scroll_round in range(max_pages):
            if len(articles) >= max_articles:
                break

            results = page.evaluate("""() => {
                const items = [];
                const cards = document.querySelectorAll('article, [class*="card"], [class*="search-result"], [class*="list-item"]');
                for (const card of cards) {
                    const a = card.querySelector('a[href*="tempo.co"]');
                    const titleEl = card.querySelector('h2, h3, h4, [class*="title"]');
                    const dateEl = card.querySelector('time, [class*="date"], [class*="time"]');
                    const summaryEl = card.querySelector('p, [class*="excerpt"], [class*="summary"]');
                    if (a && titleEl) {
                        items.push({
                            title: titleEl.textContent.trim(),
                            url: a.href || '',
                            date: dateEl ? (dateEl.getAttribute('datetime') || dateEl.textContent.trim()) : '',
                            summary: summaryEl ? summaryEl.textContent.trim() : '',
                        });
                    }
                }
                // Fallback: any links to tempo.co articles
                if (items.length === 0) {
                    const links = document.querySelectorAll('a[href*="tempo.co/read"], a[href*="tempo.co/video"]');
                    for (const a of links) {
                        const title = a.textContent.trim();
                        if (title.length > 15) {
                            items.push({ title, url: a.href, date: '', summary: '' });
                        }
                    }
                }
                return items;
            }""")

            seen_urls = set(a.get("url") for a in articles)
            added = 0
            for r in results:
                title = _clean(r.get("title", ""))
                link = r.get("url", "")
                if not title or len(title) < 10 or not link or link in seen_urls:
                    continue
                seen_urls.add(link)
                articles.append(_make_article(title, link, r.get("summary", ""), "Tempo", r.get("date", ""), keyword))
                added += 1
                if len(articles) >= max_articles:
                    break

            print(Fore.CYAN + f"      Scroll {scroll_round+1}: +{added} artikel (total: {len(articles)})")
            if added == 0 and scroll_round > 0:
                break

            # Scroll down + try load more
            page.keyboard.press("End")
            time.sleep(random.uniform(1.5, 2.5))
            try:
                load_more = page.query_selector('button:has-text("Muat"), button:has-text("Load"), button:has-text("Selanjutnya"), [class*="load-more"]')
                if load_more:
                    load_more.click()
                    time.sleep(random.uniform(2.0, 3.0))
            except Exception:
                pass

    except Exception as e:
        print(Fore.RED + f"   ❌ Tempo error: {e}")
        traceback.print_exc()
    finally:
        if page:
            try:
                page.close()
            except Exception:
                pass

    print(Fore.GREEN + f"   ✅ Tempo: {len(articles)} artikel")
    return _dedup(articles)


# ── Katadata (Playwright — client-side) ───────────────────────────────────

def scrape_katadata(keyword: str, browser: _BrowserManager, max_pages: int = MAX_PAGES_PER_SITE, max_articles: int = 50) -> List[Dict]:
    """
    Scrape katadata.co.id — client-side rendering, Playwright.
    """
    print(Fore.CYAN + f"\n🌐 [Direct] Katadata: '{keyword}'...")
    articles = []
    page = None
    try:
        page = browser.get_page()
        page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("media", "font") else r.continue_())

        # Try multiple search URL patterns
        for search_url in [
            f"https://katadata.co.id/search?q={quote(keyword)}",
            f"https://katadata.co.id/search/{quote(keyword)}",
            f"https://katadata.co.id/berita/search?q={quote(keyword)}",
        ]:
            print(Fore.YELLOW + f"   📄 Trying: {search_url[:80]}...")
            try:
                resp = page.goto(search_url, wait_until="domcontentloaded", timeout=15000)
                if resp and resp.status < 400:
                    break
            except Exception:
                continue

        time.sleep(random.uniform(3.0, 5.0))

        for scroll_round in range(max_pages):
            if len(articles) >= max_articles:
                break

            results = page.evaluate("""() => {
                const items = [];
                const cards = document.querySelectorAll('article, [class*="post"], [class*="card"], [class*="item"], [class*="list"]');
                for (const card of cards) {
                    const a = card.querySelector('a[href*="katadata.co.id"]');
                    const titleEl = card.querySelector('h2, h3, h4, [class*="title"]');
                    const dateEl = card.querySelector('time, [class*="date"]');
                    if (a && titleEl && titleEl.textContent.trim().length > 15) {
                        items.push({
                            title: titleEl.textContent.trim(),
                            url: a.href || '',
                            date: dateEl ? dateEl.textContent.trim() : '',
                        });
                    }
                }
                if (items.length === 0) {
                    const links = document.querySelectorAll('a[href*="katadata.co.id/"]');
                    for (const a of links) {
                        const t = a.textContent.trim();
                        if (t.length > 20 && !a.href.includes('/search') && !a.href.includes('/tag/')) {
                            items.push({ title: t, url: a.href, date: '' });
                        }
                    }
                }
                return items;
            }""")

            seen_urls = set(a.get("url") for a in articles)
            added = 0
            for r in results:
                title = _clean(r.get("title", ""))
                link = r.get("url", "")
                if not title or len(title) < 10 or not link or link in seen_urls:
                    continue
                seen_urls.add(link)
                articles.append(_make_article(title, link, "", "Katadata", r.get("date", ""), keyword))
                added += 1
                if len(articles) >= max_articles:
                    break

            print(Fore.CYAN + f"      Scroll {scroll_round+1}: +{added} artikel")
            if added == 0 and scroll_round > 0:
                break
            page.keyboard.press("End")
            time.sleep(random.uniform(1.5, 2.5))

    except Exception as e:
        print(Fore.RED + f"   ❌ Katadata error: {e}")
        traceback.print_exc()
    finally:
        if page:
            try:
                page.close()
            except Exception:
                pass

    print(Fore.GREEN + f"   ✅ Katadata: {len(articles)} artikel")
    return _dedup(articles)


# ── Jakarta Post (Playwright — mixed rendering) ──────────────────────────

def scrape_jakartapost(keyword: str, browser: _BrowserManager, max_pages: int = MAX_PAGES_PER_SITE, max_articles: int = 50) -> List[Dict]:
    """
    Scrape thejakartapost.com/search?q={keyword}
    """
    print(Fore.CYAN + f"\n🌐 [Direct] Jakarta Post: '{keyword}'...")
    articles = []
    page = None
    try:
        page = browser.get_page()
        page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("media", "font") else r.continue_())

        for page_num in range(1, max_pages + 1):
            if len(articles) >= max_articles:
                break
            if page_num == 1:
                url = f"https://www.thejakartapost.com/search?q={quote(keyword)}"
            else:
                url = f"https://www.thejakartapost.com/search?q={quote(keyword)}&page={page_num}"

            print(Fore.YELLOW + f"   📄 Halaman {page_num}...")
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            time.sleep(random.uniform(3.0, 5.0))

            results = page.evaluate("""() => {
                const items = [];
                const cards = document.querySelectorAll('article, [class*="post"], [class*="card"], [class*="result"]');
                for (const card of cards) {
                    const a = card.querySelector('a[href*="thejakartapost.com"]');
                    const titleEl = card.querySelector('h2, h3, h4, [class*="title"]');
                    const dateEl = card.querySelector('time, [class*="date"]');
                    const summaryEl = card.querySelector('p, [class*="excerpt"]');
                    if (a && titleEl && titleEl.textContent.trim().length > 10) {
                        items.push({
                            title: titleEl.textContent.trim(),
                            url: a.href || '',
                            date: dateEl ? (dateEl.getAttribute('datetime') || dateEl.textContent.trim()) : '',
                            summary: summaryEl ? summaryEl.textContent.trim() : '',
                        });
                    }
                }
                if (items.length === 0) {
                    const links = document.querySelectorAll('a[href*="thejakartapost.com/"]');
                    for (const a of links) {
                        const t = a.textContent.trim();
                        if (t.length > 20 && !a.href.includes('/search')) {
                            items.push({ title: t, url: a.href, date: '', summary: '' });
                        }
                    }
                }
                return items;
            }""")

            seen_urls = set(a.get("url") for a in articles)
            added = 0
            for r in results:
                title = _clean(r.get("title", ""))
                link = r.get("url", "")
                if not title or len(title) < 10 or not link or link in seen_urls:
                    continue
                seen_urls.add(link)
                articles.append(_make_article(title, link, r.get("summary", ""), "Jakarta Post", r.get("date", ""), keyword))
                added += 1
                if len(articles) >= max_articles:
                    break

            print(Fore.CYAN + f"      +{added} artikel")
            if added == 0:
                break
            time.sleep(random.uniform(1.5, 3.0))

    except Exception as e:
        print(Fore.RED + f"   ❌ Jakarta Post error: {e}")
        traceback.print_exc()
    finally:
        if page:
            try:
                page.close()
            except Exception:
                pass

    print(Fore.GREEN + f"   ✅ Jakarta Post: {len(articles)} artikel")
    return _dedup(articles)


# ============================================================================
# MAIN DISPATCHER
# ============================================================================

# Map site key → scraper function (with or without browser dependency)
_REQUESTS_SCRAPERS = {
    "antaranews":      scrape_antaranews,
    "bisnis":          scrape_bisnis,
    "kontan":          scrape_kontan,
    "mediaindonesia":  scrape_mediaindonesia,
}

_PLAYWRIGHT_SCRAPERS = {
    "kompas":      scrape_kompas,
    "tempo":       scrape_tempo,
    "katadata":    scrape_katadata,
    "jakartapost": scrape_jakartapost,
}

SUPPORTED_SITES = list(_REQUESTS_SCRAPERS.keys()) + list(_PLAYWRIGHT_SCRAPERS.keys())


def scrape_sites(
    keyword: str,
    sites: List[str],
    max_articles_per_site: int = 50,
    max_pages: int = MAX_PAGES_PER_SITE,
) -> Dict[str, List[Dict]]:
    """
    Scrape beberapa situs sekaligus.
    Return: { "kompas": [...articles...], "tempo": [...], ... }
    """
    print(Fore.CYAN + "\n" + "=" * 70)
    print(Fore.CYAN + f"🌐 DIRECT SITE SCRAPER: '{keyword}'")
    print(Fore.CYAN + f"   Sites: {sites}")
    print(Fore.CYAN + "=" * 70)

    results: Dict[str, List[Dict]] = {}
    browser: Optional[_BrowserManager] = None

    # Check if we need Playwright
    need_playwright = any(s in _PLAYWRIGHT_SCRAPERS for s in sites)

    try:
        if need_playwright:
            browser = _BrowserManager()

        for site in sites:
            if site in _REQUESTS_SCRAPERS:
                fn = _REQUESTS_SCRAPERS[site]
                results[site] = fn(keyword, max_pages=max_pages, max_articles=max_articles_per_site)
            elif site in _PLAYWRIGHT_SCRAPERS and browser:
                fn = _PLAYWRIGHT_SCRAPERS[site]
                results[site] = fn(keyword, browser, max_pages=max_pages, max_articles=max_articles_per_site)
            else:
                print(Fore.YELLOW + f"   ⚠️ Site '{site}' tidak didukung, skip")
                results[site] = []

    except Exception as e:
        print(Fore.RED + f"   ❌ Direct scraper error: {e}")
        traceback.print_exc()
    finally:
        if browser:
            browser.close()

    total = sum(len(v) for v in results.values())
    print(Fore.GREEN + f"\n✅ Direct Scraper selesai: {total} artikel dari {len(results)} situs")
    return results
