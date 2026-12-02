import { readerError } from '../i18n/reader'
import { useI18n, type MessageKey } from '../i18n'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Archive, ArrowLeft, ChevronLeft, ChevronRight, Crop as CropIcon, FileText, MessageSquare, Minus, Moon, Plus, Presentation } from "lucide-react";
import { errorMessage, json, paperPath, request } from "../api/client";
import type { AssistantTab, Attachment, Crop, FeedItem, Highlight, Message, PaperDetail, PaperPreview, Settings, TranslationItem, TranslationRequest } from "../types";
import { useCollections } from "../api/collections";
import { recordIngest } from "../api/library";
import { sourceLink } from "../components/PaperCard";
import CollectionPopover from "../components/CollectionPopover";
import type { PdfReaderHandle } from "../components/PdfReader";

const loadPdfReader = () => import("../components/PdfReader");
const PdfReader = lazy(loadPdfReader);
const AssistantPane = lazy(() => import("../components/AssistantPane"));
const loadOverview = () => import("../components/OverviewPane");

const PptClipsDrawer = lazy(() => import("../components/PptClipsDrawer"));
const FeishuArchiveModal = lazy(() => import("../components/FeishuArchiveModal"));

interface Props {
  id: string;
  preview?: PaperPreview;
  catalogKey?: string | null;
  settings: Settings | null;
  settingsOpen: boolean;
  onSettings: () => void;
  onBack: () => void;
  onIngest: (arxiv: string) => Promise<void>;
}

