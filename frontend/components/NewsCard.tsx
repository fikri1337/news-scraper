// components/NewsCard.tsx
// Komponen card untuk menampilkan satu artikel berita

import { useState } from "react";

const SOURCE_ICONS: Record<string, string> = {
  google_rss:             "🔍",
  bing:                   "🌐",
  newsapi:                "📰",
  gnews_api:              "📡",
  playwright:             "🌍",
  google_rss_trending:    "🔥",
};

const SOURCE_LABELS: Record<string, string> = {
  google_rss:             "Google News",
  bing:                   "Bing News",
  newsapi:                "NewsAPI",
  gnews_api:              "GNews",
  playwright:             "Google (browser)",
  google_rss_trending:    "Trending",
};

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
}

interface Props {
  article: Article;
}

function formatDate(isoDate: string): string {
  if (!isoDate) return "";
  try {
    const d = new Date(isoDate);
    const now = new Date();
    const diff = Math.floor((now.getTime() - d.getTime()) / 1000);
    if (diff < 60)          return `${diff} detik lalu`;
    if (diff < 3600)        return `${Math.floor(diff / 60)} menit lalu`;
    if (diff < 86400)       return `${Math.floor(diff / 3600)} jam lalu`;
    if (diff < 86400 * 7)   return `${Math.floor(diff / 86400)} hari lalu`;
    return d.toLocaleDateString("id-ID", { day: "2-digit", month: "short", year: "numeric" });
  } catch {
    return isoDate;
  }
}

export default function NewsCard({ article }: Props) {
  const [expanded, setExpanded] = useState(false);

  const srcIcon  = SOURCE_ICONS[article.source_type]  || "📄";
  const srcLabel = SOURCE_LABELS[article.source_type] || article.source;

  return (
    <div className="bg-white rounded-2xl shadow-sm border border-gray-200 overflow-hidden hover:shadow-md transition-shadow">
      {/* Image (jika ada) */}
      {article.image_url && (
        <div className="w-full h-36 bg-gray-100 overflow-hidden">
          <img
            src={article.image_url}
            alt=""
            className="w-full h-full object-cover"
            onError={e => { (e.target as HTMLImageElement).style.display = "none"; }}
          />
        </div>
      )}

      <div className="p-4">
        {/* Source + Date */}
        <div className="flex items-center justify-between mb-2">
          <div className="flex items-center gap-1.5">
            <span className="text-xs">{srcIcon}</span>
            <span className="text-xs text-gray-500 font-medium">{article.source || srcLabel}</span>
            {article.sub_query && (
              <span className="text-xs bg-amber-100 text-amber-600 px-1.5 py-0.5 rounded">
                {article.sub_query}
              </span>
            )}
          </div>
          <span className="text-xs text-gray-400">{formatDate(article.publish_date)}</span>
        </div>

        {/* Title */}
        <a
          href={article.url}
          target="_blank"
          rel="noopener noreferrer"
          className="block text-sm font-semibold text-gray-900 hover:text-blue-600 leading-snug mb-2 line-clamp-3"
        >
          {article.title}
        </a>

        {/* Summary */}
        {article.summary && (
          <p className="text-xs text-gray-500 line-clamp-2 mb-3 leading-relaxed">
            {article.summary}
          </p>
        )}

        {/* Author */}
        {article.author && (
          <p className="text-xs text-gray-400 mb-3">✍️ {article.author}</p>
        )}

        {/* Full text preview */}
        {article.full_text_len > 0 && (
          <div className="mt-2">
            <button
              onClick={() => setExpanded(v => !v)}
              className="text-xs text-blue-500 hover:text-blue-700 flex items-center gap-1"
            >
              {expanded ? "▲ Sembunyikan" : `▼ Full text (${article.full_text_len.toLocaleString()} chars)`}
            </button>
            {expanded && article.full_text && (
              <div className="mt-2 text-xs text-gray-600 leading-relaxed bg-gray-50 rounded-lg p-3 max-h-48 overflow-y-auto">
                {article.full_text.slice(0, 2000)}
                {article.full_text.length > 2000 && (
                  <span className="text-gray-400"> ... [terpotong]</span>
                )}
              </div>
            )}
          </div>
        )}

        {/* Footer */}
        <div className="flex items-center justify-between mt-3 pt-3 border-t border-gray-100">
          <span className="text-xs text-gray-400">#{article.rank}</span>
          <a
            href={article.url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs text-blue-600 hover:underline flex items-center gap-1"
          >
            Baca artikel ↗
          </a>
        </div>
      </div>
    </div>
  );
}