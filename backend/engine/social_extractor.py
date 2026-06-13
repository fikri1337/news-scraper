"""
social_extractor.py
===================
Ekstrak konten dari Instagram & TikTok menggunakan cookies login.
"""

import json
import os
import re
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, BrowserContext

load_dotenv()

_ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_ENGINE_DIR)
COOKIES_DIR = os.path.join(_BACKEND_DIR, "cookies")

HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36"
)

PLATFORM_COOKIE_FILES = {
    "instagram": os.getenv("IG_COOKIES_FILE", os.path.join(COOKIES_DIR, "instagram.json")),
    "tiktok": os.getenv("TIKTOK_COOKIES_FILE", os.path.join(COOKIES_DIR, "tiktok.json")),
}


def is_social_url(url: str) -> bool:
    if not url:
        return False
    host = urlparse(url).netloc.lower()
    return "instagram.com" in host or "tiktok.com" in host


def detect_platform(url: str) -> Optional[str]:
    host = urlparse(url).netloc.lower()
    if "instagram.com" in host:
        return "instagram"
    if "tiktok.com" in host:
        return "tiktok"
    return None


def _same_site(value) -> str:
    if value in ("no_restriction", "none", "None"):
        return "None"
    if value == "lax":
        return "Lax"
    if value == "strict":
        return "Strict"
    return "Lax"


def load_cookies(platform: str) -> List[Dict]:
    path = PLATFORM_COOKIE_FILES.get(platform, "")
    if not path or not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return []
    if not isinstance(raw, list):
        return []

    cookies = []
    for c in raw:
        if not c.get("name") or c.get("value") is None:
            continue
        item = {
            "name": c["name"],
            "value": c["value"],
            "domain": c.get("domain", ""),
            "path": c.get("path", "/"),
            "secure": bool(c.get("secure", False)),
            "httpOnly": bool(c.get("httpOnly", False)),
            "sameSite": _same_site(c.get("sameSite")),
        }
        exp = c.get("expirationDate")
        if exp:
            item["expires"] = int(exp)
        cookies.append(item)
    return cookies


class SocialExtractor:
    def __init__(self):
        self._pw = None
        self._contexts: Dict[str, BrowserContext] = {}

    def _ensure_context(self, platform: str) -> Optional[BrowserContext]:
        if platform in self._contexts:
            return self._contexts[platform]

        cookies = load_cookies(platform)
        if not cookies:
            return None

        if not self._pw:
            self._pw = sync_playwright().start()

        profile = os.path.join(_BACKEND_DIR, "chrome_profile_social", platform)
        os.makedirs(profile, exist_ok=True)

        ctx = self._pw.chromium.launch_persistent_context(
            profile,
            headless=HEADLESS,
            user_agent=UA,
            viewport={"width": 1366, "height": 768},
            locale="id-ID",
            timezone_id="Asia/Jakarta",
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        ctx.add_cookies(cookies)
        self._contexts[platform] = ctx
        return ctx

    def close(self):
        for ctx in self._contexts.values():
            try:
                ctx.close()
            except Exception:
                pass
        self._contexts.clear()
        if self._pw:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    def extract(self, url: str) -> Tuple[str, str, Dict]:
        platform = detect_platform(url)
        if not platform:
            return "", "not_social", {}

        ctx = self._ensure_context(platform)
        if not ctx:
            return "", f"no_cookies:{platform}", {}

        page = ctx.new_page()
        meta: Dict = {"platform": platform}
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            time.sleep(2.5)
            if platform == "instagram":
                return self._extract_instagram(page, url, meta)
            return self._extract_tiktok(page, url, meta)
        except Exception as e:
            return "", f"error:{platform}", {"platform": platform, "error": str(e)}
        finally:
            try:
                page.close()
            except Exception:
                pass

    def _meta_content(self, page, prop: str) -> str:
        try:
            val = page.locator(f'meta[property="{prop}"], meta[name="{prop}"]').first.get_attribute("content")
            return (val or "").strip()
        except Exception:
            return ""

    def _extract_instagram(self, page, url: str, meta: Dict) -> Tuple[str, str, Dict]:
        caption = self._meta_content(page, "og:description")
        title = self._meta_content(page, "og:title")
        author = ""

        if title and " on Instagram" in title:
            author = title.split(" on Instagram")[0].strip()
            meta["author"] = author

        if not caption or len(caption) < 5:
            caption = page.evaluate("""() => {
                const sel = [
                    'article h1', '[class*="Caption"]', 'span[dir="auto"]',
                    'meta[property="og:description"]'
                ];
                for (const s of sel) {
                    const el = document.querySelector(s);
                    if (el) {
                        const t = el.content || el.textContent || '';
                        if (t.trim().length > 10) return t.trim();
                    }
                }
                return '';
            }""") or ""

        text = _clean_text(caption)
        if text:
            meta["title"] = title or text[:120]
            return text, "social:instagram", meta
        return "", "failed:instagram", meta

    def _extract_tiktok(self, page, url: str, meta: Dict) -> Tuple[str, str, Dict]:
        desc = self._meta_content(page, "og:description")
        title = self._meta_content(page, "og:title")
        author = self._meta_content(page, "og:site_name") or ""

        if not desc or len(desc) < 5:
            desc = page.evaluate("""() => {
                const sel = [
                    '[data-e2e="browse-video-desc"]',
                    '[data-e2e="video-desc"]',
                    'h1[data-e2e="browse-video-desc"]',
                    'meta[name="description"]'
                ];
                for (const s of sel) {
                    const el = document.querySelector(s);
                    if (el) {
                        const t = el.content || el.textContent || '';
                        if (t.trim().length > 5) return t.trim();
                    }
                }
                return '';
            }""") or ""

        if title and title.startswith("@"):
            author = title.split(" ")[0]
            meta["author"] = author

        text = _clean_text(desc)
        if text:
            meta["title"] = title or text[:120]
            return text, "social:tiktok", meta
        return "", "failed:tiktok", meta


def _clean_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"\s+", " ", text).strip()
    return text


_extractor: Optional[SocialExtractor] = None


def get_social_extractor() -> SocialExtractor:
    global _extractor
    if _extractor is None:
        _extractor = SocialExtractor()
    return _extractor


def close_social_extractor():
    global _extractor
    if _extractor:
        _extractor.close()
        _extractor = None
