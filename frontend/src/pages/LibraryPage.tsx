import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import { Check, ChevronDown, ChevronRight, Clock, Compass, FileText, FolderClosed, FolderPlus, History, Library,
  PanelLeft, Pencil, Plus, Search, Trash2, Upload, X } from "lucide-react";
import { errorMessage, paperPath, request } from "../api/client";
import { getCached, invalidateCache, papersKey, savedItemsKey, setCached, useCachedQuery } from "../api/cache";
import { READ_LATER, useCollections, type Folder } from "../api/collections";
import { savedShelf, localShelfItem, type SavedItem, type ShelfItem } from "../api/library";
import LibraryShelfCard, { LibraryCover, PAPER_DRAG_TYPE } from "../components/LibraryShelfCard";
import type { FeedItem, Paper } from "../types";
import "./library.css";

const emptyTags: Folder[] = [];
const sections = [
  { id: "", name: "文献库", icon: Library },
  { id: READ_LATER, name: "稍后读", icon: Clock },
  { id: "history", name: "阅读足迹", icon: History },
  { id: "uploads", name: "本地上传", icon: FileText },
];

function FolderEditor({ initial, working, onSave, onClose }: {
  initial: string; working: boolean; onSave: (name: string) => Promise<boolean>; onClose: () => void;
}) {
  const [name, setName] = useState(initial);
  return <form className="folder-input library-folder-editor" onSubmit={async e => {
    e.preventDefault();
    if (name.trim() && await onSave(name.trim())) onClose();
  }}>
    <input autoFocus aria-label="文件夹名称" placeholder="文件夹名称" value={name}
      onFocus={e => e.target.select()} onChange={e => setName(e.target.value)}
      onKeyDown={e => { if (e.key === "Escape") onClose(); }} />
    <button type="submit" disabled={working || !name.trim()} aria-label="保存名称"><Check /></button>
    <button type="button" onClick={onClose} aria-label="取消"><X /></button>
  </form>;
}

type EditorLocation = "sidebar" | "main";
type Edit = { id?: string; parentId: string | null; location: EditorLocation };

interface Props {
  view: string;
  onView: (view: string) => void;
  onOpen: (item: FeedItem) => Promise<void>;
  onUpload: () => void;
  onExplore: () => void;
  busy: boolean;
}

