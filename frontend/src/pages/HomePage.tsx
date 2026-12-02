import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUpFromLine, ChevronLeft, ChevronRight, CloudOff, FileSearch, LoaderCircle, RefreshCw, Search, X } from "lucide-react";
import { loadCached, useCachedQuery } from "../api/cache";
import type { Feed, FeedItem, UrlImport } from "../types";
import { normalizeArxiv } from "../api/arxiv";
import HfHistory, { hfQuery, type HfFilter } from "../components/HfHistory";
import { collectable } from "../api/collections";
import PaperCard from "../components/PaperCard";

export type Tab = "alpha" | "hf";
const tabs: [Tab, string][] = [["alpha", "alphaXiv 热门"], ["hf", "HF Daily Papers"]];
const sorts = ["Hot", "Likes", "Views"];
const intervals = ["7 Days", "30 Days", "All time"];
const searchSorts: Record<string, string> = { "相关度": "relevance", "引用最多": "citations", "最新发表": "recent" };
const eras: Record<string, Record<string, string>> = {
  "全部年份": {}, "近两年 (2025+)": { year_from: "2025" },
  "2020–2024": { year_from: "2020", year_to: "2024" }, "经典 (<2020)": { year_to: "2019" },
};

const homeFilters = {
  input: "", sort: "Hot", interval: "7 Days", page: 0, searchSort: "相关度", era: "全部年份",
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

function Pills({ options, value, label, select }: { options: string[]; value: string; label: string; select: (s: string) => void }) {
  return <div className="feed-pills" role="group" aria-label={label}>
    {options.map(option => <button key={option} aria-pressed={value === option} onClick={() => select(option)}>{option}</button>)}
  </div>;
}

export default function HomePage({ tab, busy, onTab, onIngest, onOpen, onUpload, onDrop }: Props) {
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
  const key = query ? "/api/discover/search?" + new URLSearchParams({ q: query, sort: searchSorts[searchSort], ...eras[era], page: String(page), page_size: "20" })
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
      <p>论文探索与精读工作台</p>
    </header>
    <form className={`omnibar ${dragging ? "is-dragging" : ""}`}
      onSubmit={e => { e.preventDefault(); if (arxiv && !busy) void onIngest(value);
        else if (query) { setDebounceSearch(false); retry(); } }}
      onDragEnter={e => { e.preventDefault(); dragDepth.current++; setDragging(true); }}
      onDragOver={e => e.preventDefault()}
      onDragLeave={e => { e.preventDefault(); if (--dragDepth.current <= 0) setDragging(false); }}
      onDrop={e => { e.preventDefault(); dragDepth.current = 0; setDragging(false); const file = e.dataTransfer.files[0]; if (file && !busy) onDrop(file); }}>
      {busy ? <LoaderCircle className="spin omni-icon" /> : <Search className="omni-icon" />}
      <input ref={inputRef} type="text" aria-label="搜索论文或输入 arXiv 地址" value={input}
        placeholder={dragging ? "松开以上传 PDF" : "搜索论文、粘贴 arXiv 链接或 ID，或拖入 PDF"}
        onChange={e => updateInput(e.target.value)} onPaste={e => {
          const pasted = e.clipboardData.getData("text").trim();
          if (normalizeArxiv(pasted)) { e.preventDefault(); setInput(pasted); if (!busy) void onIngest(pasted); }
        }} />
      {input && <button type="button" className="icon-btn" aria-label="清除搜索" onClick={() => { updateInput(""); inputRef.current?.focus(); }}><X /></button>}
      {arxiv && <button className="icon-btn" disabled={!!busy} type="submit" title="打开精读" aria-label="打开精读"><ArrowRight /></button>}
      <button className="upload-action" type="button" disabled={!!busy} onClick={onUpload}><ArrowUpFromLine />上传 PDF</button>
    </form>
    <div className="feed-navigation">
      <div className="tabs" aria-label="论文来源">{tabs.map(([id, label]) =>
        <button key={id} aria-pressed={tab === id && !query} onClick={() => changeTab(id)}>{label}</button>)}</div>
      {query && <div className="feed-filters">
        <Pills label="搜索排序" options={Object.keys(searchSorts)} value={searchSort} select={s => { setDebounceSearch(false); setSearchSort(s); setPage(0); }} />
        <Pills label="发表年份" options={Object.keys(eras)} value={era} select={s => { setDebounceSearch(false); setEra(s); setPage(0); }} />
      </div>}
      {tab === "hf" && !query && <HfHistory value={hf} onChange={setHf} />}
      {alpha && <div className="feed-filters">
        <Pills label="排序" options={sorts} value={sort} select={s => { setSort(s); setPage(0); }} />
        <Pills label="时间范围" options={intervals} value={interval} select={s => { setInterval(s); setPage(0); }} />
      </div>}
    </div>
    {query && <h2 className="results-title">搜索结果 <span>“{query}”</span></h2>}
    {(feed?.degraded || error) && <div className="notice feed-notice" role="status"><CloudOff /><div>
      <strong>{error ? "加载失败" : feed?.stale ? "来源暂时离线，当前显示缓存" : "论文来源暂时不可用"}</strong>
      <small>{error || feed?.message}</small></div><button className="btn" onClick={() => retry()}><RefreshCw />重试</button></div>}
    {loading ? <div className="paper-grid" aria-label="正在加载论文" aria-busy="true">{[0,1,2,3].map(i =>
      <div key={i} className="paper-card skeleton"><i /><b /><b /><i /></div>)}</div>
      : items.length > 0 ? <div className="paper-grid">{items.map((item, index) =>
        <PaperCard key={collectable(item).item_key} item={item} heat={heat[index] ?? 0}
          busy={busyPaperKey === collectable(item).item_key} disabled={!!busy || !!busyPaperKey} onOpen={open} />)}</div>
      : !error && <section className="empty-feed"><FileSearch />
        <h2>{query ? "没有找到匹配的论文" : "暂无可显示的论文"}</h2>
        <p>{query ? "试试论文标题、作者或其他关键词。" : "也可以上传 PDF 开始精读。"}</p>
        <button className="btn" onClick={onUpload}>上传 PDF</button>
      </section>}
    {(alpha || query) && (page > 0 || hasMore) && <div className="pagination"><button className="btn" aria-label="上一页" disabled={loading || !page} onClick={() => { setDebounceSearch(false); setPage(n => n - 1); }}><ChevronLeft />上一页</button>
      <span>第 {page + 1} 页</span><button className="btn" aria-label="下一页" disabled={loading || !hasMore} onClick={() => { setDebounceSearch(false); setPage(n => n + 1); }}>下一页<ChevronRight /></button></div>}
  </main>;
}
