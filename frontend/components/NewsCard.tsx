import { useState } from "react";

const SOURCE_LABELS: Record<string, string> = {
  google_rss: "Google News",
  bing: "Bing",
  newsapi: "NewsAPI",
  gnews_api: "GNews",
  playwright: "Browser",
  playwright_dork: "Dork",
  serpapi_dork: "SerpAPI",
  dork: "Dork",
  wayback: "Archive",
  google_rss_trending: "Trending (RSS)",
  google_news_trending: "Trending",
  dork_google: "Google Dork",
  web_google: "Google",
  web_bing: "Bing",
  web_duckduckgo: "DuckDuckGo",
  direct_kompas: "Kompas",
  direct_tempo: "Tempo",
  direct_mediaindonesia: "Media Indonesia",
  direct_bisnis: "Bisnis",
  direct_kontan: "Kontan",
  direct_katadata: "Katadata",
  direct_antaranews: "Antara",
  direct_jakartapost: "Jakarta Post",
};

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
}

interface Props {
  article: Article;
}

function formatDate(isoDate: string): string {
  if (!isoDate) return "—";
  try {
    const d = new Date(isoDate);
    const diff = Math.floor((Date.now() - d.getTime()) / 1000);
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    if (diff < 86400 * 7) return `${Math.floor(diff / 86400)}d ago`;
    return d.toLocaleDateString("id-ID", { day: "2-digit", month: "short" });
  } catch {
    return isoDate;
  }
}

export default function NewsCard({ article }: Props) {
  const [expanded, setExpanded] = useState(false);
  const srcLabel = SOURCE_LABELS[article.source_type] || article.source;

  return (
    <article className="glass-panel group hover:border-neon-cyan/20 transition-all duration-300 hover:shadow-neon">
      {article.image_url && (
        <div className="relative h-36 overflow-hidden">
          <img
            src={article.image_url}
            alt=""
            className="w-full h-full object-cover opacity-80 group-hover:opacity-100 group-hover:scale-105 transition-all duration-500"
            onError={e => { (e.target as HTMLImageElement).style.display = "none"; }}
          />
          <div className="absolute inset-0 bg-gradient-to-t from-void via-transparent to-transparent" />
        </div>
      )}

      <div className="relative p-5">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="status-badge border-neon-purple/30 bg-neon-purple/10 text-neon-purple">
              {srcLabel}
            </span>
            {article.sub_query && (
              <span className="status-badge border-amber-500/30 bg-amber-500/10 text-amber-400 text-[10px]">
                {article.sub_query}
              </span>
            )}
          </div>
          <span className="text-[10px] font-mono text-slate-500">{formatDate(article.publish_date)}</span>
        </div>

        <a
          href={article.url}
          target="_blank"
          rel="noopener noreferrer"
          className="block font-semibold text-sm text-slate-100 hover:text-neon-cyan leading-snug mb-2 line-clamp-3 transition-colors"
        >
          {article.title}
        </a>

        {article.summary && (
          <p className="text-xs text-slate-400 line-clamp-2 mb-3 leading-relaxed">{article.summary}</p>
        )}

        {article.author && (
          <p className="text-[10px] font-mono text-slate-500 mb-3">@{article.author.replace(/^@/, "")}</p>
        )}

        {article.full_text_len > 0 && (
          <div className="mt-2">
            <button
              onClick={() => setExpanded(v => !v)}
              className="text-xs text-neon-cyan/80 hover:text-neon-cyan font-mono flex items-center gap-1 transition-colors"
            >
              {expanded ? "▲ COLLAPSE" : `▼ FULL TEXT · ${article.full_text_len.toLocaleString()} chars`}
            </button>
            {expanded && article.full_text && (
              <div className="mt-2 text-xs text-slate-400 leading-relaxed bg-void-100/80 border border-white/5 rounded-xl p-3 max-h-48 overflow-y-auto font-mono">
                {article.full_text.slice(0, 2000)}
                {article.full_text.length > 2000 && <span className="text-slate-600"> …truncated</span>}
              </div>
            )}
          </div>
        )}

        <div className="flex items-center justify-between mt-4 pt-3 border-t border-white/[0.06]">
          <span className="text-[10px] font-mono text-slate-600">#{String(article.rank).padStart(3, "0")}</span>
          <a
            href={article.url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs font-medium text-neon-cyan hover:text-white flex items-center gap-1 transition-colors"
          >
            OPEN ↗
          </a>
        </div>
      </div>
    </article>
  );
}
