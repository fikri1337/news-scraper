"""
job_manager.py
==============
Job manager untuk News Scraper — mirip dengan search_checkpoint.py di project IG.

Menyimpan state tiap job ke file JSON di subfolder `news_jobs/`.
Worker jalan di background thread sehingga FastAPI endpoint langsung return job_id.

Flow:
  1. create_job()    → buat file state, jalankan worker di thread
  2. get_job()       → baca state + ringkasan (tanpa articles untuk efisiensi polling)
  3. get_articles()  → ambil articles (hanya setelah completed)
  4. cancel_job()    → set flag cancelled
  5. delete_job()    → hapus file state + articles
  6. list_jobs()     → scan semua file state
"""

import os
import json
import uuid
import threading
import traceback
from datetime import datetime
from typing import Optional, Dict, List

# ── Folder penyimpanan ──────────────────────────────────────────────────────
_HERE      = os.path.dirname(os.path.abspath(__file__))
_JOBS_DIR  = os.path.join(_HERE, "news_jobs")
_ARTS_DIR  = os.path.join(_JOBS_DIR, "articles")

os.makedirs(_JOBS_DIR, exist_ok=True)
os.makedirs(_ARTS_DIR, exist_ok=True)


# ── Status konstanta ────────────────────────────────────────────────────────
class JobStatus:
    PENDING   = "pending"
    RUNNING   = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    ERROR     = "error"


# ── Path helpers ────────────────────────────────────────────────────────────
def _state_path(job_id: str) -> str:
    return os.path.join(_JOBS_DIR, f"{job_id}.json")

def _arts_path(job_id: str) -> str:
    return os.path.join(_ARTS_DIR, f"{job_id}_articles.json")


# ── Thread-safe file I/O ─────────────────────────────────────────────────────
_locks: Dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()

def _get_lock(job_id: str) -> threading.Lock:
    with _locks_lock:
        if job_id not in _locks:
            _locks[job_id] = threading.Lock()
        return _locks[job_id]

def _read_state(job_id: str) -> Optional[dict]:
    path = _state_path(job_id)
    if not os.path.exists(path):
        return None
    with _get_lock(job_id):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

def _write_state(job_id: str, state: dict):
    path = _state_path(job_id)
    with _get_lock(job_id):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2, default=str)

def _write_articles(job_id: str, articles: list):
    path = _arts_path(job_id)
    with _get_lock(job_id):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(articles, f, ensure_ascii=False, default=str)

def _read_articles(job_id: str) -> list:
    path = _arts_path(job_id)
    if not os.path.exists(path):
        return []
    with _get_lock(job_id):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []

def _update_state(job_id: str, **kwargs):
    state = _read_state(job_id) or {}
    state.update(kwargs)
    state["updated_at"] = datetime.now().isoformat()
    _write_state(job_id, state)


# ── Public API ───────────────────────────────────────────────────────────────

def create_job(
    mode: str,        # "keyword" | "issue" | "dork" | "trending"
    query: str,
    config: dict,
) -> str:
    """Buat job baru dan langsung jalankan worker di background thread."""
    job_id = str(uuid.uuid4())[:12]
    now    = datetime.now().isoformat()

    state = {
        "job_id":        job_id,
        "mode":          mode,
        "query":         query,
        "config":        config,
        "status":        JobStatus.PENDING,
        "created_at":    now,
        "updated_at":    now,
        "total_fetched": 0,
        "sources_used":  [],
        "progress_log":  [],
        "error":         None,
    }
    _write_state(job_id, state)

    t = threading.Thread(
        target=_run_worker,
        args=(job_id, mode, query, config),
        daemon=True,
        name=f"news-job-{job_id}",
    )
    t.start()
    return job_id


def get_job(job_id: str) -> Optional[dict]:
    """Baca state job (tanpa articles)."""
    return _read_state(job_id)


def get_articles(job_id: str) -> list:
    """Ambil articles (hanya tersedia setelah completed)."""
    return _read_articles(job_id)


def cancel_job(job_id: str) -> bool:
    state = _read_state(job_id)
    if not state:
        return False
    if state.get("status") in (JobStatus.COMPLETED, JobStatus.ERROR, JobStatus.CANCELLED):
        return False
    _update_state(job_id, status=JobStatus.CANCELLED)
    return True


def delete_job(job_id: str) -> bool:
    cancel_job(job_id)
    deleted = False
    for path in (_state_path(job_id), _arts_path(job_id)):
        if os.path.exists(path):
            try:
                os.remove(path)
                deleted = True
            except Exception:
                pass
    return deleted


