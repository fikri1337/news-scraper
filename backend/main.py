"""
main.py — FastAPI server untuk News Scraper
"""

import csv
import io
import os
import sys
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel, Field

_ENGINE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
if _ENGINE_DIR not in sys.path:
    sys.path.insert(0, _ENGINE_DIR)

from job_manager import get_job_manager
from platforms import SITE_PLATFORMS

app = FastAPI(title="News Scraper API", version="2.0")
job_manager = get_job_manager()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc: HTTPException):
    detail = exc.detail
    if isinstance(detail, dict):
        return JSONResponse(status_code=exc.status_code, content=detail)
    return JSONResponse(
        status_code=exc.status_code,
        content={"success": False, "message": str(detail), "data": {}},
    )


def ok(data=None, message: str = "OK"):
    return {"success": True, "message": message, "data": data or {}}


def fail(message: str, status: int = 400):
    raise HTTPException(status_code=status, detail={"success": False, "message": message})


class KeywordSearchRequest(BaseModel):
    keyword: str
    max_articles: int = Field(default=200, ge=1, le=500)
    use_playwright: bool = False
    fetch_full_text: bool = False


class IssueSearchRequest(BaseModel):
    issue: str
    max_articles: int = Field(default=300, ge=1, le=500)
    use_playwright: bool = False
    fetch_full_text: bool = False


class DorkSearchRequest(BaseModel):
    dork: str
    max_articles: int = Field(default=100, ge=1, le=200)
    fetch_full_text: bool = True
    include_wayback: bool = True
    search_engines: list[str] = Field(default_factory=lambda: ["google", "bing", "duckduckgo"])
    dork_engines: list[str] = Field(default_factory=lambda: ["google", "bing", "duckduckgo"])


BUILDER_PLATFORMS = SITE_PLATFORMS


class BuilderSearchRequest(BaseModel):
    platforms: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    max_articles: int = Field(default=100, ge=1, le=500)
    fetch_full_text: bool = True
    include_wayback: bool = True
    use_playwright: bool = False
    search_engines: list[str] = Field(default_factory=lambda: ["google", "bing", "duckduckgo"])
    dork_engines: list[str] = Field(default_factory=lambda: ["google"])
    chrome_dork: bool = True
    chrome_keyword: bool = True
    direct_scrape: bool = False
    direct_sites: list[str] = Field(default_factory=list)


class TrendingSearchRequest(BaseModel):
    region: str = "ID"
    topics: list[str] = Field(default_factory=lambda: ["top", "indonesia"])
    include_perspectives: bool = True
    max_articles: int = 300
    fetch_full_text: bool = False


@app.get("/")
def root():
    return ok({"service": "news-scraper", "version": "2.0"})


@app.get("/api/news/jobs")
def list_jobs():
    return ok({"jobs": job_manager.list_jobs()})


@app.get("/api/news/jobs/{job_id}")
def get_job(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        fail("Job tidak ditemukan", 404)
    return ok(job)


@app.get("/api/news/jobs/{job_id}/articles")
def get_articles(
    job_id: str,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    sort: str = Query("date"),
    source: Optional[str] = None,
):
    job = job_manager.get_job(job_id)
    if not job:
        fail("Job tidak ditemukan", 404)

    articles = job_manager.get_articles(job_id)
    if source:
        articles = [a for a in articles if a.get("source_type") == source or a.get("source") == source]

    if sort == "date":
        articles.sort(key=lambda x: x.get("publish_ts") or 0, reverse=True)
    else:
        articles.sort(key=lambda x: x.get("rank") or 999999)

    total = len(articles)
    total_pages = max(1, (total + per_page - 1) // per_page)
    start = (page - 1) * per_page
    end = start + per_page

    return ok({
        "articles": articles[start:end],
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    })


@app.get("/api/news/jobs/{job_id}/export/csv")
def export_csv(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        fail("Job tidak ditemukan", 404)

    articles = job_manager.get_articles(job_id)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "rank", "title", "url", "source", "author", "publish_date",
        "summary", "full_text_len", "extract_method", "query",
    ])
    for a in articles:
        writer.writerow([
            a.get("rank", ""),
            a.get("title", ""),
            a.get("url", ""),
            a.get("source", ""),
            a.get("author", ""),
            a.get("publish_date", ""),
            (a.get("summary") or "")[:500],
            a.get("full_text_len", 0),
            a.get("extract_method", ""),
            a.get("query", ""),
        ])

    output.seek(0)
    filename = f"news_{job_id}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/news/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    if not job_manager.cancel_job(job_id):
        fail("Job tidak bisa dibatalkan", 400)
    return ok({"job_id": job_id}, "Job dibatalkan")


@app.delete("/api/news/jobs/{job_id}")
def delete_job(job_id: str):
    if not job_manager.delete_job(job_id):
        fail("Job tidak ditemukan", 404)
    return ok({"job_id": job_id}, "Job dihapus")


def _start_job(mode: str, query: str, config: dict):
    job_id = job_manager.create_job(mode, query, config)
    return ok({"job_id": job_id}, "Job dimulai")


@app.post("/api/news/search/keyword")
def search_keyword(body: KeywordSearchRequest):
    if not body.keyword.strip():
        fail("Keyword kosong")
    return _start_job("keyword", body.keyword.strip(), body.model_dump())


@app.post("/api/news/search/issue")
def search_issue(body: IssueSearchRequest):
    if not body.issue.strip():
        fail("Issue kosong")
    return _start_job("issue", body.issue.strip(), body.model_dump())


@app.post("/api/news/search/dork")
def search_dork(body: DorkSearchRequest):
    if not body.dork.strip():
        fail("Dork query kosong")
    return _start_job("dork", body.dork.strip(), body.model_dump())


@app.post("/api/news/search/builder")
def search_builder(body: BuilderSearchRequest):
    plats = [p for p in body.platforms if p in BUILDER_PLATFORMS]
    kws = [k.strip() for k in body.keywords if k.strip()]
    if not plats and not kws:
        fail("Tambahkan minimal satu platform atau keyword")
    label = " AND ".join(
        [*(f"site:{BUILDER_PLATFORMS[p]}" for p in plats), *kws]
    )[:200]
    config = body.model_dump()
    return _start_job("builder", label, config)


@app.post("/api/news/search/trending")
def search_trending(body: TrendingSearchRequest):
    return _start_job("trending", "trending", body.model_dump())


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=False)
