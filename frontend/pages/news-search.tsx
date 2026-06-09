// pages/news-search.tsx
// Halaman search berita — form keyword / issue + job list

import { useState, useEffect } from "react";
import { useRouter } from "next/router";
import Link from "next/link";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8001";

interface Job {
  job_id: string;
  mode: string;
  query: string;
  status: string;
  total_fetched: number;
  sources_used: string[];
  created_at: string;
  updated_at: string;
  error: string | null;
}

const STATUS_COLORS: Record<string, string> = {
  pending:   "bg-yellow-100 text-yellow-800",
  running:   "bg-blue-100 text-blue-800",
  completed: "bg-green-100 text-green-800",
  cancelled: "bg-gray-100 text-gray-700",
  error:     "bg-red-100 text-red-800",
};

const STATUS_LABELS: Record<string, string> = {
  pending:   "Menunggu",
  running:   "Sedang berjalan...",
  completed: "Selesai",
  cancelled: "Dibatalkan",
  error:     "Error",
};

export default function NewsSearchPage() {
  const router  = useRouter();
  const [tab,   setTab]   = useState<"keyword" | "issue" | "trending">("keyword");
  const [query, setQuery] = useState("");
  const [maxArts, setMaxArts]           = useState(200);
  const [usePW,   setUsePW]             = useState(false);
  const [fetchFT, setFetchFT]           = useState(false);
  const [loading, setLoading]           = useState(false);
  const [jobs,    setJobs]              = useState<Job[]>([]);
  const [loadingJobs, setLoadingJobs]   = useState(true);

  // Poll job list tiap 5 detik
  useEffect(() => {
    const fetchJobs = async () => {
      try {
        const res  = await fetch(`${API_BASE}/api/news/jobs`);
        const json = await res.json();
        if (json.success) setJobs(json.data.jobs || []);
      } catch {
        // silent
      } finally {
        setLoadingJobs(false);
      }
    };
    fetchJobs();
    const interval = setInterval(fetchJobs, 5000);
    return () => clearInterval(interval);
  }, []);

  const handleSearch = async () => {
    if (!query.trim() && tab !== "trending") return;
    setLoading(true);

    try {
      let endpoint = "";
      let body: Record<string, unknown> = {};

      if (tab === "keyword") {
        endpoint = "/api/news/search/keyword";
        body = { keyword: query, max_articles: maxArts, use_playwright: usePW, fetch_full_text: fetchFT };
      } else if (tab === "issue") {
        endpoint = "/api/news/search/issue";
        body = { issue: query, max_articles: maxArts, use_playwright: usePW, fetch_full_text: fetchFT };
      } else {
        endpoint = "/api/news/search/trending";
        body = { region: "ID" };
      }

      const res  = await fetch(`${API_BASE}${endpoint}`, {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify(body),
      });
      const json = await res.json();

      if (json.success) {
        const jobId = json.data.job_id;
        router.push(`/news-results/${jobId}`);
      } else {
        alert("Gagal: " + json.message);
      }
    } catch (e) {
      alert("Error: " + e);
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async (jobId: string, e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (!confirm("Hapus job ini?")) return;
    await fetch(`${API_BASE}/api/news/jobs/${jobId}`, { method: "DELETE" });
    setJobs(prev => prev.filter(j => j.job_id !== jobId));
  };

  const handleCancel = async (jobId: string, e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    await fetch(`${API_BASE}/api/news/jobs/${jobId}/cancel`, { method: "POST" });
    setJobs(prev => prev.map(j => j.job_id === jobId ? { ...j, status: "cancelled" } : j));
  };

  const runningJobs  = jobs.filter(j => j.status === "running" || j.status === "pending");
  const doneJobs     = jobs.filter(j => j.status === "completed" || j.status === "cancelled" || j.status === "error");

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Navbar */}
      <nav className="bg-white border-b border-gray-200 px-6 py-4 flex items-center gap-4">
        <span className="text-xl font-semibold text-gray-800">📰 News Scraper</span>
        <Link href="/news-search" className="text-blue-600 text-sm hover:underline ml-4">Search</Link>
        <Link href="/"            className="text-gray-500 text-sm hover:underline">← IG Scraper</Link>
      </nav>

      <div className="max-w-4xl mx-auto px-4 py-8 space-y-8">

        {/* Search Card */}
        <div className="bg-white rounded-2xl shadow-sm border border-gray-200 p-6">
          <h1 className="text-2xl font-bold text-gray-900 mb-1">Cari Berita</h1>
          <p className="text-sm text-gray-500 mb-6">
            Scraping dari Google News RSS, Bing News, NewsAPI, dan GNews secara paralel.
          </p>

          {/* Tab Mode */}
          <div className="flex gap-2 mb-5">
            {(["keyword", "issue", "trending"] as const).map(t => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                  tab === t
                    ? "bg-blue-600 text-white"
                    : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                }`}
              >
                {t === "keyword"  ? "🔑 Keyword"   : ""}
                {t === "issue"    ? "📰 Issue/Topik": ""}
                {t === "trending" ? "🔥 Trending"   : ""}
              </button>
            ))}
          </div>

          {/* Mode descriptions */}
          {tab === "keyword" && (
            <p className="text-xs text-gray-500 mb-4 bg-blue-50 rounded-lg p-3">
              <strong>Keyword</strong> — search persis sesuai kata kunci. Contoh: "kenaikan harga BBM", "pilkada Pekanbaru 2024"
            </p>
          )}
          {tab === "issue" && (
            <p className="text-xs text-gray-500 mb-4 bg-amber-50 rounded-lg p-3">
              <strong>Issue</strong> — search topik luas, otomatis expand ke sub-keyword. Contoh: "pemilu", "ekonomi Indonesia", "korupsi"
            </p>
          )}
          {tab === "trending" && (
            <p className="text-xs text-gray-500 mb-4 bg-green-50 rounded-lg p-3">
              <strong>Trending</strong> — ambil top stories dari Google News Indonesia tanpa keyword.
            </p>
          )}

          {/* Input */}
          {tab !== "trending" && (
            <div className="mb-4">
              <label className="block text-sm font-medium text-gray-700 mb-1">
                {tab === "keyword" ? "Keyword" : "Issue / Topik"}
              </label>
              <input
                type="text"
                value={query}
                onChange={e => setQuery(e.target.value)}
                onKeyDown={e => e.key === "Enter" && handleSearch()}
                placeholder={tab === "keyword" ? "Contoh: banjir Jakarta 2025" : "Contoh: pemilu 2024"}
                className="w-full border border-gray-300 rounded-lg px-4 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
          )}

          {/* Options */}
          <div className="grid grid-cols-2 md:grid-cols-3 gap-4 mb-5">
            {tab !== "trending" && (
              <div>
                <label className="block text-xs font-medium text-gray-600 mb-1">Max Artikel</label>
                <select
                  value={maxArts}
                  onChange={e => setMaxArts(Number(e.target.value))}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm"
                >
                  <option value={50}>50</option>
                  <option value={100}>100</option>
                  <option value={200}>200</option>
                  <option value={300}>300</option>
                  <option value={500}>500</option>
                </select>
              </div>
            )}

            <div className="flex items-end">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={usePW}
                  onChange={e => setUsePW(e.target.checked)}
                  className="w-4 h-4 rounded"
                />
                <span className="text-sm text-gray-700">Playwright mode</span>
              </label>
            </div>

            <div className="flex items-end">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={fetchFT}
                  onChange={e => setFetchFT(e.target.checked)}
                  className="w-4 h-4 rounded"
                />
                <span className="text-sm text-gray-700">Fetch full text</span>
              </label>
            </div>
          </div>

          <button
            onClick={handleSearch}
            disabled={loading || (tab !== "trending" && !query.trim())}
            className="w-full bg-blue-600 text-white py-3 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          >
            {loading ? "Memulai job..." : tab === "trending" ? "🔥 Ambil Trending" : "🔍 Cari Berita"}
          </button>
        </div>

        {/* Running Jobs */}
        {runningJobs.length > 0 && (
          <div className="bg-white rounded-2xl shadow-sm border border-gray-200 p-6">
            <h2 className="text-lg font-semibold text-gray-800 mb-4 flex items-center gap-2">
              <span className="relative flex h-3 w-3">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-blue-400 opacity-75"></span>
                <span className="relative inline-flex rounded-full h-3 w-3 bg-blue-500"></span>
              </span>
              Job Berjalan ({runningJobs.length})
            </h2>
            <div className="space-y-3">
              {runningJobs.map(job => (
                <Link key={job.job_id} href={`/news-results/${job.job_id}`}>
                  <div className="flex items-center justify-between p-3 rounded-lg border border-blue-100 bg-blue-50 hover:bg-blue-100 transition-colors cursor-pointer">
                    <div>
                      <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${STATUS_COLORS[job.status]}`}>
                        {STATUS_LABELS[job.status]}
                      </span>
                      <span className="ml-2 text-sm font-medium text-gray-800">{job.query}</span>
                      <span className="ml-2 text-xs text-gray-500">({job.mode})</span>
                    </div>
                    <button
                      onClick={e => handleCancel(job.job_id, e)}
                      className="text-xs text-red-500 hover:text-red-700 px-2 py-1 rounded hover:bg-red-50"
                    >
                      Batal
                    </button>
                  </div>
                </Link>
              ))}
            </div>
          </div>
        )}

        {/* History */}
        {doneJobs.length > 0 && (
          <div className="bg-white rounded-2xl shadow-sm border border-gray-200 p-6">
            <h2 className="text-lg font-semibold text-gray-800 mb-4">Riwayat Job</h2>
            <div className="space-y-2">
              {doneJobs.slice(0, 20).map(job => (
                <div key={job.job_id} className="flex items-center justify-between">
                  <Link href={`/news-results/${job.job_id}`} className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 p-2 rounded-lg hover:bg-gray-50 transition-colors">
                      <span className={`text-xs px-2 py-0.5 rounded-full font-medium flex-shrink-0 ${STATUS_COLORS[job.status]}`}>
                        {STATUS_LABELS[job.status]}
                      </span>
                      <span className="text-sm font-medium text-gray-800 truncate">{job.query}</span>
                      <span className="text-xs text-gray-400 flex-shrink-0">
                        {job.total_fetched} artikel · {job.mode}
                      </span>
                    </div>
                  </Link>
                  <button
                    onClick={e => handleDelete(job.job_id, e)}
                    className="ml-2 text-xs text-gray-400 hover:text-red-500 px-2 py-1 rounded hover:bg-red-50 flex-shrink-0"
                  >
                    Hapus
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {loadingJobs && (
          <p className="text-center text-sm text-gray-400">Memuat riwayat job...</p>
        )}
      </div>
    </div>
  );
}