import { useState, useEffect, useMemo } from "react";
import { useRouter } from "next/router";
import Link from "next/link";
import DashboardLayout from "../components/DashboardLayout";
import {
  QueryChip,
  PlatformType,
  PLATFORM_SITES,
  buildQueriesFromChips,
  canSearch,
  newChipId,
  isPlatformType,
} from "../lib/queryBuilder";
import { PLATFORMS, PLATFORM_GROUPS, DIRECT_SCRAPE_SITES } from "../lib/platforms";
import { confirmAction } from "../lib/confirmToast";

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

const STATUS_STYLE: Record<string, string> = {
  pending:   "border-amber-500/30 bg-amber-500/10 text-amber-400",
  running:   "border-neon-cyan/30 bg-neon-cyan/10 text-neon-cyan",
  completed: "border-emerald-500/30 bg-emerald-500/10 text-emerald-400",
  cancelled: "border-slate-500/30 bg-slate-500/10 text-slate-400",
  error:     "border-red-500/30 bg-red-500/10 text-red-400",
};

const STATUS_LABELS: Record<string, string> = {
  pending: "Menunggu", running: "Running", completed: "Selesai",
  cancelled: "Batal", error: "Error",
};

const SEARCH_ENGINES = [
  { id: "google", label: "Google Chrome", color: "border-blue-500/40 bg-blue-500/10 text-blue-300" },
  { id: "bing", label: "Bing", color: "border-teal-500/40 bg-teal-500/10 text-teal-300" },
  { id: "duckduckgo", label: "DuckDuckGo", color: "border-orange-500/40 bg-orange-500/10 text-orange-300" },
] as const;

