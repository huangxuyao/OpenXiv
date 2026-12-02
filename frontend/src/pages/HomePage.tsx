import type { libraryMessages } from "../i18n/library";
import { localizeError } from "../i18n/errors";
import { useI18n } from "../i18n";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUpFromLine, ChevronLeft, ChevronRight, CloudOff, FileSearch, LoaderCircle, RefreshCw, Search, X } from "lucide-react";
import { loadCached, useCachedQuery } from "../api/cache";
import type { Feed, FeedItem, UrlImport } from "../types";
import { normalizeArxiv } from "../api/arxiv";
import HfHistory, { hfQuery, type HfFilter } from "../components/HfHistory";
import { collectable } from "../api/collections";
import PaperCard from "../components/PaperCard";

export type Tab = "alpha" | "hf";
const tabs = [["alpha", "library.alphaTab"], ["hf", "library.hfTab"]] as const;
const sorts = { Hot: "library.hot", Likes: "library.likes", Views: "library.viewCount" } as const;
const intervals = { "7 Days": "library.lastWeek", "30 Days": "library.lastMonth", "All time": "library.allTime" } as const;
const searchSorts = { relevance: "library.relevance", citations: "library.mostCited", recent: "library.newest" } as const;
const eras = { all: "library.allYears", recent: "library.since2025", middle: "library.years2020", classics: "library.classics" } as const;
const yearRanges: Record<string, Record<string, string>> = {
  all: {}, recent: { year_from: "2025" }, middle: { year_from: "2020", year_to: "2024" }, classics: { year_to: "2019" },
};

const homeFilters = {
  input: "", sort: "Hot", interval: "7 Days", page: 0, searchSort: "relevance", era: "all",
  hf: { period: "day", sort: "upvotes", day: "" } as HfFilter,
};

function relativeHeat(items: FeedItem[]) {
  const maxVotes = Math.max(0, ...items.map(item => item.votes ?? 0));
  const maxViews = Math.max(0, ...items.map(item => item.views ?? 0));
  const maxCitations = Math.max(1, ...items.map(item => item.citation_count ?? 0));
  return items.map(item => {
    if (item.citation_count != null) return Math.round(100 * item.citation_count / maxCitations);
    const votes = maxVotes ? (item.votes ?? 0) / maxVotes : 0;
    const views = maxViews ? (item.views ?? 0) / maxViews : 0;
    const signals = Number(maxVotes > 0) + Number(maxViews > 0);
    return signals ? Math.round(100 * (votes + views) / signals) : 0;
  });
}

interface Props {
  tab: Tab;
  busy: string;
  onTab: (tab: Tab) => void;
  onIngest: (value: string | UrlImport, item?: FeedItem) => Promise<void>;
  onOpen: (item: FeedItem) => Promise<void>;
  onUpload: () => void;
  onDrop: (file: File) => void;
}

function Pills({ options, value, label, select }: { options: Record<string, keyof typeof libraryMessages>; value: string; label: string; select: (s: string) => void }) {
  const { t } = useI18n();
  return <div className="feed-pills" role="group" aria-label={label}>
    {Object.entries(options).map(([option, message]) => <button key={option} aria-pressed={value === option} onClick={() => select(option)}>{t(message)}</button>)}
  </div>;
}

