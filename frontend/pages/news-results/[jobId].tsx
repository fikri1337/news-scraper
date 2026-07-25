import { useState, useEffect, useCallback } from "react";
import { useRouter } from "next/router";
import Link from "next/link";
import NewsCard from "../../components/NewsCard";
import DashboardLayout from "../../components/DashboardLayout";
import { confirmAction } from "../../lib/confirmToast";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8001";

interface Article {
  article_id: string;
  rank: number;
  title: string;
  url: string;
  summary: string;
  image_url: string;
  author: string;
  source: string;
  source_type: string;
  publish_date: string;
  publish_ts: number;
  query: string;
  sub_query?: string;
  full_text: string;
  full_text_len: number;
  scraped_at: string;
}

interface JobState {
  job_id: string;
  mode: string;
  query: string;
  status: string;
  total_fetched: number;
  sources_used: string[] | string;
  sub_queries?: string[];
  created_at: string;
  updated_at: string;
  progress_log: string[];
  error: string | null;
  ai_summary?: {
    summary_html: string;
    summary_text: string;
    generated_at: string;
    model_used: string;
    articles_analyzed: number;
  } | null;
}

const SOURCE_LABELS: Record<string, string> = {
  google_rss: "Google News",
  bing: "Bing News",
  newsapi: "NewsAPI",
  gnews_api: "GNews",
  playwright: "Browser",
  playwright_dork: "Dork (Browser)",
  serpapi_dork: "Dork (SerpAPI)",
  dork: "Google Dork",
  builder: "Query Builder",
  wayback: "Wayback",
  google_rss_trending: "Trending (RSS)",
  google_news_trending: "Trending (GNews)",
  // Direct scraper sources
  direct_kompas: "Kompas (Direct)",
  direct_tempo: "Tempo (Direct)",
  direct_mediaindonesia: "Media Indonesia (Direct)",
  direct_bisnis: "Bisnis (Direct)",
  direct_kontan: "Kontan (Direct)",
  direct_katadata: "Katadata (Direct)",
  direct_antaranews: "Antara News (Direct)",
  direct_jakartapost: "Jakarta Post (Direct)",
  direct_antara_news: "Antara News (Direct)",
  direct_bisnis_indonesia: "Bisnis (Direct)",
  direct_media_indonesia: "Media Indonesia (Direct)",
  direct_jakarta_post: "Jakarta Post (Direct)",
};

const STATUS_STYLE: Record<string, string> = {
  pending: "text-amber-400",
  running: "text-neon-cyan",
  completed: "text-emerald-400",
  cancelled: "text-slate-400",
  error: "text-red-400",
};

function normalizeSources(src: string[] | string | undefined): string[] {
  if (!src) return [];
  if (Array.isArray(src)) return src;
  return String(src).split(/\s+/).filter(Boolean);
}