export default function NewsSearchPage() {
  const router = useRouter();
  const [chips, setChips] = useState<QueryChip[]>([]);
  const [maxArts, setMaxArts] = useState(100);
  const [fetchFT, setFetchFT] = useState(true);
  const [includeWayback, setIncludeWayback] = useState(true);
  const [searchEngines, setSearchEngines] = useState<string[]>(["google", "bing", "duckduckgo"]);
  const [chromeDork, setChromeDork] = useState(true);
  const [chromeKeyword, setChromeKeyword] = useState(true);
  const [loading, setLoading] = useState(false);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loadingJobs, setLoadingJobs] = useState(true);
  const [apiError, setApiError] = useState<string | null>(null);
  const [trendingTopics, setTrendingTopics] = useState<string[]>(["top", "indonesia"]);
  const [trendingPerspectives, setTrendingPerspectives] = useState(true);
  const [showTrending, setShowTrending] = useState(false);

  const built = useMemo(() => buildQueriesFromChips(chips), [chips]);
  const hasPlatform = (type: PlatformType) => chips.some(c => c.type === type);
  const [directScrape, setDirectScrape] = useState(true);
  const directSites = useMemo(
    () => chips
      .filter(c => isPlatformType(c.type) && DIRECT_SCRAPE_SITES.includes(c.type as PlatformType))
      .map(c => c.type as string),
    [chips]
  );
  const hasDirectSites = directSites.length > 0;

  useEffect(() => {
    const fetchJobs = async () => {
      try {
        const res = await fetch(`${API_BASE}/api/news/jobs`);
        if (!res.ok) throw new Error("offline");
        const json = await res.json();
        if (json.success) { setJobs(json.data.jobs || []); setApiError(null); }
      } catch {
        setApiError(`Backend offline · ${API_BASE}`);
      } finally {
        setLoadingJobs(false);
      }
    };
    fetchJobs();
    const interval = setInterval(fetchJobs, 5000);
    return () => clearInterval(interval);
  }, []);

  const addPlatform = (type: PlatformType) => {
    if (chips.some(c => c.type === type)) return;
    setChips(prev => [...prev, { id: newChipId(), type, value: type }]);
  };

  const addKeyword = () => {
    setChips(prev => [...prev, { id: newChipId(), type: "keyword", value: "" }]);
  };

  const updateKeyword = (id: string, value: string) => {
    setChips(prev => prev.map(c => c.id === id ? { ...c, value } : c));
  };

  const removeChip = (id: string) => {
    setChips(prev => prev.filter(c => c.id !== id));
  };

  const toggleEngine = (id: string) => {
    setSearchEngines(prev => {
      if (prev.includes(id)) {
        if (prev.length <= 1) return prev;
        return prev.filter(e => e !== id);
      }
      return [...prev, id];
    });
  };

  const handleSearch = async () => {
    if (!canSearch(chips)) return;
    const { platforms, keywords } = buildQueriesFromChips(chips);
    const validKeywords = keywords.filter(k => k.trim());
    if (platforms.length === 0 && validKeywords.length === 0) return;

    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/news/search/builder`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          platforms,
          keywords: validKeywords,
          max_articles: maxArts,
          fetch_full_text: fetchFT,
          include_wayback: includeWayback,
          search_engines: searchEngines,
          dork_engines: chromeDork && searchEngines.includes("google") ? ["google"] : [],
          chrome_dork: chromeDork,
          chrome_keyword: chromeKeyword,
          direct_scrape: directScrape && hasDirectSites,
          direct_sites: directSites,
        }),
      });
      const json = await res.json();
      if (json.success) router.push(`/news-results/${json.data.job_id}`);
      else alert("Gagal: " + json.message);
    } catch {
      alert(`Backend offline. Jalankan backend dulu (port 8001)`);
    } finally {
      setLoading(false);
    }
  };

  const handleTrending = async () => {
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/news/search/trending`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          region: "ID",
          topics: trendingTopics,
          include_perspectives: trendingPerspectives,
          max_articles: 300,
          fetch_full_text: fetchFT,
        }),
      });
      const json = await res.json();
      if (json.success) router.push(`/news-results/${json.data.job_id}`);
      else alert("Gagal: " + json.message);
    } catch {
      alert(`Backend offline. Jalankan backend dulu (port 8001)`);
    } finally {
      setLoading(false);
    }
  };

  const runningJobs = jobs.filter(j => j.status === "running" || j.status === "pending");
  const doneJobs = jobs.filter(j => ["completed", "cancelled", "error"].includes(j.status));

  return (
    <DashboardLayout
      title="Command Center"
      subtitle="Bangun query — platform + keyword, semua di-AND"
    >
      <div className="space-y-6">
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {[
            { label: "Active Jobs", value: runningJobs.length, color: "text-neon-cyan" },
            { label: "Completed", value: doneJobs.filter(j => j.status === "completed").length, color: "text-emerald-400" },
            { label: "Total Missions", value: jobs.length, color: "text-neon-purple" },
            { label: "API Status", value: apiError ? "OFFLINE" : "ONLINE", color: apiError ? "text-red-400" : "text-emerald-400" },
          ].map(s => (
            <div key={s.label} className="glass-panel p-4 text-center">
              <div className={`font-display text-2xl font-bold ${s.color}`}>{s.value}</div>
              <div className="text-[10px] font-mono text-slate-500 tracking-wider mt-1 uppercase">{s.label}</div>
            </div>
          ))}
        </div>

        {apiError && (
          <div className="glass-panel border-red-500/30 p-4 flex items-start gap-3">
            <span className="text-red-400 text-lg">⚠</span>
            <div>
              <p className="text-sm font-medium text-red-300">Backend Connection Failed</p>
              <p className="text-xs text-slate-400 mt-1 font-mono">{apiError}</p>
            </div>
          </div>
        )}

        <div className="glass-panel p-6 sm:p-8">
          <p className="text-xs text-slate-400 mb-5 pl-1 border-l-2 border-neon-cyan/30 ml-1">
            Tambah platform media sosial atau portal berita, lalu keyword sebanyak mungkin.
            Semua keyword di-AND. Tiap platform = pencarian dork terpisah (bukan OR).
          </p>

          {/* Tombol platform per kategori */}
          <div className="space-y-4 mb-5">
            {PLATFORM_GROUPS.map(group => (
              <div key={group.title}>
                <p className="text-[10px] font-mono text-slate-500 tracking-widest uppercase mb-2">{group.title}</p>
                <div className="flex flex-wrap gap-2">
                  {group.ids.map(id => {
                    const p = PLATFORMS[id];
                    const taken = hasPlatform(id);
                    return (
                      <button
                        key={id}
                        type="button"
                        onClick={() => addPlatform(id)}
                        disabled={taken}
                        className={`flex items-center gap-1.5 px-3 py-2 rounded-xl border text-xs font-medium transition-all
                          ${taken ? p.disabled : p.active}`}
                      >
                        <span className="text-base leading-none">+</span> {p.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
            <div>
              <p className="text-[10px] font-mono text-slate-500 tracking-widest uppercase mb-2">Keyword</p>
              <button
                type="button"
                onClick={addKeyword}
                className="flex items-center gap-1.5 px-3 py-2 rounded-xl border border-neon-purple/40 bg-neon-purple/10 text-purple-300 text-xs font-medium hover:bg-neon-purple/20 hover:scale-105 transition-all"
              >
                <span className="text-base leading-none">+</span> Keyword
              </button>
            </div>
          </div>

          {/* Chips */}
          <div className="min-h-[80px] rounded-xl border border-white/[0.06] bg-void-100/50 p-4 mb-5 space-y-2">
            {chips.length === 0 ? (
              <p className="text-xs font-mono text-slate-600 text-center py-4">
                Klik + platform atau + Keyword untuk mulai
              </p>
            ) : (
              chips.map(chip => {
                if (isPlatformType(chip.type)) {
                  const plat = chip.type;
                  return (
                    <div key={chip.id} className="flex items-center gap-2">
                      <span className={`status-badge ${PLATFORMS[plat].chip} uppercase text-[10px] tracking-wider`}>
                        ◉ {PLATFORMS[plat].label}
                      </span>
                      <span className="text-[10px] font-mono text-slate-600">site:{PLATFORM_SITES[plat]}</span>
                      <button onClick={() => removeChip(chip.id)} className="ml-auto text-slate-600 hover:text-red-400 text-xs px-2">×</button>
                    </div>
                  );
                }
                return (
                  <div key={chip.id} className="flex items-center gap-2">
                    <span className="text-[10px] font-mono text-neon-purple/60 w-16 flex-shrink-0">KEYWORD</span>
                    <input
                      type="text"
                      value={chip.value}
                      onChange={e => updateKeyword(chip.id, e.target.value)}
                      onKeyDown={e => e.key === "Enter" && handleSearch()}
                      placeholder='@username atau "kata kunci"'
                      className="input-futuristic flex-1 py-2 text-xs"
                    />
                    <button onClick={() => removeChip(chip.id)} className="text-slate-600 hover:text-red-400 text-lg px-1 leading-none">×</button>
                  </div>
                );
              })
            )}
          </div>

          {/* Preview query */}
          {(built.dorkQueries.length > 0 || built.regularQuery) && (
            <div className="mb-5 p-4 rounded-xl border border-neon-cyan/10 bg-neon-cyan/5 space-y-3">
              {built.dorkQueries.length > 0 && (
                <div>
                  <p className="text-[10px] font-mono text-neon-cyan/60 tracking-widest uppercase mb-2">
                    Sistem 1 — Chrome Dork (site:platform)
                  </p>
                  {built.dorkQueries.map((q, i) => (
                    <p key={i} className="text-xs font-mono text-slate-300 break-all mb-1">{q}</p>
                  ))}
                </div>
              )}
              {built.regularQuery && (
                <div>
                  <p className="text-[10px] font-mono text-purple-400/60 tracking-widest uppercase mb-2">
                    Sistem 2 — Chrome Keyword (tanpa site:) + Bing/DDG
                  </p>
                  <p className="text-xs font-mono text-slate-300 break-all">{built.regularQuery}</p>
                </div>
              )}
            </div>
          )}

          <div className="mb-5">
            <p className="text-[10px] font-mono text-slate-500 tracking-widest uppercase mb-2">Search Engines</p>
            <div className="space-y-2">
              {SEARCH_ENGINES.map(eng => {
                const active = searchEngines.includes(eng.id);
                return (
                  <div
                    key={eng.id}
                    className={`rounded-xl border transition-all
                      ${active ? eng.color : "border-white/10 bg-white/5 text-slate-500"}`}
                  >
                    <button
                      type="button"
                      onClick={() => toggleEngine(eng.id)}
                      className="w-full flex items-center gap-3 px-3 py-2 text-xs font-medium text-left"
                    >
                      {active ? "✓ " : ""}{eng.label}
                    </button>
                    {active && eng.id === "google" && (
                      <div className="px-3 pb-3 pt-0 space-y-1.5 border-t border-white/[0.06] mt-0">
                        <p className="text-[10px] font-mono text-slate-500 pt-2">Dua sistem Chrome (paralel):</p>
                        <label className="flex items-center gap-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={chromeDork}
                            onChange={e => setChromeDork(e.target.checked)}
                            className="accent-neon-cyan w-3.5 h-3.5 rounded"
                          />
                          <span className="text-[10px] font-mono text-slate-400">
                            Sistem 1 — Dork Playwright (site:platform)
                          </span>
                        </label>
                        <label className="flex items-center gap-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={chromeKeyword}
                            onChange={e => setChromeKeyword(e.target.checked)}
                            className="accent-neon-purple w-3.5 h-3.5 rounded"
                          />
                          <span className="text-[10px] font-mono text-slate-400">
                            Sistem 2 — Keyword saja (tanpa site:)
                          </span>
                        </label>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
            <p className="text-[10px] font-mono text-slate-600 mt-2">
              Chrome buka 2 tab terpisah: dork (site:) dan keyword biasa. Bing/DDG hanya keyword.
            </p>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-6">
            <div>
              <label className="block text-[10px] font-mono text-slate-500 tracking-widest uppercase mb-2">Max Results</label>
              <select value={maxArts} onChange={e => setMaxArts(Number(e.target.value))} className="select-futuristic">
                {[20, 50, 100, 200, 300, 500].map(n => <option key={n} value={n}>{n}</option>)}
              </select>
              <p className="text-[9px] font-mono text-slate-600 mt-1">Pagination otomatis per engine</p>
            </div>
            <label className="flex items-end gap-2 cursor-pointer pb-1">
              <input type="checkbox" checked={fetchFT} onChange={e => setFetchFT(e.target.checked)} className="accent-neon-cyan w-4 h-4 rounded" />
              <span className="text-xs text-slate-400">Full text</span>
            </label>
            <label className="flex items-end gap-2 cursor-pointer pb-1">
              <input type="checkbox" checked={includeWayback} onChange={e => setIncludeWayback(e.target.checked)} className="accent-neon-cyan w-4 h-4 rounded" />
              <span className="text-xs text-slate-400">Wayback</span>
            </label>
            <label className={`flex items-end gap-2 cursor-pointer pb-1 ${!hasDirectSites ? 'opacity-40' : ''}`}>
              <input
                type="checkbox"
                checked={directScrape && hasDirectSites}
                onChange={e => setDirectScrape(e.target.checked)}
                disabled={!hasDirectSites}
                className="accent-emerald-400 w-4 h-4 rounded"
              />
              <div>
                <span className="text-xs text-slate-400">Direct Scrape</span>
                {hasDirectSites && directScrape && (
                  <p className="text-[9px] font-mono text-emerald-400/60 mt-0.5">
                    {directSites.length} situs
                  </p>
                )}
                {!hasDirectSites && (
                  <p className="text-[9px] font-mono text-slate-600 mt-0.5">
                    Pilih platform berita
                  </p>
                )}
              </div>
            </label>
          </div>

          <div className="flex flex-col sm:flex-row gap-4">
            <button
              onClick={() => confirmAction("Apakah Anda yakin ingin memulai misi?", handleSearch)}
              disabled={loading || !canSearch(chips)}
              className="btn-neon flex-1 font-display tracking-wider text-sm uppercase"
            >
              {loading ? "◌ Initializing..." : "◎ Launch Mission"}
            </button>
            <button
              onClick={() => setShowTrending(!showTrending)}
              disabled={loading}
              className={`px-6 py-3 rounded-xl border font-display tracking-wider text-sm uppercase transition-all disabled:opacity-50 disabled:cursor-not-allowed ${
                showTrending
                  ? "border-orange-500/60 bg-orange-500/20 text-orange-300 shadow-lg shadow-orange-500/10"
                  : "border-orange-500/40 bg-orange-500/10 text-orange-400 hover:bg-orange-500/20 hover:scale-[1.02]"
              }`}
            >
              🔥 Trending
            </button>
          </div>

          {/* Trending Panel */}
          {showTrending && (
            <div className="mt-4 p-5 rounded-xl border border-orange-500/20 bg-orange-500/[0.03] space-y-4">
              <p className="text-[10px] font-mono text-orange-400/70 tracking-widest uppercase">Trending Scan — Google News Topics</p>
              <div className="flex flex-wrap gap-2">
                {[
                  { id: "top", label: "Top Stories" },
                  { id: "indonesia", label: "Indonesia" },
                  { id: "world", label: "World" },
                ].map(t => {
                  const active = trendingTopics.includes(t.id);
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setTrendingTopics(prev =>
                        active ? prev.filter(x => x !== t.id) : [...prev, t.id]
                      )}
                      className={`px-3 py-1.5 rounded-lg border text-xs font-medium transition-all ${
                        active
                          ? "border-orange-500/50 bg-orange-500/20 text-orange-300"
                          : "border-white/10 bg-white/[0.03] text-slate-500 hover:text-slate-300 hover:border-white/20"
                      }`}
                    >
                      {active ? "◉" : "○"} {t.label}
                    </button>
                  );
                })}
              </div>
              <div className="flex items-center gap-6">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={trendingPerspectives}
                    onChange={e => setTrendingPerspectives(e.target.checked)}
                    className="accent-orange-400 w-4 h-4 rounded"
                  />
                  <div>
                    <span className="text-xs text-slate-400">More Headlines & Perspectives</span>
                    <p className="text-[9px] font-mono text-slate-600">Klik setiap cluster untuk artikel tambahan</p>
                  </div>
                </label>
              </div>
              <button
                onClick={() => confirmAction(`Mulai Trending Scan (${trendingTopics.length} topik)?`, handleTrending)}
                disabled={loading || trendingTopics.length === 0}
                className="w-full px-6 py-3 rounded-xl border border-orange-500/40 bg-gradient-to-r from-orange-500/20 to-red-500/20 text-orange-300 font-display tracking-wider text-sm uppercase hover:from-orange-500/30 hover:to-red-500/30 hover:scale-[1.01] transition-all disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {loading ? "◌ Scanning..." : `🔥 Launch Trending Scan (${trendingTopics.length} topik)`}
              </button>
            </div>
          )}
        </div>

        {runningJobs.length > 0 && (
          <div className="glass-panel p-6">
            <h2 className="font-display text-sm font-semibold tracking-widest text-neon-cyan uppercase mb-4 flex items-center gap-2">
              <span className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-neon-cyan opacity-75" />
                <span className="relative inline-flex rounded-full h-2 w-2 bg-neon-cyan" />
              </span>
              Active Missions ({runningJobs.length})
            </h2>
            <div className="space-y-2">
              {runningJobs.map(job => (
                <Link key={job.job_id} href={`/news-results/${job.job_id}`}>
                  <div className="flex items-center justify-between p-3 rounded-xl border border-neon-cyan/10 bg-neon-cyan/5 hover:bg-neon-cyan/10 transition-colors cursor-pointer group">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className={`status-badge flex-shrink-0 ${STATUS_STYLE[job.status]}`}>{STATUS_LABELS[job.status]}</span>
                      <span className="text-sm text-slate-200 truncate font-mono">{job.query}</span>
                    </div>
                    <span className="text-neon-cyan opacity-0 group-hover:opacity-100 transition-opacity text-xs">→</span>
                  </div>
                </Link>
              ))}
            </div>
          </div>
        )}

        {doneJobs.length > 0 && (
          <div className="glass-panel p-6">
            <h2 className="font-display text-sm font-semibold tracking-widest text-slate-400 uppercase mb-4">Mission Log</h2>
            <div className="space-y-1">
              {doneJobs.slice(0, 15).map(job => (
                <div key={job.job_id} className="flex items-center gap-2 group">
                  <Link href={`/news-results/${job.job_id}`} className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 p-2.5 rounded-xl hover:bg-white/[0.03] transition-colors">
                      <span className={`status-badge flex-shrink-0 ${STATUS_STYLE[job.status]}`}>{STATUS_LABELS[job.status]}</span>
                      <span className="text-sm text-slate-300 truncate font-mono">{job.query}</span>
                      <span className="text-[10px] text-slate-600 flex-shrink-0 ml-auto font-mono">{job.total_fetched} hits</span>
                    </div>
                  </Link>
                  <button
                    onClick={(e) => {
                      e.preventDefault();
                      confirmAction("Hapus misi ini?", async () => {
                        await fetch(`${API_BASE}/api/news/jobs/${job.job_id}`, { method: "DELETE" });
                        setJobs(prev => prev.filter(j => j.job_id !== job.job_id));
                      });
                    }}
                    className="text-[10px] text-slate-600 hover:text-red-400 px-2 py-1 opacity-0 group-hover:opacity-100 transition-all font-mono"
                  >
                    DEL
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {loadingJobs && jobs.length === 0 && (
          <p className="text-center text-xs font-mono text-slate-600 animate-pulse">LOADING MISSION DATA...</p>
        )}
      </div>
    </DashboardLayout>
  );
}