export default function HomePage({ tab, busy, onTab, onIngest, onOpen, onUpload, onDrop }: Props) {
  const { t, locale } = useI18n();
  const [input, setInput] = useState(homeFilters.input);
  const [sort, setSort] = useState(homeFilters.sort);
  const [hf, setHf] = useState(homeFilters.hf);
  const hfParams = hfQuery(hf);
  const [interval, setInterval] = useState(homeFilters.interval);
  const [page, setPage] = useState(homeFilters.page);
  const [searchSort, setSearchSort] = useState(homeFilters.searchSort);
  const [era, setEra] = useState(homeFilters.era);
  const [busyPaperKey, setBusyPaperKey] = useState<string | null>(null);
  const [debounceSearch, setDebounceSearch] = useState(false);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);
  const value = input.trim();
  const arxiv = normalizeArxiv(value);
  const query = arxiv ? "" : value;
  const alpha = tab === "alpha" && !query;

  useEffect(() => {
    const shortcut = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k" && !document.querySelector("dialog[open], [aria-modal=true]")) {
        e.preventDefault(); inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);

  useEffect(() => {
    Object.assign(homeFilters, { input, sort, hf, interval, page, searchSort, era });
  }, [input, sort, hf, interval, page, searchSort, era]);

  const hfKey = "/api/discover/hf?" + hfParams;
  const key = query ? "/api/discover/search?" + new URLSearchParams({ q: query, sort: searchSort, ...yearRanges[era], page: String(page), page_size: "20" })
    : alpha ? "/api/discover/alphaxiv?" + new URLSearchParams({ sort, interval, page: String(page), page_size: "20" }) : hfKey;
  const { data: feed, error, retry } = useCachedQuery<Feed>(key, query && debounceSearch ? 300 : 0);
  const loading = !feed && !error;

  useEffect(() => {
    if (!alpha) return;
    const timer = window.setTimeout(() => { void loadCached(hfKey).catch(() => {}); }, 500);
    return () => window.clearTimeout(timer);
  }, [alpha, hfKey]);

  const items = feed?.items ?? [];
  const heat = relativeHeat(items);
  const hasMore = query ? !!feed?.has_more : items.length === 20;
  const open = useCallback(async (item: FeedItem) => {
    if (busy || busyPaperKey) return;
    setBusyPaperKey(collectable(item).item_key);
    try { await onOpen(item); }
    finally { setBusyPaperKey(null); }
  }, [busy, busyPaperKey, onOpen]);
  function updateInput(next: string) {
    setDebounceSearch(true);
    setInput(next); setPage(0);
  }
  function changeTab(next: Tab) {
    if (query || next !== tab) { setInput(""); setPage(0); }
    onTab(next);
  }
  return <main className="home">
    <header className="home-header">
      <h1>OpenXiv<span className="title-period">.</span></h1>
      <p>{t("library.tagline")}</p>
    </header>
    <form className={`omnibar ${dragging ? "is-dragging" : ""}`}
      onSubmit={e => { e.preventDefault(); if (arxiv && !busy) void onIngest(value);
        else if (query) { setDebounceSearch(false); retry(); } }}
      onDragEnter={e => { e.preventDefault(); dragDepth.current++; setDragging(true); }}
      onDragOver={e => e.preventDefault()}
      onDragLeave={e => { e.preventDefault(); if (--dragDepth.current <= 0) setDragging(false); }}
      onDrop={e => { e.preventDefault(); dragDepth.current = 0; setDragging(false); const file = e.dataTransfer.files[0]; if (file && !busy) onDrop(file); }}>
      {busy ? <LoaderCircle className="spin omni-icon" /> : <Search className="omni-icon" />}
      <input ref={inputRef} type="text" aria-label={t("library.searchPapers")} value={input}
        placeholder={dragging ? t("library.dropPdf") : t("library.searchPlaceholder")}
        onChange={e => updateInput(e.target.value)} onPaste={e => {
          const pasted = e.clipboardData.getData("text").trim();
          if (normalizeArxiv(pasted)) { e.preventDefault(); setInput(pasted); if (!busy) void onIngest(pasted); }
        }} />
      {input && <button type="button" className="icon-btn" aria-label={t("library.clearSearch")} onClick={() => { updateInput(""); inputRef.current?.focus(); }}><X /></button>}
      {arxiv && <button className="icon-btn" disabled={!!busy} type="submit" title={t("library.openReader")} aria-label={t("library.openReader")}><ArrowRight /></button>}
      <button className="upload-action" type="button" disabled={!!busy} onClick={onUpload}><ArrowUpFromLine />{t("library.upload")}</button>
    </form>
    <div className="feed-navigation">
      <div className="tabs" aria-label={t("library.sources")}>{tabs.map(([id, label]) =>
        <button key={id} aria-pressed={tab === id && !query} onClick={() => changeTab(id)}>{t(label)}</button>)}</div>
      {query && <div className="feed-filters">
        <Pills label={t("library.searchOrder")} options={searchSorts} value={searchSort} select={s => { setDebounceSearch(false); setSearchSort(s); setPage(0); }} />
        <Pills label={t("library.publicationYear")} options={eras} value={era} select={s => { setDebounceSearch(false); setEra(s); setPage(0); }} />
      </div>}
      {tab === "hf" && !query && <HfHistory value={hf} onChange={setHf} />}
      {alpha && <div className="feed-filters">
        <Pills label={t("library.sort")} options={sorts} value={sort} select={s => { setSort(s); setPage(0); }} />
        <Pills label={t("library.timeRange")} options={intervals} value={interval} select={s => { setInterval(s); setPage(0); }} />
      </div>}
    </div>
    {query && <h2 className="results-title">{t("library.searchResults")} <span>“{query}”</span></h2>}
    {(feed?.degraded || error) && <div className="notice feed-notice" role="status"><CloudOff /><div>
      <strong>{error ? t("library.failed") : feed?.stale ? t("library.offline") : t("library.unavailable")}</strong>
      <small>{error || (feed?.message && localizeError(feed.message, locale))}</small></div><button className="btn" onClick={() => retry()}><RefreshCw />{t("library.retry")}</button></div>}
    {loading ? <div className="paper-grid" aria-label={t("library.loadingPapers")} aria-busy="true">{[0,1,2,3].map(i =>
      <div key={i} className="paper-card skeleton"><i /><b /><b /><i /></div>)}</div>
      : items.length > 0 ? <div className="paper-grid">{items.map((item, index) =>
        <PaperCard key={collectable(item).item_key} item={item} heat={heat[index] ?? 0}
          busy={busyPaperKey === collectable(item).item_key} disabled={!!busy || !!busyPaperKey} onOpen={open} />)}</div>
      : !error && <section className="empty-feed"><FileSearch />
        <h2>{query ? t("library.noMatches") : t("library.emptyFeed")}</h2>
        <p>{query ? t("library.searchTips") : t("library.uploadHint")}</p>
        <button className="btn" onClick={onUpload}>{t("library.upload")}</button>
      </section>}
    {(alpha || query) && (page > 0 || hasMore) && <div className="pagination"><button className="btn" aria-label={t("library.previousPage")} disabled={loading || !page} onClick={() => { setDebounceSearch(false); setPage(n => n - 1); }}><ChevronLeft />{t("library.previousPage")}</button>
      <span>{t("library.page", { page: page + 1 })}</span><button className="btn" aria-label={t("library.nextPage")} disabled={loading || !hasMore} onClick={() => { setDebounceSearch(false); setPage(n => n + 1); }}>{t("library.nextPage")}<ChevronRight /></button></div>}
  </main>;
}