export default function ReaderPage({ id, catalogKey, preview, settings, settingsOpen, onBack, onSettings, onIngest }: Props) {
  const { locale, t } = useI18n()
  const [catalog, setCatalog] = useState<FeedItem | null>(null);
  const [paper, setPaper] = useState<PaperDetail | null>(null);
  const { index, retry: reloadCollections } = useCollections();
  const [failure, setFailure] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [mode, setMode] = useState<"pdf" | "overview">("pdf");
  const [overviewChunk, setOverviewChunk] = useState<Awaited<ReturnType<typeof loadOverview>>>();
  const [overviewError, setOverviewError] = useState("");
  const OverviewPane = overviewChunk?.default;
  const [openedOverview, setOpenedOverview] = useState(false);
  const [mobileChat, setMobileChat] = useState(false);
  const [activeAssistantTab, setActiveAssistantTab] = useState<AssistantTab>("chat");
  const [translationQueue, setTranslationQueue] = useState<(TranslationRequest & { key: number })[]>([]);
  const pendingTranslation = translationQueue[0] ?? null;
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [pdfActive, setPdfActive] = useState(false);
  const [dark, setDark] = useState(false);
  const [cropMode, setCropMode] = useState(false);
  const [modal, setModal] = useState<"clips" | "archive" | null>(null);
  const [ratio, setRatio] = useState(58);
  const [attachment, setAttachment] = useState<Attachment | null>(null);
  const [question, setQuestion] = useState<{ prompt: MessageKey; key: number } | null>(null);
  const sequence = useRef(0);
  const split = useRef<HTMLDivElement>(null);
  const pdf = useRef<PdfReaderHandle>(null);

  useEffect(() => {
    const controller = new AbortController();
    setFailure("");
    if (catalogKey) {
      request<FeedItem[]>("/api/collections/items", { signal: controller.signal }).then(rows => {
        const item = rows.find(row => row.item_key === catalogKey);
        if (!item) throw new Error('reader.removed');
        if (!controller.signal.aborted) setCatalog(item);
      }).catch(e => { if (!controller.signal.aborted) setFailure(errorMessage(e)); });
      return () => controller.abort();
    }
    void loadPdfReader().catch(() => {});
    void loadOverview().then(setOverviewChunk).catch(e => setOverviewError(errorMessage(e)));
    const load = preview
      ? request<PaperDetail>("/api/papers/ingest/arxiv?detail=true", {
          ...json("POST", { source_item: preview.source_item, input: preview.arxiv_id, title: preview.title, authors: preview.authors,
            abstract: preview.abstract, published_date: preview.published_date }), signal: controller.signal,
        })
      : request<PaperDetail>(paperPath(id), { signal: controller.signal });
    load
      .then(result => {
        if (preview) recordIngest(result);
        if (!controller.signal.aborted) setPaper(result);
      })
      .catch(e => { if (!controller.signal.aborted) setFailure(errorMessage(e)); });
    return () => controller.abort();
  }, [id, preview, catalogKey, attempt]);

  const saveItem = paper ?? catalog ?? preview?.source_item;
  const oldLocalKey = paper && "local:" + paper.id;
  const mergedLocalSave = !!(oldLocalKey && paper?.source_item && paper.source_item.item_key !== oldLocalKey
    && index?.memberships[oldLocalKey]);
  useEffect(() => {
    if (mergedLocalSave) reloadCollections();
  }, [mergedLocalSave, reloadCollections]);

  const title = paper?.title || catalog?.title || preview?.title || preview?.arxiv_id || id;
  const arxivId = paper?.arxiv_id || preview?.arxiv_id;
  useEffect(() => {
    document.title = title + " · OpenXiv";
    return () => { document.title = "OpenXiv"; };
  }, [title]);

  const zoomEnabled = pdfActive && mode === "pdf" && !modal && !settingsOpen;
  useEffect(() => {
    setPdfActive(false);
    if (mode !== "pdf" || modal || settingsOpen) return;
    const activate = (event: Event) => {
      const target = event.target;
      setPdfActive(target instanceof Element && !!target.closest(".reading-pane, .zoom-group") &&
        !target.closest("input, textarea, select, [contenteditable=true]") &&
        !document.querySelector("dialog[open], [aria-modal=true]"));
    };
    document.addEventListener("pointerdown", activate, true);
    document.addEventListener("focusin", activate, true);
    return () => {
      document.removeEventListener("pointerdown", activate, true);
      document.removeEventListener("focusin", activate, true);
    };
  }, [mode, modal, settingsOpen]);

  const changeZoom = useCallback((update: (current: number) => number) => {
    pdf.current?.captureZoomPosition();
    setZoom(current => Math.max(0.5, Math.min(3, update(current))));
  }, []);
  const stepZoom = useCallback((step: number) => changeZoom(z => Math.round((z + step) * 100) / 100), [changeZoom]);
  const pinchZoom = useCallback((factor: number) => changeZoom(z => z * factor), [changeZoom]);

  useEffect(() => {
    if (!zoomEnabled) return;
    const shortcut = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || document.querySelector("dialog[open], [aria-modal=true]") ||
          (e.target instanceof Element && e.target.closest("input, textarea, select, [contenteditable=true]"))) return;
      if (["+", "="].includes(e.key) || ["Equal", "NumpadAdd"].includes(e.code)) stepZoom(0.15);
      else if (["-", "_"].includes(e.key) || ["Minus", "NumpadSubtract"].includes(e.code)) stepZoom(-0.15);
      else if (e.key === "0" || ["Digit0", "Numpad0"].includes(e.code)) changeZoom(() => 1);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", shortcut, true);
    return () => window.removeEventListener("keydown", shortcut, true);
  }, [zoomEnabled, changeZoom, stepZoom]);

  const receiveCrop = useCallback((crop: Crop) => {
    setPaper(previous => {
      if (!previous) return previous;
      const crops = previous.crops.some(item => item.id === crop.id)
        ? previous.crops.map(item => item.id === crop.id ? crop : item) : [...previous.crops, crop];
      return { ...previous, crops, crop_count: crops.length, ppt_clip_count: crops.filter(item => item.is_ppt_clip).length };
    });
  }, []);
  const receiveHighlight = useCallback((highlight: Highlight) => setPaper(p => p && ({
    ...p, highlights: [...p.highlights, highlight], highlight_count: p.highlights.length + 1,
  })), []);
  const receiveMessages = useCallback((messages: Message[]) => setPaper(p => p && ({ ...p, messages, message_count: messages.length })), []);
  const updateTranslations = useCallback((update: (items: TranslationItem[]) => TranslationItem[]) => {
    setPaper(p => {
      if (!p) return p;
      const translations = update(p.translations).map(item => item.crop_id && !p.crops.some(c => c.id === item.crop_id)
        ? { ...item, crop_id: null } : item);
      return { ...p, translations, translation_count: translations.length };
    });
  }, []);
  const receiveTranslation = useCallback((req: TranslationRequest) => {
    const trigger = { ...req, target_lang: locale, key: ++sequence.current };
    setTranslationQueue(queue => [...queue, trigger]);
    setActiveAssistantTab("translate");
    setPdfActive(false);
    if (window.matchMedia("(max-width: 735px)").matches) setMobileChat(true);
  }, [locale]);
  const consumeTranslation = useCallback((key: number) => setTranslationQueue(queue => queue.filter(req => req.key !== key)), []);
  const receiveOverview = useCallback((overview: string) => setPaper(p => p && ({ ...p, overview })), []);
  const receiveAttachment = useCallback((value: Attachment, prompt?: MessageKey) => {
    setActiveAssistantTab("chat");
    setPdfActive(false); setAttachment(value); setMobileChat(true);
    if (prompt) setQuestion({ prompt, key: ++sequence.current });
  }, []);
  const jump = useCallback((number: number) => {
    setMode("pdf"); setMobileChat(false);
    requestAnimationFrame(() => pdf.current?.scrollToPage(number));
  }, []);
  function resize(pct: number) {
    const width = (split.current?.clientWidth ?? 0) - 4;
    if (width < 680) return;
    const minimum = 34000 / width;
    setRatio(Math.max(minimum, Math.min(100 - minimum, pct)));
  }

  return <main className={paper ? "reader" : "reader reader-pending"}>
    <header className="reader-bar">
      <button className="icon-btn" onClick={onBack} title={t('reader.back')} aria-label={t('reader.back')}><ArrowLeft /></button>
      <div className="reader-identity"><h1 title={title}>{title}</h1>
        {arxivId && <span className="paper-id">{arxivId}</span>}</div>
      {paper && <div className="reader-tools">
        <div className="segment" aria-label={t('reader.mode')}>
          <button aria-pressed={mode === "overview"} onClick={() => { setMode("overview"); setOpenedOverview(true); setMobileChat(false); }}>{t('reader.summary')}</button>
          <button aria-pressed={mode === "pdf"} onClick={() => { setMode("pdf"); setMobileChat(false); }}>{t('reader.paper')}</button>
        </div>
        {mode === "pdf" && <div className="pdf-tools">
          <div className="tool-group"><button className="icon-btn" aria-label={t('reader.previousPage')} disabled={page <= 1} onClick={() => jump(page - 1)}><ChevronLeft /></button>
            <span className="readout">{page} / {paper.page_count}</span>
            <button className="icon-btn" aria-label={t('reader.nextPage')} disabled={page >= paper.page_count} onClick={() => jump(page + 1)}><ChevronRight /></button></div>
          <div className={`tool-group zoom-group${zoomEnabled ? " active" : ""}`} title={t('reader.zoomHint')}>
            <button className="icon-btn" aria-label={t('reader.zoomOut')} disabled={zoom <= 0.5} onClick={() => stepZoom(-0.25)}><Minus /></button>
            <span className="readout">{Math.round(zoom * 100)}%</span>
            <button className="icon-btn" aria-label={t('reader.zoomIn')} disabled={zoom >= 3} onClick={() => stepZoom(0.25)}><Plus /></button></div>
          <button className="icon-btn" aria-pressed={dark} aria-label={t('reader.darkPaper')} title={t('reader.darkPaper')} onClick={() => setDark(v => !v)}><Moon /></button>
          <button className="icon-btn" aria-pressed={cropMode} aria-label={t('reader.capture')} title={t('reader.captureHint')} onClick={() => setCropMode(v => !v)}><CropIcon /></button>
        </div>}
      </div>}
      <div className="reader-actions">
        {saveItem && <CollectionPopover item={saveItem} />}
        <button className="icon-btn mobile-chat" aria-label={mobileChat ? t('reader.viewPaper') : t('reader.openAssistant')} onClick={() => setMobileChat(v => !v)}>{mobileChat ? <FileText /> : <MessageSquare />}</button>
        <button className="btn" disabled={!paper} title={t('reader.slides')} onClick={() => setModal("clips")}><Presentation /><span>{t('reader.slides')}{paper && ` (${paper.ppt_clip_count})`}</span></button>
        <button className="btn primary" disabled={!paper} title={t('reader.archive')} onClick={() => setModal("archive")}><Archive /><span>{t('reader.archive')}</span></button>
      </div>
    </header>
    {catalog ? <article className="ingest-preview">
      <h2>{catalog.title}</h2><p className="preview-byline">{catalog.authors.join(", ")}</p>
      <p className="preview-abstract">{catalog.abstract || catalog.summary}</p>
      <p>{t('reader.noPdf')}{sourceLink(catalog) && <a className="btn" href={sourceLink(catalog)} target="_blank" rel="noreferrer">{t('reader.viewSource')}</a>}</p>
    </article> : <div className={`workbench ${mobileChat ? "show-chat" : ""}`} ref={split}
      style={{ gridTemplateColumns: `minmax(340px, ${ratio}fr) 4px minmax(340px, ${100 - ratio}fr)` }}>
      <section className="reading-pane" aria-label={t('reader.readingPane')}>
        {!paper && <article className="ingest-preview">
          {failure ? <div role="alert"><p>{readerError(failure, locale)}</p><button className="btn" onClick={() => setAttempt(n => n + 1)}>{t('reader.retry')}</button></div> :
            <div role="status"><p>{preview ? t('reader.importingPaper') : t('reader.openingPaper')}</p><progress aria-label={t('reader.paperProgress')} /></div>}
          <h2>{title}</h2>
          {preview?.authors?.length ? <p className="preview-byline">{preview.authors.join(", ")}</p> : null}
          {preview?.abstract && <p className="preview-abstract">{preview.abstract}</p>}
          {preview?.cover_url && <img decoding="async" src={preview.cover_url} alt="" onError={e => { e.currentTarget.hidden = true; }} />}
        </article>}
        {paper && <Suspense fallback={<p className="panel-status">{t('reader.loadingTools')}</p>}>
          <div className="pane-mode" hidden={mode !== "pdf"}><PdfReader ref={pdf} paperId={paper.id} pageCount={paper.page_count}
            highlights={paper.highlights} crops={paper.crops} zoom={zoom} zoomActive={zoomEnabled} onPinch={pinchZoom} dark={dark} cropMode={cropMode}
            onPage={setPage} onHighlight={receiveHighlight} onCrop={receiveCrop} onAttach={receiveAttachment} onTranslate={receiveTranslation} /></div>
        </Suspense>}
        {paper && openedOverview && <div className="pane-mode" hidden={mode !== "overview"}>
          {OverviewPane ? <OverviewPane paper={paper} settings={settings} onSettings={onSettings}
            onOverview={receiveOverview} onOpen={onIngest} onPage={jump} />
            : <p className="panel-status">{overviewError ? readerError(overviewError, locale) : paper.abstract}</p>}
        </div>}
      </section>
      <div className="splitter" role="separator" tabIndex={0} aria-label={t('reader.resizePane')} aria-orientation="vertical" aria-valuenow={Math.round(ratio)}
        onPointerDown={e => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); }}
        onPointerMove={e => { if (e.currentTarget.hasPointerCapture(e.pointerId) && split.current) {
          const bounds = split.current.getBoundingClientRect(); resize((e.clientX - bounds.left - 2) * 100 / (bounds.width - 4));
        } }} onPointerUp={e => { if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId); }}
        onDoubleClick={() => resize(58)} onKeyDown={e => { if (["ArrowLeft", "ArrowRight"].includes(e.key)) { e.preventDefault(); resize(ratio + (e.key === "ArrowLeft" ? -2 : 2)); } }} />
      <section className="assistant-slot" aria-label={t('reader.assistant')}><Suspense fallback={<p className="panel-status">{t('reader.openingAssistant')}</p>}>
        <AssistantPane ready={!!paper} paper={paper ?? { id, messages: [], crops: [], highlights: [], translations: [] }} settings={settings} onSettings={onSettings}
          activeTab={activeAssistantTab} onTab={setActiveAssistantTab} pendingTranslation={pendingTranslation}
          onConsumeTranslation={consumeTranslation} onTranslations={updateTranslations}
          onPage={jump} attachment={attachment} onAttach={setAttachment} question={question} onMessages={receiveMessages} /></Suspense></section>
    </div>}
    <Suspense fallback={null}>
      {paper && modal === "clips" && <PptClipsDrawer paper={paper} onCrop={receiveCrop} onClose={() => setModal(null)} onDelete={id => {
        setAttachment(a => a?.crop_id === id ? null : a);
        setPaper(p => {
          if (!p) return p;
          const crops = p.crops.filter(c => c.id !== id);
          return { ...p, crops, crop_count: crops.length, ppt_clip_count: crops.filter(c => c.is_ppt_clip).length,
            translations: p.translations.map(t => t.crop_id === id ? { ...t, crop_id: null } : t),
            messages: p.messages.map(m => m.crop_id === id ? { ...m, crop_id: null } : m) };
        });
      }} />}
      {paper && modal === "archive" && <FeishuArchiveModal paper={paper} settings={settings} onClose={() => setModal(null)}
        onPublished={url => setPaper(p => p && ({ ...p, feishu_url: url }))} onSettings={onSettings} />}
    </Suspense>
  </main>;
}
