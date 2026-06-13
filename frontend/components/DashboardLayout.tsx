import Link from "next/link";
import { ReactNode } from "react";

interface Props {
  children: ReactNode;
  title?: string;
  subtitle?: string;
  activeNav?: "search" | "results";
  rightSlot?: ReactNode;
}

export default function DashboardLayout({
  children,
  title,
  subtitle,
  activeNav = "search",
  rightSlot,
}: Props) {
  return (
    <div className="min-h-screen bg-void relative overflow-hidden">
      {/* Ambient background */}
      <div className="fixed inset-0 bg-mesh pointer-events-none" />
      <div className="fixed inset-0 grid-bg opacity-40 pointer-events-none animate-grid-move" />

      {/* Floating orbs */}
      <div className="fixed top-20 -left-32 w-96 h-96 rounded-full bg-neon-purple/10 blur-[120px] pointer-events-none animate-float" />
      <div className="fixed bottom-20 -right-32 w-96 h-96 rounded-full bg-neon-cyan/10 blur-[120px] pointer-events-none animate-float" style={{ animationDelay: "3s" }} />

      {/* Navbar */}
      <nav className="relative z-50 border-b border-white/[0.06] bg-void/60 backdrop-blur-2xl">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 py-4 flex items-center gap-4">
          <Link href="/news-search" className="flex items-center gap-3 group">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-neon-cyan to-neon-purple flex items-center justify-center shadow-neon-sm group-hover:shadow-neon transition-shadow">
              <svg className="w-5 h-5 text-void" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z" />
              </svg>
            </div>
            <div>
              <span className="font-display font-bold text-sm tracking-widest text-white uppercase">
                Nexus<span className="text-neon-cyan">Scrape</span>
              </span>
              <span className="block text-[10px] text-slate-500 tracking-wider">INTEL DASHBOARD v2</span>
            </div>
          </Link>

          <div className="hidden sm:flex items-center gap-1 ml-6">
            <Link
              href="/news-search"
              className={activeNav === "search"
                ? "px-3 py-1.5 rounded-lg text-xs font-medium text-neon-cyan bg-neon-cyan/10 border border-neon-cyan/20"
                : "px-3 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-slate-200 hover:bg-white/5 transition-colors"}
            >
              Command Center
            </Link>
          </div>

          <div className="ml-auto flex items-center gap-3">
            <div className="hidden md:flex items-center gap-2 px-3 py-1.5 rounded-full border border-emerald-500/20 bg-emerald-500/5">
              <span className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-400" />
              </span>
              <span className="text-[10px] font-mono text-emerald-400 tracking-wider">SYSTEM ONLINE</span>
            </div>
            {rightSlot}
          </div>
        </div>
      </nav>

      {/* Page header */}
      {(title || subtitle) && (
        <div className="relative z-10 max-w-6xl mx-auto px-4 sm:px-6 pt-8 pb-2">
          {title && (
            <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-wide text-white">
              {title}
            </h1>
          )}
          {subtitle && (
            <p className="mt-1 text-sm text-slate-400 max-w-2xl">{subtitle}</p>
          )}
        </div>
      )}

      {/* Content */}
      <main className="relative z-10 max-w-6xl mx-auto px-4 sm:px-6 py-6 pb-16">
        {children}
      </main>

      {/* Footer */}
      <footer className="relative z-10 border-t border-white/[0.04] py-4 text-center">
        <p className="text-[10px] font-mono text-slate-600 tracking-widest">
          NEXUS SCRAPE · GOOGLE DORK · IG · TIKTOK · MULTI-SOURCE
        </p>
      </footer>
    </div>
  );
}