export default function LibraryPage({ view, onView, onOpen, onUpload, onExplore, busy }: Props) {
  const { pendingItems, index, tree, indexFailed, working, retry, add, toggle, create, rename, remove } = useCollections();
  const [sidebar, setSidebar] = useState(() => window.innerWidth > 760);
  const [query, setQuery] = useState("");
  const search = useRef<HTMLInputElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const { data: saved, error: savedError, retry: retrySaved } = useCachedQuery<SavedItem[]>(savedItemsKey);
  const { data: history, error: historyError, retry: retryHistory } = useCachedQuery<Paper[]>(papersKey);
  const [message, setMessage] = useState("");
  const [editing, setEditing] = useState<Edit | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const [target, setTarget] = useState("");
  const folders = index?.collections ?? [];
  const tags = useMemo(() => {
    const byId = new Map(index?.collections.map(f => [f.id, f]));
    return new Map(Object.entries(index?.memberships ?? {}).map(([key, ids]) =>
      [key, ids.flatMap(id => byId.get(id) ?? [])]));
  }, [index]);
  const selected = tree.find(row => row.folder.id === view);
  const folder = selected?.folder;
  const customView = !!folder && !folder.is_system;
  const parentId = customView ? folder.id : null;
  const children = folders.filter(row => !row.is_system && row.parent_id === parentId);
  const canCreate = (selected?.ancestors.length ?? 0) < 3;
  const createLabel = customView ? "新建子文件夹" : "新建文件夹";
  const ancestors = selected?.ancestors;
  useEffect(() => {
    if (ancestors?.length) setCollapsed(previous => {
      if (!ancestors.some(row => previous.has(row.id))) return previous;
      const next = new Set(previous);
      for (const row of ancestors) next.delete(row.id);
      return next;
    });
  }, [ancestors]);
  const section = sections.find(row => row.id === view);
  const title = section?.name ?? folder?.name ?? "文件夹";
  const root = !view;
  const keyword = query.trim().toLocaleLowerCase();

  useEffect(() => {
    const shortcut = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "f" &&
          !document.querySelector("dialog[open], [aria-modal=true], :popover-open")) {
        e.preventDefault(); search.current?.focus(); search.current?.select();
      }
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  useEffect(() => {
    document.title = title + " · OpenXiv";
    return () => { document.title = "OpenXiv"; };
  }, [title]);
  useEffect(() => {
    setEditing(null); setQuery(""); setTarget(""); scroll.current?.scrollTo(0, 0);
    if (window.innerWidth <= 760) setSidebar(false);
  }, [view]);
  useEffect(() => {
    if (!message) return;
    const timer = window.setTimeout(() => setMessage(""), 2800);
    return () => window.clearTimeout(timer);
  }, [message]);

  const localItems = useMemo(() => (history ?? []).map(localShelfItem), [history]);
  const savedItems = useMemo(() => savedShelf(saved ?? [], localItems), [saved, localItems]);
  const pendingShelf = useMemo(() => {
    const known = new Set(savedItems.map(item => item.paper.item_key));
    const added = pendingItems.filter(({ key, present }) => {
      if (!present || known.has(key)) return false;
      known.add(key);
      return true;
    });
    return savedShelf(added.map(edit => edit.paper), localItems);
  }, [pendingItems, savedItems, localItems]);
  const recentItems = [...pendingShelf, ...savedItems].filter(item => !index || index.memberships[item.paper.item_key]?.length);
  const localView = view === "history" || view === "uploads";
  const directItems = recentItems.filter(item => index?.memberships[item.paper.item_key]?.includes(view));
  function matches({ paper, local }: ShelfItem) {
    return !keyword || [local?.title, paper.title, paper.arxiv_id, ...paper.authors]
      .some(value => value?.toLocaleLowerCase().includes(keyword));
  }
  function setExpanded(id: string, expand: boolean) {
    setCollapsed(previous => {
      const next = new Set(previous);
      if (expand) next.delete(id);
      else next.add(id);
      return next;
    });
  }
  function beginEdit(edit: Edit) {
    setEditing(edit);
    if (edit.parentId) setExpanded(edit.parentId, true);
    if (edit.location === "sidebar") setSidebar(true);
    else scroll.current?.scrollTo(0, 0);
  }
  function editor() {
    if (!editing) return null;
    const { id, parentId } = editing;
    return <FolderEditor key={id ?? "new-" + parentId} initial={folders.find(f => f.id === id)?.name ?? ""} working={working}
      onClose={() => setEditing(current => current === editing ? null : current)}
      onSave={name => id ? rename(id, name) : create(name, { parent_id: parentId })} />;
  }
  async function deleteFolder(row: Folder) {
    if (window.confirm(`删除「${row.name}」及其子文件夹？仅收在这些文件夹中的论文将移出收藏。`) && await remove(row.id)) {
      if (view === row.id || selected?.ancestors.some(parent => row.id === parent.id)) onView(row.parent_id ?? "");
    }
  }
  function tools(row: Folder, location: EditorLocation, depth: number) {
    return <div className="library-folder-tools">
      {location === "sidebar" && <button className="icon-btn" disabled={working || depth >= 4}
        title={depth >= 4 ? "文件夹最多支持四层" : "新建子文件夹"} aria-label={`在「${row.name}」中新建子文件夹`}
        onClick={() => beginEdit({ parentId: row.id, location })}><Plus /></button>}
      <button className="icon-btn" disabled={working} title="重命名文件夹" aria-label={`重命名「${row.name}」`}
        onClick={() => beginEdit({ id: row.id, parentId: row.parent_id, location })}><Pencil /></button>
      <button className="icon-btn" disabled={working} title="删除文件夹" aria-label={`删除「${row.name}」`}
        onClick={() => void deleteFolder(row)}><Trash2 /></button>
    </div>;
  }
  function dropZone(row: Folder, zone: string) {
    function accept(e: DragEvent) {
      if (!e.dataTransfer.types.includes(PAPER_DRAG_TYPE)) return;
      e.preventDefault(); e.dataTransfer.dropEffect = "copy"; setTarget(zone);
    }
    return {
      "data-drop": target === zone || undefined, onDragEnter: accept, onDragOver: accept,
      onDragLeave: (e: DragEvent) => {
        if (!(e.relatedTarget instanceof Node && e.currentTarget.contains(e.relatedTarget))) setTarget("");
      },
      onDrop: async (e: DragEvent) => {
        const key = e.dataTransfer.getData(PAPER_DRAG_TYPE);
        if (!key) return;
        e.preventDefault(); setTarget("");
        const item = savedItems.find(entry => entry.paper.item_key === key) ?? localItems.find(entry => entry.paper.item_key === key);
        if (item && await add(row.id, item.paper)) setMessage(`已加入文件夹「${row.name}」`);
      },
    };
  }
  const deletePaper = useCallback(async (item: ShelfItem) => {
    if (!item.local || !window.confirm(`删除《${item.local.title}》及其本地对话、高亮和截图？`)) return;
    try {
      await request(paperPath(item.local.id), { method: "DELETE" });
      const rows = getCached<Paper[]>(papersKey);
      if (rows) setCached(papersKey, rows.filter(p => p.id !== item.local!.id));
      invalidateCache(papersKey);
      invalidateCache(savedItemsKey);
      retry();
    } catch (e) { setMessage(errorMessage(e)); }
  }, [retry]);
  const removeFromView = useCallback((item: ShelfItem) => { void toggle(view, item.paper); }, [view, toggle]);
  function paperSection(heading: string, items: ShelfItem[], isHistory: boolean) {
    const visible = items.filter(matches);
    const loading = isHistory ? history === undefined : saved === undefined;
    const error = isHistory ? historyError : savedError;
    const missing = !root && !section && !folder && !!index;
    const emptyTitle = keyword ? "没有找到匹配的论文" : view === "uploads" ? "还没有上传 PDF"
      : isHistory ? "还没有阅读足迹" : view === READ_LATER ? "稍后读队列为空" : "此文件夹中还没有论文";
    const hint = keyword ? "试试其他标题、作者或 arXiv ID。" : isHistory ? "探索并打开一篇论文，或上传自己的 PDF。"
      : view === READ_LATER ? "点击论文上的时钟，即可留到下次阅读。" : "从阅读足迹拖入论文，或在探索页点击收藏。";
    return <section className="library-papers"><h2>{heading}</h2>
      {isHistory && root && <p className="library-section-hint">最近打开过的论文 · 可拖入上方文件夹整理</p>}
      {error && <div className="notice" role="alert">{error} <button className="btn" onClick={isHistory ? retryHistory : retrySaved}>重试</button></div>}
      {visible.length > 0 ? <div className="library-paper-grid">{visible.map(item =>
        <LibraryShelfCard key={isHistory ? item.local!.id : item.paper.item_key} item={item}
          folders={tags.get(item.paper.item_key) ?? emptyTags}
          disabled={busy || working} onOpen={onOpen}
          onRemove={customView ? removeFromView : undefined}
          onDelete={view === "history" ? deletePaper : undefined} />)}</div> :
        !error && (isHistory || !indexFailed) && (loading ? <p className="library-loading" role="status">正在加载文献库…</p> :
          missing ? <div className="library-empty"><FolderClosed />
            <h3>找不到这个文件夹</h3><button className="btn" onClick={() => onView("")}>返回文献库</button>
          </div> : <div className="library-empty">{keyword ? <Search /> : folder ? <FolderClosed /> : <Library />}
            <h3>{emptyTitle}</h3><p>{hint}</p>
            {keyword ? <button className="btn" onClick={() => setQuery("")}>清除搜索</button> :
              view === "uploads" ? <button className="btn" disabled={busy} onClick={onUpload}><Upload />上传 PDF</button> :
              <button className="btn" onClick={onExplore}><Compass />探索论文</button>}
          </div>)}
    </section>;
  }

  return <div className="library-workspace" data-sidebar={sidebar} onDragEnd={() => setTarget("")}>
    {sidebar && <>
      <button className="library-backdrop" aria-label="收起侧栏" onClick={() => setSidebar(false)} />
      <aside id="library-sidebar" className="library-sidebar" aria-label="文献库侧栏">
        <nav aria-label="文献库视图">{sections.map(({id, name, icon: Icon}) => {
          const later = id === READ_LATER ? folders.find(f => f.id === id) : undefined;
          return <div className="library-side-row" key={id} {...(later ? dropZone(later, "side-" + id) : {})}>
            <button className="library-nav" aria-current={view === id ? "page" : undefined} onClick={() => onView(id)}>
              <Icon /><span>{name}</span>{later && <small>{later.item_count}</small>}
            </button>
          </div>;
        })}</nav>
        <div className="library-side-heading"><h2>文件夹</h2>
          <button className="icon-btn" title="新建文件夹" aria-label="新建文件夹" onClick={() => beginEdit({ parentId: null, location: "sidebar" })}><Plus /></button>
        </div>
        {editing?.location === "sidebar" && !editing.id && !editing.parentId && editor()}
        {tree.map(({ folder: row, ancestors }) => {
          if (row.is_system || ancestors.some(parent => collapsed.has(parent.id))) return null;
          const expanded = !collapsed.has(row.id);
          const indent = ancestors.length * 14;
          return <Fragment key={row.id}>
            <div className="library-side-row library-tree-row" style={{ paddingInlineStart: indent }}
              {...dropZone(row, "side-" + row.id)}>
              {editing?.id === row.id && editing.location === "sidebar" ? editor() : <>
                {row.child_count > 0 ? <button className="library-tree-toggle" aria-expanded={expanded}
                  aria-label={`${expanded ? "收起" : "展开"}「${row.name}」`} onClick={() => setExpanded(row.id, !expanded)}>
                  {expanded ? <ChevronDown /> : <ChevronRight />}
                </button> : <span className="library-tree-spacer" />}
                <button className="library-nav" title={row.name} aria-current={view === row.id ? "page" : undefined} onClick={() => onView(row.id)}>
                  <FolderClosed /><span>{row.name}</span><small>{row.total_item_count}</small>
                </button>{tools(row, "sidebar", ancestors.length + 1)}
              </>}
            </div>
            {expanded && editing?.location === "sidebar" && !editing.id && editing.parentId === row.id &&
              <div style={{ marginInlineStart: indent + 14 }}>{editor()}</div>}
          </Fragment>;
        })}
      </aside>
    </>}
    <main className="library-main">
      <header className="library-bar">
        <button className="icon-btn" aria-controls="library-sidebar" aria-expanded={sidebar} aria-label="切换侧栏" title="切换侧栏"
          onClick={() => setSidebar(v => !v)}><PanelLeft /></button>
        <h1 className="library-crumb">{root ? "文献库" : <>
          <button onClick={() => onView("")}>文献库</button>
          {selected?.ancestors.map(parent => <Fragment key={parent.id}><ChevronRight />
            <button title={parent.name} onClick={() => onView(parent.id)}>{parent.name}</button></Fragment>)}
          <ChevronRight /><span aria-current="page" title={title}>{title}</span>
        </>}</h1>
        {customView && tools(folder, "main", selected.ancestors.length + 1)}
        <label className="library-search"><Search /><input ref={search} type="search" value={query} placeholder="搜索文献库" aria-label="搜索文献库"
          onChange={e => setQuery(e.target.value)} /></label>
        {canCreate && <button className="btn library-new" title={createLabel} aria-label={createLabel}
          onClick={() => beginEdit({ parentId, location: "main" })}><Plus /><span>{createLabel}</span></button>}
        <button className="btn library-upload" title="上传 PDF" aria-label="上传 PDF" disabled={busy} onClick={onUpload}><Upload /><span>上传 PDF</span></button>
      </header>
      <div ref={scroll} className="library-scroll">
        {editing?.location === "main" && (editing.id || (!root && !customView)) && <div className="library-inline-editor">{editor()}</div>}
        {(root || (customView && canCreate)) && <section className={root ? "library-folders" : "library-folders library-subfolders"}><h2>{root ? "文件夹" : "子文件夹"}</h2>
          <div className="library-folder-grid">{children.filter(row => row.name.toLocaleLowerCase().includes(keyword)).map(row =>
            <button className="library-folder-card" key={row.id} onClick={() => onView(row.id)} {...dropZone(row, row.id)}>
              <span className="library-folder-box"><span className="library-folder-icon"><FolderClosed /></span>
                {row.preview_items?.length ? <span className="library-fan">{row.preview_items.map(item =>
                  <span key={item.item_key}><LibraryCover item={item} /></span>)}</span> : <small>将论文拖到这里</small>}
                {target === row.id && <span className="library-drop-label">松开加入「{row.name}」</span>}
              </span>
              <strong>{row.name}</strong><small>{[row.child_count > 0 && `${row.child_count} 个子文件夹`, row.total_item_count > 0 && `${row.total_item_count} 篇论文`].filter(Boolean).join(" · ") || "空文件夹"}</small>
            </button>)}
            {editing?.location === "main" && !editing.id ? <div className="library-create-card"><FolderPlus />{editor()}</div> :
              <button className="library-create-card" onClick={() => beginEdit({ parentId, location: "main" })}><Plus />{createLabel}</button>}
          </div>
        </section>}
        {indexFailed && <button className="btn" onClick={retry}>重新加载文件夹</button>}
        {root ? <>
          {(recentItems.length > 0 || savedError) && paperSection("最近收藏", recentItems, false)}
          {paperSection("阅读足迹", localItems, true)}
        </> : localView ? paperSection(title, view === "uploads" ? localItems.filter(item => item.local?.source === "upload") : localItems, true)
          : paperSection(customView ? "论文" : title, directItems, false)}
      </div>
    </main>
    {message && <div className="app-toast" role="status">{message}</div>}
  </div>;
}
