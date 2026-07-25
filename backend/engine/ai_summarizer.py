"""
ai_summarizer.py — LLM-powered trending news summarizer.

Menggunakan OpenAI-compatible API (AI Router) untuk meringkas
berita trending menjadi laporan yang mudah dibaca.
"""

import os
import json
import requests
import traceback
from typing import List, Dict, Optional
from datetime import datetime, timedelta
from colorama import Fore

# ── Config dari environment ──────────────────────────────────────────────
AI_BASE_URL = os.getenv("AI_ROUTER_BASE_URL", "")
AI_API_KEY  = os.getenv("AI_ROUTER_API_KEY", "")
AI_MODEL    = os.getenv("AI_ROUTER_MODEL", "")


def is_ai_available() -> bool:
    """Cek apakah kredensial AI Router tersedia."""
    return bool(AI_BASE_URL and AI_API_KEY and AI_MODEL)


def _call_llm(system_prompt: str, user_prompt: str, max_tokens: int = 4000) -> str:
    """
    Panggil LLM via OpenAI-compatible API.
    Return response text atau empty string jika gagal.
    """
    if not is_ai_available():
        print(Fore.YELLOW + "   AI Router not configured — skip summarization")
        return ""

    url = f"{AI_BASE_URL.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {AI_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": AI_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.3,
    }

    try:
        print(Fore.CYAN + f"   [AI] Calling {AI_MODEL} for summary...")
        resp = requests.post(url, headers=headers, json=payload, timeout=120)
        resp.raise_for_status()
        data = resp.json()
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        print(Fore.GREEN + f"   [AI] Summary received ({len(content)} chars)")
        return content.strip()
    except Exception as e:
        print(Fore.RED + f"   [AI] Error: {e}")
        traceback.print_exc()
        return ""


def _prepare_articles_text(articles: List[Dict], max_articles: int = 150) -> str:
    """
    Format artikel menjadi teks ringkas untuk dikirim ke LLM.
    """
    lines = []
    for i, art in enumerate(articles[:max_articles], 1):
        title = art.get("title", "").strip()
        source = art.get("source", "").strip()
        pub_date = art.get("publish_date", "") or art.get("publishedAt", "")
        topic = art.get("topic", "")
        url = art.get("url", "")

        if not title:
            continue

        parts = [f"{i}. [{title}]"]
        if source:
            parts.append(f"— {source}")
        if url:
            parts.append(f"(URL: {url})")
        if pub_date:
            parts.append(f"({pub_date})")
        if topic:
            parts.append(f"[topic: {topic}]")

        lines.append(" ".join(parts))

    return "\n".join(lines)


