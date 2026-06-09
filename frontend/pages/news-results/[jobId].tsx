// pages/news-results/[jobId].tsx
// Halaman hasil scraping berita — polling status + tampilkan artikel

import { useState, useEffect, useCallback } from "react";
import { useRouter } from "next/router";
import Link from "next/link";
import NewsCard from "../../components/NewsCard";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8001";

const POLL_INTERVAL_RUNNING  = 3000;  // 3 detik saat running
const POLL_INTERVAL_DONE     = 0;     // stop polling saat done

interface Article {
  article_id:   string;
  rank:         number;
  title:        string;
  url:          string;
  summary:      string;
  image_url:    string;
  author:       string;
  source:       string;
  source_type:  string;
  publish_date: string;
  publish_ts:   number;
  query:        string;
  sub_query?:   string;
  full_text:    string;
  full_text_len: number;
  scraped_at:   string;
}

interface JobState {
  job_id:        string;
  mode:          string;
  query:         string;
  status:        string;
  total_fetched: number;
  sources_used:  string[];
  sub_queries?:  string[];
  created_at:    string;
  updated_at:    string;
  progress_log:  string[];
  error:         string | null;
}

const SOURCE_LABELS: Record<string, string> = {
  google_rss:   "Google News",
  bing:         "Bing News",
  newsapi:      "NewsAPI",
  gnews_api:    "GNews",
  playwright:   "Google News (browser)",
  "google_rss_trending": "Google Trending",
};

