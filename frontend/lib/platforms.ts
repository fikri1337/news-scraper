export type PlatformCategory = "social" | "news_general" | "news_business" | "news_official" | "news_intl";

export interface PlatformDef {
  site: string;
  label: string;
  category: PlatformCategory;
  active: string;
  disabled: string;
  chip: string;
}

export const PLATFORMS = {
  instagram: {
    site: "instagram.com",
    label: "Instagram",
    category: "social",
    active: "border-pink-500/40 bg-pink-500/10 text-pink-300 hover:bg-pink-500/20 hover:scale-105",
    disabled: "border-pink-500/20 bg-pink-500/5 text-pink-500/40 cursor-not-allowed",
    chip: "border-pink-500/40 bg-pink-500/10 text-pink-300",
  },
  tiktok: {
    site: "tiktok.com",
    label: "TikTok",
    category: "social",
    active: "border-cyan-500/40 bg-cyan-500/10 text-cyan-300 hover:bg-cyan-500/20 hover:scale-105",
    disabled: "border-cyan-500/20 bg-cyan-500/5 text-cyan-500/40 cursor-not-allowed",
    chip: "border-cyan-500/40 bg-cyan-500/10 text-cyan-300",
  },
  twitter: {
    site: "twitter.com",
    label: "Twitter / X",
    category: "social",
    active: "border-sky-500/40 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20 hover:scale-105",
    disabled: "border-sky-500/20 bg-sky-500/5 text-sky-500/40 cursor-not-allowed",
    chip: "border-sky-500/40 bg-sky-500/10 text-sky-300",
  },
  facebook: {
    site: "facebook.com",
    label: "Facebook",
    category: "social",
    active: "border-indigo-500/40 bg-indigo-500/10 text-indigo-300 hover:bg-indigo-500/20 hover:scale-105",
    disabled: "border-indigo-500/20 bg-indigo-500/5 text-indigo-500/40 cursor-not-allowed",
    chip: "border-indigo-500/40 bg-indigo-500/10 text-indigo-300",
  },
  kompas: {
    site: "kompas.com",
    label: "Kompas",
    category: "news_general",
    active: "border-red-500/40 bg-red-500/10 text-red-300 hover:bg-red-500/20 hover:scale-105",
    disabled: "border-red-500/20 bg-red-500/5 text-red-500/40 cursor-not-allowed",
    chip: "border-red-500/40 bg-red-500/10 text-red-300",
  },
  tempo: {
    site: "tempo.co",
    label: "Tempo",
    category: "news_general",
    active: "border-orange-500/40 bg-orange-500/10 text-orange-300 hover:bg-orange-500/20 hover:scale-105",
    disabled: "border-orange-500/20 bg-orange-500/5 text-orange-500/40 cursor-not-allowed",
    chip: "border-orange-500/40 bg-orange-500/10 text-orange-300",
  },
  mediaindonesia: {
    site: "mediaindonesia.com",
    label: "Media Indonesia",
    category: "news_general",
    active: "border-rose-500/40 bg-rose-500/10 text-rose-300 hover:bg-rose-500/20 hover:scale-105",
    disabled: "border-rose-500/20 bg-rose-500/5 text-rose-500/40 cursor-not-allowed",
    chip: "border-rose-500/40 bg-rose-500/10 text-rose-300",
  },
  bisnis: {
    site: "bisnis.com",
    label: "Bisnis Indonesia",
    category: "news_business",
    active: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20 hover:scale-105",
    disabled: "border-emerald-500/20 bg-emerald-500/5 text-emerald-500/40 cursor-not-allowed",
    chip: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300",
  },
  kontan: {
    site: "kontan.co.id",
    label: "Kontan",
    category: "news_business",
    active: "border-lime-500/40 bg-lime-500/10 text-lime-300 hover:bg-lime-500/20 hover:scale-105",
    disabled: "border-lime-500/20 bg-lime-500/5 text-lime-500/40 cursor-not-allowed",
    chip: "border-lime-500/40 bg-lime-500/10 text-lime-300",
  },
  katadata: {
    site: "katadata.co.id",
    label: "Katadata",
    category: "news_business",
    active: "border-teal-500/40 bg-teal-500/10 text-teal-300 hover:bg-teal-500/20 hover:scale-105",
    disabled: "border-teal-500/20 bg-teal-500/5 text-teal-500/40 cursor-not-allowed",
    chip: "border-teal-500/40 bg-teal-500/10 text-teal-300",
  },
  antaranews: {
    site: "antaranews.com",
    label: "Antara News",
    category: "news_official",
    active: "border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20 hover:scale-105",
    disabled: "border-amber-500/20 bg-amber-500/5 text-amber-500/40 cursor-not-allowed",
    chip: "border-amber-500/40 bg-amber-500/10 text-amber-300",
  },
  jakartapost: {
    site: "jakartapost.com",
    label: "Jakarta Post",
    category: "news_intl",
    active: "border-violet-500/40 bg-violet-500/10 text-violet-300 hover:bg-violet-500/20 hover:scale-105",
    disabled: "border-violet-500/20 bg-violet-500/5 text-violet-500/40 cursor-not-allowed",
    chip: "border-violet-500/40 bg-violet-500/10 text-violet-300",
  },
} as const satisfies Record<string, PlatformDef>;

export type PlatformType = keyof typeof PLATFORMS;

export const PLATFORM_TYPES = Object.keys(PLATFORMS) as PlatformType[];

export const PLATFORM_SITES: Record<PlatformType, string> = Object.fromEntries(
  PLATFORM_TYPES.map(id => [id, PLATFORMS[id].site])
) as Record<PlatformType, string>;

export const PLATFORM_GROUPS: { title: string; ids: PlatformType[] }[] = [
  {
    title: "Sosial Media",
    ids: ["instagram", "tiktok", "twitter", "facebook"],
  },
  {
    title: "Berita Umum & Nasional",
    ids: ["kompas", "tempo", "mediaindonesia"],
  },
  {
    title: "Ekonomi, Bisnis & Keuangan",
    ids: ["bisnis", "kontan", "katadata"],
  },
  {
    title: "Berita Resmi Pemerintah",
    ids: ["antaranews"],
  },
  {
    title: "Internasional (EN)",
    ids: ["jakartapost"],
  },
];

/** Platform IDs yang mendukung direct scraping (langsung ke search endpoint situs) */
export const DIRECT_SCRAPE_SITES: PlatformType[] = [
  "kompas", "tempo", "mediaindonesia",
  "bisnis", "kontan", "katadata",
  "antaranews", "jakartapost",
];