def list_jobs() -> list:
    """Scan semua job files → return ringkasan."""
    jobs = []
    try:
        for fname in sorted(os.listdir(_JOBS_DIR), reverse=True):
            if not fname.endswith(".json"):
                continue
            job_id = fname[:-5]
            state  = _read_state(job_id)
            if not state:
                continue
            jobs.append({
                "job_id":        state.get("job_id"),
                "mode":          state.get("mode"),
                "query":         state.get("query"),
                "status":        state.get("status"),
                "total_fetched": state.get("total_fetched", 0),
                "sources_used":  state.get("sources_used", []),
                "created_at":    state.get("created_at"),
                "updated_at":    state.get("updated_at"),
                "error":         state.get("error"),
            })
    except Exception:
        pass
    return jobs


# ── Worker ───────────────────────────────────────────────────────────────────

def _is_cancelled(job_id: str) -> bool:
    state = _read_state(job_id)
    return (state or {}).get("status") == JobStatus.CANCELLED


def _log(job_id: str, msg: str):
    state = _read_state(job_id) or {}
    log   = state.get("progress_log", [])
    log.append(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
    if len(log) > 100:
        log = log[-100:]
    _update_state(job_id, progress_log=log)
    print(f"[NewsJob:{job_id}] {msg}")


def _run_worker(job_id: str, mode: str, query: str, config: dict):
    _update_state(job_id, status=JobStatus.RUNNING)
    _log(job_id, f"Worker started — mode={mode} query='{query}'")

    try:
        import sys
        _engine = os.path.dirname(os.path.abspath(__file__))
        if _engine not in sys.path:
            sys.path.insert(0, _engine)

        from news_scraper import NewsScraperV2

        use_playwright  = config.get("use_playwright", False)
        fetch_full_text = config.get("fetch_full_text", False)
        max_articles    = config.get("max_articles", 200)
        include_wayback = config.get("include_wayback", True)

        scraper = NewsScraperV2(
            use_playwright=use_playwright,
            fetch_full_text=fetch_full_text,
        )

        if mode == "keyword":
            result = scraper.search_keyword(query, max_articles, fetch_full_text=fetch_full_text)
        elif mode == "issue":
            result = scraper.search_issue(query, max_articles, fetch_full_text=fetch_full_text)
        elif mode == "dork":
            result = scraper.search_dork(
                query,
                max_articles,
                fetch_full_text=fetch_full_text,
                include_wayback=include_wayback,
                search_engines=config.get("search_engines"),
                dork_engines=config.get("dork_engines"),
            )
        elif mode == "builder":
            result = scraper.search_builder(
                platforms=config.get("platforms", []),
                keywords=config.get("keywords", []),
                max_articles=max_articles,
                fetch_full_text=fetch_full_text,
                include_wayback=include_wayback,
                use_playwright=use_playwright,
                search_engines=config.get("search_engines"),
                dork_engines=config.get("dork_engines"),
                chrome_dork=config.get("chrome_dork"),
                chrome_keyword=config.get("chrome_keyword"),
                direct_scrape=config.get("direct_scrape", False),
                direct_sites=config.get("direct_sites", []),
            )
        elif mode == "trending":
            result = scraper.get_trending(
                region=config.get("region", "ID"),
                topics=config.get("topics", ["top", "indonesia"]),
                include_perspectives=config.get("include_perspectives", True),
                max_articles=config.get("max_articles", 300),
            )
        else:
            raise ValueError(f"Mode tidak dikenal: {mode}")

        scraper.close()

        if _is_cancelled(job_id):
            _update_state(job_id, status=JobStatus.CANCELLED)
            return

        articles = result.get("articles", [])
        _write_articles(job_id, articles)

        _update_state(
            job_id,
            status=JobStatus.COMPLETED,
            total_fetched=len(articles),
            sources_used=result.get("sources_used", []),
            sub_queries=result.get("sub_queries", []),
            success=result.get("success", False),
            ai_summary=result.get("ai_summary"),
        )
        _log(job_id, f"Selesai: {len(articles)} artikel")

    except Exception as e:
        traceback.print_exc()
        if not _is_cancelled(job_id):
            _update_state(job_id, status=JobStatus.ERROR, error=str(e))
            _log(job_id, f"ERROR: {e}")


# =============================================================================
# CLASS WRAPPER UNTUK KOMPATIBILITAS DENGAN main.py
# =============================================================================
class JobManager:
    """
    Wrapper class untuk mengakses fungsi-fungsi job manager.
    Digunakan oleh main.py yang memanggil job_manager = get_job_manager()
    """
    def create_job(self, mode: str, query: str, config: dict) -> str:
        return create_job(mode, query, config)

    def get_job(self, job_id: str) -> Optional[dict]:
        return get_job(job_id)

    def get_articles(self, job_id: str) -> list:
        return get_articles(job_id)

    def cancel_job(self, job_id: str) -> bool:
        return cancel_job(job_id)

    def delete_job(self, job_id: str) -> bool:
        return delete_job(job_id)

    def list_jobs(self) -> list:
        return list_jobs()


def get_job_manager() -> JobManager:
    """Factory function untuk mendapatkan instance JobManager."""
    return JobManager()