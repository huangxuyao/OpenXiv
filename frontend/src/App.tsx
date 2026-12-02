import { useCallback, useEffect, useRef, useState } from "react";
import { CircleAlert, LoaderCircle, X } from "lucide-react";
import { collectable, CollectionsProvider } from "./api/collections";
import { SkillsProvider } from "./components/SkillSelector";
import IconRail from "./components/IconRail";
import HomePage, { type Tab } from "./pages/HomePage";
import { errorMessage, json, request } from "./api/client";
import { getCached, loadCached, papersKey, savedItemsKey } from "./api/cache";
import { recordIngest } from "./api/library";
import { coverUrl, normalizeArxiv } from "./api/arxiv";
import type { FeedItem, Paper, PaperPreview, Settings, UrlImport } from "./types";

import LibraryPage from "./pages/LibraryPage";
import { sourceLink } from "./components/PaperCard";
import ReaderPage from "./pages/ReaderPage";

import { useI18n, type MessageKey } from "./i18n";
import { localizeError } from "./i18n/errors";

const loadSettings = () => import("./components/SettingsModal");

function route() {
  const match = /^\/paper\/([A-Za-z0-9_.-]+)\/?$/.exec(location.pathname);
  const saved = history.state?.tab;
  const tab: Tab = saved === "hf" ? "hf" : "alpha";
  const preview: PaperPreview | undefined = history.state?.preview;
  const library = /^\/library\/?$/.test(location.pathname);
  const params = new URLSearchParams(location.search);
  const catalogKey = match?.[1] === "saved" ? params.get("item") : null;
  return {
    id: match?.[1], catalogKey, library, tab,
    view: library ? params.get("view") ?? "" : "",
    preview: preview?.arxiv_id.replace("/", "-") === match?.[1] ? preview : undefined,
  };
}