export default function NewsResultsPage() {
  const router  = useRouter();
  const { jobId } = router.query as { jobId: string };

  const [job,      setJob]      = useState<JobState | null>(null);
  const [articles, setArticles] = useState<Article[]>([]);
  const [page,     setPage]     = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [total,    setTotal]    = useState(0);
  const [loading,  setLoading]  = useState(true);
  const [loadingArts, setLoadingArts] = useState(false);
  const [sortBy,   setSortBy]   = useState<"date" | "rank">("date");
  const [filterSrc, setFilterSrc] = useState("");
  const [viewMode, setViewMode] = useState<"cards" | "table">("cards");
  const [showLog,  setShowLog]  = useState(false);

  const isDone = (status: string) =>
    ["completed", "cancelled", "error"].includes(status);

  // Poll job status
  const pollJob = useCallback(async () => {
    if (!jobId) return;
    try {
      const res  = await fetch(`${API_BASE}/api/news/jobs/${jobId}`);
      const json = await res.json();
      if (json.success) {
        setJob(json.data);
        setLoading(false);
      }
    } catch {
      setLoading(false);
    }
  }, [jobId]);

  // Fetch articles (hanya saat completed)
  const fetchArticles = useCallback(async (pg: number = 1) => {
    if (!jobId) return;
    setLoadingArts(true);
    try {
      const params = new URLSearchParams({
        page:     String(pg),
        per_page: "20",
        sort:     sortBy,
        ...(filterSrc ? { source: filterSrc } : {}),
      });
      const res  = await fetch(`${API_BASE}/api/news/jobs/${jobId}/articles?${params}`);
      const json = await res.json();
      if (json.success) {
        setArticles(json.data.articles || []);
        setTotal(json.data.total || 0);
        setTotalPages(json.data.total_pages || 1);
        setPage(pg);
      }
    } catch {
      //
    } finally {
      setLoadingArts(false);
    }
  }, [jobId, sortBy, filterSrc]);

  // Auto-poll
  useEffect(() => {
    if (!jobId) return;
    pollJob();
    if (job && isDone(job.status)) return;
    const interval = setInterval(pollJob, POLL_INTERVAL_RUNNING);
    return () => clearInterval(interval);
  }, [jobId, pollJob, job?.status]);

  // Fetch articles saat job selesai
  useEffect(() => {
    if (job && isDone(job.status)) {
      fetchArticles(1);
    }
  }, [job?.status, sortBy, filterSrc]);

  const handleExportCSV = () => {
    window.open(`${API_BASE}/api/news/jobs/${jobId}/export/csv`, "_blank");
  };

  const statusColor: Record<string, string> = {
    pending:   "text-yellow-600",
    running:   "text-blue-600",
    completed: "text-green-600",
    cancelled: "text-gray-500",
    error:     "text-red-600",
  };

  const statusIcon: Record<string, string> = {
    pending:   "⏳",
    running:   "⚙️",
    completed: "✅",
    cancelled: "⛔",
    error:     "❌",
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center">
        <div className="text-center">
          <div className="animate-spin w-8 h-8 border-4 border-blue-500 border-t-transparent rounded-full mx-auto mb-3"></div>
          <p className="text-gray-500 text-sm">Memuat job...</p>
        </div>
      </div>
    );
  }

  if (!job) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center">
        <div className="text-center">
          <p className="text-gray-500">Job tidak ditemukan.</p>
          <Link href="/news-search" className="text-blue-600 text-sm hover:underline mt-2 block">
            ← Kembali ke Search
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Navbar */}
      <nav className="bg-white border-b border-gray-200 px-6 py-4 flex items-center gap-4">
        <Link href="/news-search" className="text-gray-500 hover:text-gray-800 text-sm">← Kembali</Link>
        <span className="text-gray-300">|</span>
        <span className="text-sm font-medium text-gray-700 truncate">{job.query}</span>
        <span className={`ml-auto text-sm font-medium ${statusColor[job.status] || "text-gray-600"}`}>
          {statusIcon[job.status]} {job.status}
        </span>
      </nav>

      <div className="max-w-6xl mx-auto px-4 py-8 space-y-6">

        {/* Status Card */}
        <div className="bg-white rounded-2xl shadow-sm border border-gray-200 p-6">
          <div className="flex items-start justify-between flex-wrap gap-4">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <span className="text-xs bg-gray-100 text-gray-600 px-2 py-0.5 rounded-full">{job.mode}</span>
                <h1 className="text-xl font-bold text-gray-900">"{job.query}"</h1>
              </div>
              <p className="text-sm text-gray-500">
                Job ID: <code className="bg-gray-100 px-1 rounded text-xs">{job.job_id}</code>
                {" · "}
                Dibuat: {new Date(job.created_at).toLocaleString("id-ID")}
              </p>
            </div>

            {isDone(job.status) && (
              <div className="flex gap-2">
                <button
                  onClick={handleExportCSV}
                  className="flex items-center gap-1.5 px-4 py-2 bg-green-600 text-white text-sm rounded-lg hover:bg-green-700"
                >
                  ⬇️ Export CSV
                </button>
              </div>
            )}
          </div>

          {/* Stats */}
          {job.status === "completed" && (
            <div className="mt-4 grid grid-cols-2 md:grid-cols-4 gap-3">
              <div className="bg-blue-50 rounded-xl p-3 text-center">
                <div className="text-2xl font-bold text-blue-700">{job.total_fetched.toLocaleString()}</div>
                <div className="text-xs text-blue-500 mt-0.5">Artikel ditemukan</div>
              </div>
              <div className="bg-gray-50 rounded-xl p-3 text-center">
                <div className="text-2xl font-bold text-gray-700">{(job.sources_used || []).length}</div>
                <div className="text-xs text-gray-500 mt-0.5">Sumber</div>
              </div>
              {job.sub_queries && (
                <div className="bg-amber-50 rounded-xl p-3 text-center">
                  <div className="text-2xl font-bold text-amber-700">{job.sub_queries.length}</div>
                  <div className="text-xs text-amber-500 mt-0.5">Sub-queries</div>
                </div>
              )}
              <div className="bg-green-50 rounded-xl p-3 text-center">
                <div className="text-2xl font-bold text-green-700">{totalPages}</div>
                <div className="text-xs text-green-500 mt-0.5">Halaman ({total} total)</div>
              </div>
            </div>
          )}

          {/* Running state */}
          {job.status === "running" && (
            <div className="mt-4">
              <div className="flex items-center gap-2 mb-2">
                <div className="animate-spin w-4 h-4 border-2 border-blue-500 border-t-transparent rounded-full"></div>
                <span className="text-sm text-blue-600">Sedang scraping...</span>
              </div>
              <div className="w-full bg-gray-200 rounded-full h-1.5">
                <div className="bg-blue-500 h-1.5 rounded-full animate-pulse" style={{ width: "60%" }}></div>
              </div>
            </div>
          )}

          {/* Error */}
          {job.status === "error" && job.error && (
            <div className="mt-4 bg-red-50 border border-red-200 rounded-lg p-3 text-sm text-red-700">
              <strong>Error:</strong> {job.error}
            </div>
          )}

          {/* Sources used */}
          {(job.sources_used || []).length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {job.sources_used.map(s => (
                <span key={s} className="text-xs bg-blue-100 text-blue-700 px-2 py-0.5 rounded-full">
                  {SOURCE_LABELS[s] || s}
                </span>
              ))}
            </div>
          )}

          {/* Sub-queries */}
          {job.sub_queries && job.sub_queries.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {job.sub_queries.map(sq => (
                <span key={sq} className="text-xs bg-amber-100 text-amber-700 px-2 py-0.5 rounded-full">
                  "{sq}"
                </span>
              ))}
            </div>
          )}

          {/* Progress log toggle */}
          {(job.progress_log || []).length > 0 && (
            <div className="mt-3">
              <button
                onClick={() => setShowLog(v => !v)}
                className="text-xs text-gray-400 hover:text-gray-600"
              >
                {showLog ? "▲ Sembunyikan log" : "▼ Lihat progress log"}
              </button>
              {showLog && (
                <div className="mt-2 bg-gray-900 text-green-400 text-xs font-mono rounded-lg p-3 max-h-40 overflow-y-auto">
                  {(job.progress_log || []).map((line, i) => (
                    <div key={i}>{line}</div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Articles section */}
        {isDone(job.status) && (
          <div>
            {/* Toolbar */}
            <div className="flex items-center justify-between flex-wrap gap-3 mb-4">
              <h2 className="text-lg font-semibold text-gray-800">
                Artikel ({total.toLocaleString()})
              </h2>
              <div className="flex items-center gap-2 flex-wrap">
                {/* Source filter */}
                {(job.sources_used || []).length > 1 && (
                  <select
                    value={filterSrc}
                    onChange={e => setFilterSrc(e.target.value)}
                    className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm"
                  >
                    <option value="">Semua sumber</option>
                    {(job.sources_used || []).map(s => (
                      <option key={s} value={s}>{SOURCE_LABELS[s] || s}</option>
                    ))}
                  </select>
                )}

                {/* Sort */}
                <select
                  value={sortBy}
                  onChange={e => setSortBy(e.target.value as "date" | "rank")}
                  className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm"
                >
                  <option value="date">Terbaru dulu</option>
                  <option value="rank">Peringkat</option>
                </select>

                {/* View mode */}
                <div className="flex rounded-lg border border-gray-300 overflow-hidden">
                  <button
                    onClick={() => setViewMode("cards")}
                    className={`px-3 py-1.5 text-sm ${viewMode === "cards" ? "bg-blue-600 text-white" : "text-gray-600 hover:bg-gray-50"}`}
                  >
                    Cards
                  </button>
                  <button
                    onClick={() => setViewMode("table")}
                    className={`px-3 py-1.5 text-sm ${viewMode === "table" ? "bg-blue-600 text-white" : "text-gray-600 hover:bg-gray-50"}`}
                  >
                    Tabel
                  </button>
                </div>
              </div>
            </div>

            {/* Loading state */}
            {loadingArts ? (
              <div className="text-center py-12 text-gray-400">Memuat artikel...</div>
            ) : articles.length === 0 ? (
              <div className="text-center py-12 text-gray-400">Tidak ada artikel.</div>
            ) : viewMode === "cards" ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {articles.map(art => (
                  <NewsCard key={art.article_id} article={art} />
                ))}
              </div>
            ) : (
              /* Table view */
              <div className="bg-white rounded-2xl shadow-sm border border-gray-200 overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-gray-50 border-b border-gray-200">
                      <tr>
                        <th className="text-left px-4 py-3 text-xs font-medium text-gray-500">#</th>
                        <th className="text-left px-4 py-3 text-xs font-medium text-gray-500">Judul</th>
                        <th className="text-left px-4 py-3 text-xs font-medium text-gray-500">Sumber</th>
                        <th className="text-left px-4 py-3 text-xs font-medium text-gray-500">Tanggal</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {articles.map(art => (
                        <tr key={art.article_id} className="hover:bg-gray-50">
                          <td className="px-4 py-3 text-gray-400">{art.rank}</td>
                          <td className="px-4 py-3">
                            <a
                              href={art.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-blue-600 hover:underline line-clamp-2"
                            >
                              {art.title}
                            </a>
                          </td>
                          <td className="px-4 py-3 text-gray-500 whitespace-nowrap text-xs">{art.source}</td>
                          <td className="px-4 py-3 text-gray-400 whitespace-nowrap text-xs">
                            {art.publish_date
                              ? new Date(art.publish_date).toLocaleDateString("id-ID", { day:"2-digit", month:"short", year:"numeric" })
                              : "-"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Pagination */}
            {totalPages > 1 && (
              <div className="flex items-center justify-center gap-2 mt-6">
                <button
                  onClick={() => fetchArticles(page - 1)}
                  disabled={page <= 1}
                  className="px-4 py-2 border border-gray-300 rounded-lg text-sm disabled:opacity-40 hover:bg-gray-50"
                >
                  ← Sebelumnya
                </button>
                <span className="text-sm text-gray-600">Hal {page} / {totalPages}</span>
                <button
                  onClick={() => fetchArticles(page + 1)}
                  disabled={page >= totalPages}
                  className="px-4 py-2 border border-gray-300 rounded-lg text-sm disabled:opacity-40 hover:bg-gray-50"
                >
                  Berikutnya →
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}