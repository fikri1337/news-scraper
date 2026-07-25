import {
  PlatformType,
  PLATFORM_SITES,
  PLATFORM_TYPES,
} from "./platforms";

export type { PlatformType } from "./platforms";
export { PLATFORM_SITES, PLATFORM_GROUPS, PLATFORMS, DIRECT_SCRAPE_SITES } from "./platforms";

export type ChipType = PlatformType | "keyword";

export interface QueryChip {
  id: string;
  type: ChipType;
  value: string;
}

export function isPlatformType(type: ChipType): type is PlatformType {
  return PLATFORM_TYPES.includes(type as PlatformType);
}

/** Format satu keyword untuk dork — selalu quoted agar AND di Google */
export function formatKeywordTerm(kw: string): string {
  const clean = kw.trim().replace(/"/g, "");
  if (!clean) return "";
  return `"${clean}"`;
}

/** Bangun satu dork string: site + semua keyword (AND) */
export function buildDorkQuery(platform: PlatformType, keywords: string[]): string {
  const terms = keywords.map(formatKeywordTerm).filter(Boolean);
  return [`site:${PLATFORM_SITES[platform]}`, ...terms].join(" ");
}

/** Bangun query keyword biasa (tanpa site:) */
export function buildRegularQuery(keywords: string[]): string {
  return keywords.map(formatKeywordTerm).filter(Boolean).join(" ");
}

/** Bangun semua dork query dari chips — tiap platform = query terpisah, keyword di-AND */
export function buildQueriesFromChips(chips: QueryChip[]): {
  platforms: PlatformType[];
  keywords: string[];
  dorkQueries: string[];
  regularQuery: string | null;
  newsQuery: string | null;
} {
  const platforms = chips
    .filter(c => isPlatformType(c.type))
    .map(c => c.type as PlatformType);

  const keywords = chips
    .filter(c => c.type === "keyword" && c.value.trim())
    .map(c => c.value.trim());

  const uniquePlatforms = [...new Set(platforms)];
  const regularQuery = keywords.length > 0 ? buildRegularQuery(keywords) : null;

  if (uniquePlatforms.length > 0) {
    const dorkQueries = uniquePlatforms.map(p => buildDorkQuery(p, keywords));
    return { platforms: uniquePlatforms, keywords, dorkQueries, regularQuery, newsQuery: null };
  }

  if (keywords.length > 0) {
    return {
      platforms: [],
      keywords,
      dorkQueries: [],
      regularQuery,
      newsQuery: regularQuery,
    };
  }

  return { platforms: [], keywords: [], dorkQueries: [], regularQuery: null, newsQuery: null };
}

export function newChipId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
}

export function canSearch(chips: QueryChip[]): boolean {
  const { dorkQueries, newsQuery } = buildQueriesFromChips(chips);
  return dorkQueries.length > 0 || !!newsQuery;
}