export default function App() {
  const { locale, t } = useI18n();
  const [current, setCurrent] = useState(route);
  const [light, setLight] = useState(document.documentElement.dataset.theme === "light");
  const [settingsChunk, setSettingsChunk] = useState<Awaited<ReturnType<typeof loadSettings>>>();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [busy, setBusy] = useState<"" | "app.uploading" | "app.downloading">("");
  const [failure, setError] = useState<string | { key: MessageKey; detail?: string }>("");
  const error = typeof failure === "string" ? localizeError(failure, locale)
    : t(failure.key, { detail: localizeError(failure.detail ?? "", locale) });
  const file = useRef<HTMLInputElement>(null);
  const operation = useRef<AbortController | null>(null);

  const syncRoute = useCallback(() => {
    operation.current?.abort(); operation.current = null;
    setBusy(""); setError(""); setSettingsOpen(false);
    setCurrent(route());
    window.scrollTo(0, 0);
  }, []);
  useEffect(() => {
    window.addEventListener("popstate", syncRoute);
    const controller = new AbortController();
    request<Settings>("/api/settings", { signal: controller.signal }).then(setSettings).catch(e => {
      if (!controller.signal.aborted) setError({ key: "app.settingsError", detail: errorMessage(e) });
    });
    return () => { controller.abort(); operation.current?.abort(); window.removeEventListener("popstate", syncRoute); };
  }, [syncRoute]);
  useEffect(() => {
    let idle: number | undefined;
    const warm = () => {
      for (const key of [papersKey, savedItemsKey]) {
        if (!getCached(key)) void loadCached(key).catch(() => {});
      }
    };
    const timer = window.setTimeout(() => {
      if (window.requestIdleCallback) idle = window.requestIdleCallback(warm, { timeout: 1500 });
      else warm();
    }, 500);
    return () => {
      window.clearTimeout(timer);
      if (idle !== undefined) window.cancelIdleCallback(idle);
    };
  }, []);
  function home(tab: Tab) {
    if (location.pathname === "/" && current.tab === tab) {
      if (window.scrollY) window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    if (location.pathname === "/") history.replaceState({ tab }, "", "/");
    else history.pushState({ tab }, "", "/");
    syncRoute();
  }
  function library(view = "") {
    const path = "/library" + (view ? "?" + new URLSearchParams({ view }) : "");
    if (current.library && current.view === view) return;
    history.pushState({ inApp: true, tab: current.tab }, "", path);
    syncRoute();
  }
  const openPaper = useCallback((id: string, preview?: PaperPreview) => {
    const path = "/paper/" + encodeURIComponent(id);
    if (location.pathname !== path) history.pushState({ tab: current.tab, inApp: true, preview }, "", path);
    syncRoute();
  }, [current.tab, syncRoute]);
  const ingest = useCallback(async (value: string | File | UrlImport, item?: FeedItem) => {
    if (operation.current) return;
    if (typeof value === "string") {
      const id = normalizeArxiv(value);
      if (!id) { setError({ key: "app.invalidArxiv" }); return; }
      openPaper(id.replace("/", "-"), {
        source_item: item && collectable(item), arxiv_id: id, title: item?.title, authors: item?.authors, abstract: item?.abstract,
        published_date: item?.published_date ?? item?.year?.toString(), cover_url: coverUrl(item ?? { arxiv_id: id }),
      });
      return;
    }
    const controller = new AbortController();
    operation.current = controller; setError("");
    let endpoint: string;
    let init: RequestInit;
    if (value instanceof File) {
      endpoint = "upload";
      const form = new FormData();
      form.append("file", value);
      init = { method: "POST", body: form };
      setBusy("app.uploading");
    } else {
      endpoint = "url";
      init = json("POST", value);
      setBusy("app.downloading");
    }
    try {
      const result = await request<Paper>("/api/papers/ingest/" + endpoint, { ...init, signal: controller.signal });
      recordIngest(result);
      if (!controller.signal.aborted) openPaper(result.id);
    } catch (e) { if (!controller.signal.aborted) setError(errorMessage(e)); }
    finally { if (operation.current === controller) { operation.current = null; setBusy(""); } }
  }, [openPaper]);
  const openItem = useCallback(async (item: FeedItem) => {
    if (item.local_paper_id) openPaper(item.local_paper_id);
    else if (item.arxiv_id) await ingest(item.arxiv_id, item);
    else if (item.pdf_url && /^https?:\/\//i.test(item.pdf_url)) {
      await ingest({ source_item: collectable(item), url: item.pdf_url, title: item.title,
        authors: item.authors, abstract: item.abstract, published_date: item.published_date ?? item.year?.toString() });
    } else if (current.library) {
      history.pushState({ inApp: true, tab: current.tab }, "", "/paper/saved?" + new URLSearchParams({ item: collectable(item).item_key }));
      syncRoute();
    } else {
      const link = sourceLink(item);
      if (link) window.open(link, "_blank", "noopener,noreferrer");
    }
  }, [openPaper, ingest, current.library, current.tab, syncRoute]);
  function toggleTheme() {
    const next = light ? "dark" : "light";
    document.documentElement.dataset.theme = next;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", light ? "#111214" : "#FAF9F6");
    try { localStorage.setItem("openxiv-theme", next); } catch { /* Storage is optional. */ }
    setLight(!light);
  }

  function preloadSettings() {
    if (!settingsChunk) void loadSettings().then(setSettingsChunk).catch(() => {});
  }
  function openSettings() {
    setSettingsOpen(true);
    if (!settingsChunk) void loadSettings().then(setSettingsChunk).catch(e => {
      setSettingsOpen(false);
      setError(errorMessage(e));
    });
  }
  const SettingsModal = settingsChunk?.default;
  return <SkillsProvider settings={settings}><CollectionsProvider onError={setError}>
    <IconRail section={current.id ? "reader" : current.library ? "library" : "explore"} light={light} busy={!!busy}
      onExplore={() => home(current.tab)} onLibrary={() => library()} onUpload={() => file.current?.click()} onTheme={toggleTheme} onPreloadSettings={preloadSettings} onSettings={openSettings} />
    <input type="file" ref={file} hidden accept="application/pdf,.pdf" aria-label={t("app.choosePdf")} onChange={e => {
      const selected = e.target.files?.[0]; e.target.value = ""; if (selected) void ingest(selected);
    }} />
    <div className="app-main">
      {current.id ? <ReaderPage catalogKey={current.catalogKey} preview={current.preview} key={current.catalogKey ?? current.id} id={current.id} settings={settings} settingsOpen={settingsOpen} onSettings={openSettings}
          onBack={() => history.state?.inApp ? history.back() : home(current.tab)} onIngest={ingest} />
        : current.library ? <LibraryPage view={current.view} onView={library} onOpen={openItem} busy={!!busy}
          onUpload={() => file.current?.click()} onExplore={() => home(current.tab)} />
        : <HomePage tab={current.tab} onTab={home} onIngest={ingest} onOpen={openItem} busy={busy && t(busy)}
          onUpload={() => file.current?.click()} onDrop={ingest} />}
    </div>
    {(error || busy) && <div className="app-toast" role={error ? "alert" : "status"}>{error ? <CircleAlert /> : <LoaderCircle className="spin" />}
      <span>{error || (busy && t(busy))}</span>{error && <button className="icon-btn" aria-label={t("app.dismiss")} onClick={() => setError("")}><X /></button>}</div>}
    {settingsOpen && SettingsModal && <SettingsModal onClose={() => setSettingsOpen(false)} onSaved={setSettings} />}
  </CollectionsProvider></SkillsProvider>;
}