export default function NewsResultsPage() {
  const router = useRouter();
  const { jobId } = router.query as { jobId: string };

  const [job, setJob] = useState<JobState | null>(null);
  const [articles, setArticles] = useState<Article[]>([]);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingArts, setLoadingArts] = useState(false);
  const [sortBy, setSortBy] = useState<"date" | "rank">("date");
  const [filterSrc, setFilterSrc] = useState("");
  const [viewMode, setViewMode] = useState<"cards" | "table">("cards");
  const [showLog, setShowLog] = useState(false);
  const [showSummary, setShowSummary] = useState(true);

  const isDone = (status: string) => ["completed", "cancelled", "error"].includes(status);

  const pollJob = useCallback(async () => {
    if (!jobId) return;
    try {
      const res = await fetch(`${API_BASE}/api/news/jobs/${jobId}`);
      const json = await res.json();
      if (json.success) { setJob(json.data); setLoading(false); }
    } catch { setLoading(false); }
  }, [jobId]);

  const fetchArticles = useCallback(async (pg: number = 1) => {
    if (!jobId) return;
    setLoadingArts(true);
    try {
      const params = new URLSearchParams({
        page: String(pg), per_page: "20", sort: sortBy,
        ...(filterSrc ? { source: filterSrc } : {}),
      });
      const res = await fetch(`${API_BASE}/api/news/jobs/${jobId}/articles?${params}`);
      const json = await res.json();
      if (json.success) {
        setArticles(json.data.articles || []);
        setTotal(json.data.total || 0);
        setTotalPages(json.data.total_pages || 1);
        setPage(pg);
      }
    } finally { setLoadingArts(false); }
  }, [jobId, sortBy, filterSrc]);

  useEffect(() => {
    if (!jobId) return;
    pollJob();
    if (job && isDone(job.status)) return;
    const interval = setInterval(pollJob, 3000);
    return () => clearInterval(interval);
  }, [jobId, pollJob, job?.status]);

  useEffect(() => {
    if (job && isDone(job.status)) fetchArticles(1);
  }, [job?.status, sortBy, filterSrc]);

  if (loading) {
    return (
      <DashboardLayout>
        <div className="flex items-center justify-center py-32">
          <div className="text-center">
            <div className="w-12 h-12 border-2 border-neon-cyan border-t-transparent rounded-full animate-spin mx-auto mb-4" />
            <p className="text-xs font-mono text-slate-500 tracking-widest">LOADING MISSION...</p>
          </div>
        </div>
      </DashboardLayout>
    );
  }

  if (!job) {
    return (
      <DashboardLayout title="Mission Not Found">
        <div className="glass-panel p-8 text-center">
          <p className="text-slate-400 mb-4">Job tidak ditemukan</p>
          <Link href="/news-search" className="text-neon-cyan text-sm hover:underline font-mono">← BACK TO COMMAND CENTER</Link>
        </div>
      </DashboardLayout>
    );
  }

  const sources = normalizeSources(job.sources_used);

  return (
    <DashboardLayout
      title="Mission Results"
      subtitle={job.query}
      activeNav="results"
      rightSlot={
        <span className={`text-xs font-mono font-medium ${STATUS_STYLE[job.status] || "text-slate-400"}`}>
          ● {job.status.toUpperCase()}
        </span>
      }
    >
      <div className="space-y-6">
        <Link href="/news-search" className="inline-flex items-center gap-1 text-xs font-mono text-slate-500 hover:text-neon-cyan transition-colors">
          ← COMMAND CENTER
        </Link>

        {/* Status panel */}
        <div className="glass-panel p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 mb-2">
                <span className="status-badge border-neon-purple/30 bg-neon-purple/10 text-neon-purple uppercase text-[10px] tracking-wider">
                  {job.mode}
                </span>
                <code className="text-[10px] font-mono text-slate-600">{job.job_id}</code>
              </div>
              <p className="font-mono text-sm text-slate-300 break-all">{job.query}</p>
              <p className="text-[10px] font-mono text-slate-600 mt-2">
                {new Date(job.created_at).toLocaleString("id-ID")}
              </p>
            </div>
            {isDone(job.status) && (
              <button
                onClick={() => confirmAction("Export data ini ke CSV?", () => window.open(`${API_BASE}/api/news/jobs/${jobId}/export/csv`, "_blank"))}
                className="px-4 py-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-emerald-400 text-xs font-mono hover:bg-emerald-500/20 transition-colors"
              >
                ↓ EXPORT CSV
              </button>
            )}
          </div>

          {job.status === "completed" && (
            <div className="mt-5 grid grid-cols-2 sm:grid-cols-4 gap-3">
              {[
                { label: "Hits", value: job.total_fetched, color: "text-neon-cyan" },
                { label: "Sources", value: sources.length, color: "text-neon-purple" },
                { label: "Sub-queries", value: job.sub_queries?.length || "—", color: "text-amber-400" },
                { label: "Pages", value: totalPages, color: "text-emerald-400" },
              ].map(s => (
                <div key={s.label} className="rounded-xl border border-white/[0.06] bg-void-100/50 p-3 text-center">
                  <div className={`font-display text-xl font-bold ${s.color}`}>{s.value}</div>
                  <div className="text-[10px] font-mono text-slate-600 mt-0.5 uppercase">{s.label}</div>
                </div>
              ))}
            </div>
          )}

          {job.status === "running" && (
            <div className="mt-5">
              <div className="flex items-center gap-2 mb-2">
                <div className="w-3 h-3 border border-neon-cyan border-t-transparent rounded-full animate-spin" />
                <span className="text-xs font-mono text-neon-cyan">SCRAPING IN PROGRESS...</span>
              </div>
              <div className="h-1 rounded-full bg-void-200 overflow-hidden">
                <div className="h-full bg-gradient-to-r from-neon-cyan to-neon-purple rounded-full animate-pulse w-3/5" />
              </div>
            </div>
          )}

          {job.status === "error" && job.error && (
            <div className="mt-4 p-3 rounded-xl border border-red-500/30 bg-red-500/5 text-sm text-red-300 font-mono">
              ERROR: {job.error}
            </div>
          )}

          {sources.length > 0 && (
            <div className="mt-4 flex flex-wrap gap-1.5">
              {sources.map(s => (
                <span key={s} className="status-badge border-neon-cyan/20 bg-neon-cyan/5 text-neon-cyan/80 text-[10px]">
                  {SOURCE_LABELS[s] || s}
                </span>
              ))}
            </div>
          )}

          {/* AI Summary Panel */}
          {job.ai_summary?.summary_html && (
            <div className="mt-5">
              <button
                onClick={() => setShowSummary(v => !v)}
                className="flex items-center gap-2 text-xs font-mono text-orange-400 hover:text-orange-300 transition-colors mb-3"
              >
                <span className="text-base">🤖</span>
                {showSummary ? "▲ HIDE AI ANALYSIS" : "▼ SHOW AI ANALYSIS"}
                <span className="text-[9px] text-slate-600">
                  ({job.ai_summary.articles_analyzed} articles · {job.ai_summary.model_used})
                </span>
              </button>
              {showSummary && (
                <div className="rounded-xl border border-orange-500/20 bg-gradient-to-br from-orange-500/[0.03] to-red-500/[0.03] p-6 overflow-auto max-h-[600px]">
                  <div
                    className="prose prose-invert prose-sm max-w-none"
                    dangerouslySetInnerHTML={{ __html: job.ai_summary.summary_html }}
                  />
                  <div className="mt-4 pt-3 border-t border-white/[0.06] flex items-center gap-2">
                    <span className="text-[9px] font-mono text-slate-600">
                      Generated {new Date(job.ai_summary.generated_at).toLocaleString("id-ID")}
                    </span>
                  </div>
                </div>
              )}
            </div>
          )}

          {(job.progress_log || []).length > 0 && (
            <div className="mt-4">
              <button onClick={() => setShowLog(v => !v)} className="text-[10px] font-mono text-slate-600 hover:text-slate-400">
                {showLog ? "▲ HIDE LOG" : "▼ SHOW LOG"}
              </button>
              {showLog && (
                <div className="mt-2 rounded-xl border border-emerald-500/10 bg-void p-3 max-h-40 overflow-y-auto font-mono text-[10px] text-emerald-400/80">
                  {job.progress_log.map((line, i) => <div key={i}>{line}</div>)}
                </div>
              )}
            </div>
          )}
        </div>

        {isDone(job.status) && (
          <div>
            <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
              <h2 className="font-display text-sm tracking-widest text-slate-300 uppercase">
                Intel Feed <span className="text-neon-cyan">({total})</span>
              </h2>
              <div className="flex items-center gap-2 flex-wrap">
                {sources.length > 1 && (
                  <select value={filterSrc} onChange={e => setFilterSrc(e.target.value)} className="select-futuristic text-xs py-1.5">
                    <option value="">All sources</option>
                    {sources.map(s => <option key={s} value={s}>{SOURCE_LABELS[s] || s}</option>)}
                  </select>
                )}
                <select value={sortBy} onChange={e => setSortBy(e.target.value as "date" | "rank")} className="select-futuristic text-xs py-1.5">
                  <option value="date">Latest</option>
                  <option value="rank">Rank</option>
                </select>
                <div className="flex rounded-xl border border-white/10 overflow-hidden">
                  {(["cards", "table"] as const).map(v => (
                    <button
                      key={v}
                      onClick={() => setViewMode(v)}
                      className={`px-3 py-1.5 text-xs font-mono uppercase transition-colors ${
                        viewMode === v ? "bg-neon-cyan/10 text-neon-cyan" : "text-slate-500 hover:text-slate-300"
                      }`}
                    >
                      {v}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {loadingArts ? (
              <div className="text-center py-16 text-xs font-mono text-slate-600 animate-pulse">LOADING INTEL...</div>
            ) : articles.length === 0 ? (
              <div className="glass-panel p-12 text-center text-slate-500 text-sm">No results found</div>
            ) : viewMode === "cards" ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {articles.map(art => <NewsCard key={art.article_id} article={art} />)}
              </div>
            ) : (
              <div className="glass-panel overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-white/[0.06]">
                        {["#", "Title", "Source", "Date"].map(h => (
                          <th key={h} className="text-left px-4 py-3 text-[10px] font-mono text-slate-500 tracking-wider uppercase">{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {articles.map(art => (
                        <tr key={art.article_id} className="border-b border-white/[0.03] hover:bg-white/[0.02] transition-colors">
                          <td className="px-4 py-3 font-mono text-slate-600 text-xs">{art.rank}</td>
                          <td className="px-4 py-3">
                            <a href={art.url} target="_blank" rel="noopener noreferrer" className="text-slate-200 hover:text-neon-cyan line-clamp-2 text-xs transition-colors">
                              {art.title}
                            </a>
                          </td>
                          <td className="px-4 py-3 text-slate-500 text-xs whitespace-nowrap">{art.source}</td>
                          <td className="px-4 py-3 text-slate-600 text-xs whitespace-nowrap font-mono">
                            {art.publish_date ? new Date(art.publish_date).toLocaleDateString("id-ID") : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {totalPages > 1 && (
              <div className="flex items-center justify-center gap-3 mt-8">
                <button onClick={() => fetchArticles(page - 1)} disabled={page <= 1}
                  className="px-4 py-2 rounded-xl border border-white/10 text-xs font-mono text-slate-400 hover:border-neon-cyan/30 disabled:opacity-30 transition-colors">
                  ← PREV
                </button>
                <span className="text-xs font-mono text-slate-600">{page} / {totalPages}</span>
                <button onClick={() => fetchArticles(page + 1)} disabled={page >= totalPages}
                  className="px-4 py-2 rounded-xl border border-white/10 text-xs font-mono text-slate-400 hover:border-neon-cyan/30 disabled:opacity-30 transition-colors">
                  NEXT →
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