def summarize_trending(
    articles: List[Dict],
    region: str = "ID",
    topics_scraped: Optional[List[str]] = None,
) -> Dict:
    """
    Ringkas berita trending menggunakan LLM.

    Returns:
        {
            "summary_html": str,        # Ringkasan dalam format HTML
            "summary_text": str,        # Ringkasan plain text
            "generated_at": str,        # Timestamp
            "model_used": str,          # Model yang dipakai
            "articles_analyzed": int,   # Jumlah artikel yang dianalisis
        }
    """
    result = {
        "summary_html": "",
        "summary_text": "",
        "generated_at": datetime.now().isoformat(),
        "model_used": AI_MODEL or "none",
        "articles_analyzed": 0,
    }

    if not articles:
        return result

    if not is_ai_available():
        print(Fore.YELLOW + "   AI not available — returning empty summary")
        return result

    # Siapkan teks artikel
    articles_text = _prepare_articles_text(articles)
    result["articles_analyzed"] = min(len(articles), 150)

    today = datetime.now().strftime("%d %B %Y")
    week_ago = (datetime.now() - timedelta(days=7)).strftime("%d %B %Y")

    system_prompt = """Kamu adalah analis berita senior Indonesia yang sangat berpengalaman.
Tugasmu adalah menganalisis daftar berita trending dari Google News dan memberikan ringkasan yang komprehensif namun mudah dipahami.

PENTING: Kamu WAJIB menyertakan tautan/link sumber asli untuk setiap berita yang dibahas. Gunakan format Markdown link: [Nama Media](URL).

Format output HARUS dalam Markdown dengan struktur berikut:

## 🔥 Berita Trending Hari Ini

### 1. [Judul Topik Utama]
Ringkasan singkat 2-3 kalimat tentang isu ini. Sebutkan media yang meliput beserta link sumbernya, contoh: Dilansir dari [Kompas](https://url...).

### 2. [Judul Topik Kedua]
...

(lanjutkan untuk 5-10 topik terpanas hari ini)

## 📊 Tren Minggu Ini

### Isu Dominan
- **[Isu 1]**: Penjelasan singkat dengan sumber [Media](URL)
- **[Isu 2]**: Penjelasan singkat dengan sumber [Media](URL)
- ...

### Kategori Tren
- **Politik**: Ringkasan (sumber: [Media](URL))
- **Ekonomi**: Ringkasan (sumber: [Media](URL))
- **Teknologi**: Ringkasan (sumber: [Media](URL))
- **Sosial**: Ringkasan (sumber: [Media](URL))
(hanya kategori yang relevan)

## 🔮 Insight & Pola
- Pola atau tren menarik yang terlihat
- Isu yang berpotensi berkembang

Panduan:
- WAJIB menyertakan link URL asli menggunakan format Markdown `[teks](URL)`
- Gunakan bahasa Indonesia yang jelas dan profesional
- Fokus pada FAKTA dari judul berita, jangan mengarang
- Berikan konteks singkat untuk setiap isu
- Jangan menambahkan opini pribadi
- Highlight angka dan data penting"""

    user_prompt = f"""Analisis berita trending berikut dari Google News Indonesia.

Tanggal hari ini: {today}
Periode analisis: {week_ago} - {today}
Region: {region}
Topik yang di-scrape: {', '.join(topics_scraped or ['top', 'indonesia'])}
Total artikel: {len(articles)}

=== DAFTAR BERITA ===
{articles_text}
=== AKHIR DAFTAR ===

Berikan ringkasan trending yang komprehensif sesuai format yang diminta."""

    summary_text = _call_llm(system_prompt, user_prompt, max_tokens=4000)

    if summary_text:
        result["summary_text"] = summary_text
        # Convert markdown to simple HTML for frontend
        result["summary_html"] = _markdown_to_html(summary_text)

    return result


def _markdown_to_html(md: str) -> str:
    """
    Convert markdown sederhana ke HTML.
    Tidak perlu library — hanya handle heading, bold, list, emoji.
    """
    import re
    lines = md.split("\n")
    html_lines = []
    in_list = False

    for line in lines:
        stripped = line.strip()

        if not stripped:
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append("")
            continue

        # Convert links [Text](URL)
        stripped = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2" target="_blank" rel="noopener noreferrer" class="text-neon-cyan hover:underline">\1</a>', stripped)

        # Headings
        if stripped.startswith("### "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f'<h4 class="text-sm font-semibold text-white mt-4 mb-1">{stripped[4:]}</h4>')
            continue
        if stripped.startswith("## "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f'<h3 class="text-base font-bold text-orange-300 mt-6 mb-2">{stripped[3:]}</h3>')
            continue

        # List items
        if stripped.startswith("- "):
            if not in_list:
                html_lines.append('<ul class="list-disc list-inside space-y-1 text-sm text-slate-300">')
                in_list = True
            content = stripped[2:]
            # Bold
            content = re.sub(r'\*\*(.+?)\*\*', r'<strong class="text-white">\1</strong>', content)
            html_lines.append(f"<li>{content}</li>")
            continue

        # Regular paragraph
        if in_list:
            html_lines.append("</ul>")
            in_list = False
        content = stripped
        content = re.sub(r'\*\*(.+?)\*\*', r'<strong class="text-white">\1</strong>', content)
        html_lines.append(f'<p class="text-sm text-slate-300 mb-2">{content}</p>')

    if in_list:
        html_lines.append("</ul>")

    return "\n".join(html_lines)
