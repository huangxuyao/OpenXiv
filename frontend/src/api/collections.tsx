import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { errorMessage, json, request } from "./client";
import type { SavedItem } from "./library";
import { getCached, invalidateCache, loadCached, savedItemsKey, setCached } from "./cache";
import { normalizeArxiv } from "./arxiv";
import type { FeedItem, Paper } from "../types";

export const READ_LATER = "read-later";
const base = "/api/collections";
export type PreviewItem = Pick<FeedItem, "title" | "arxiv_id" | "paper_id" | "local_paper_id" | "image_url"> & { item_key: string };

export interface Folder {
  preview_items: PreviewItem[];
  id: string;
  name: string;
  parent_id: string | null;
  item_count: number;
  total_item_count: number;
  child_count: number;
  is_system: boolean;
  created_at: string;
}
export function folderDisplayName(folder: Folder, readLater: string) {
  return folder.id === READ_LATER ? readLater : folder.name;
}

function folderTree(folders: Folder[]) {
  const children = new Map<string | null, Folder[]>();
  for (const folder of folders) {
    const siblings = children.get(folder.parent_id);
    if (siblings) siblings.push(folder);
    else children.set(folder.parent_id, [folder]);
  }
  const rows: { folder: Folder; ancestors: Folder[] }[] = [];
  function visit(parent: string | null, ancestors: Folder[]) {
    for (const folder of children.get(parent) ?? []) {
      rows.push({ folder, ancestors });
      visit(folder.id, [...ancestors, folder]);
    }
  }
  visit(null, []);
  return rows;
}

interface Index {
  collections: Folder[];
  memberships: Record<string, string[]>;
}

// Carry the discovery identity through ingest, including catalog papers without an arXiv ID.
export function collectable(item: FeedItem | Paper): FeedItem & { item_key: string } {
  if ("id" in item && item.source_item) return collectable(item.source_item);
  const feed: FeedItem = "id" in item ? {
    source: item.source, paper_id: item.id, title: item.title, arxiv_id: item.arxiv_id,
    authors: item.authors, abstract: item.abstract, summary: "", published_date: item.published_date,
  } : item;
  let key = feed.item_key;
  if (!key) {
    if (feed.arxiv_id) key = "arxiv:" + (normalizeArxiv(feed.arxiv_id) ?? feed.arxiv_id);
    else if ("id" in item) key = "local:" + item.id;
    else if (feed.source === "openalex" && feed.paper_id) key = "oa:" + feed.paper_id.replace(/^https?:\/\/openalex\.org\//i, "");
    else key = feed.source + ":" + (feed.paper_id || feed.pdf_url || feed.title);
  }
  return { ...feed, item_key: key };
}

interface Membership {
  id: string;
  key: string;
  present: boolean;
}

export function applyMembership(index: Index, { id, key, present }: Membership): Index {
  const previous = index.memberships[key] ?? [];
  if (previous.includes(id) === present) return index;
  const next = present ? [...previous, id] : previous.filter(value => value !== id);
  const memberships = { ...index.memberships };
  if (next.length) memberships[key] = next;
  else delete memberships[key];

  // The server counts distinct papers in a subtree, even across sibling folders.
  const parents = new Map(index.collections.map(f => [f.id, f.parent_id]));
  function subtreeMembership(ids: string[]) {
    const covered = new Set<string>();
    for (const member of ids) {
      let node: string | null | undefined = member;
      while (node && !covered.has(node)) {
        covered.add(node);
        node = parents.get(node);
      }
    }
    return covered;
  }
  const before = subtreeMembership(previous);
  const after = subtreeMembership(next);
  const collections = index.collections.map(folder => {
    const delta = Number(after.has(folder.id)) - Number(before.has(folder.id));
    if (!delta && folder.id !== id) return folder;
    return { ...folder, item_count: folder.item_count + (folder.id === id ? (present ? 1 : -1) : 0),
      total_item_count: folder.total_item_count + delta };
  });
  return { memberships, collections };
}

function useCollectionStore(onError: (message: string) => void) {
  const [index, setIndex] = useState<Index | null>(null);
  const tree = useMemo(() => folderTree(index?.collections ?? []), [index?.collections]);
  const [indexFailed, setIndexFailed] = useState(false);
  const [folderJobs, setFolderJobs] = useState(0);
  const confirmed = useRef<Index | null>(null);
  const visible = useRef<Index | null>(null);
  const pending = useRef<(Membership & { paper: SavedItem })[]>([]);
  const queue = useRef(Promise.resolve());
  const jobs = useRef(0);
  const sequence = useRef(0);

  const publish = useCallback(() => {
    visible.current = confirmed.current && pending.current.reduce(applyMembership, confirmed.current);
    setIndex(visible.current);
  }, []);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const serial = ++sequence.current;
    try {
      const result = await request<Index>(base, { signal });
      if (signal?.aborted || serial !== sequence.current) return;
      setIndexFailed(false);
      confirmed.current = result;
      publish();
    } catch (e) {
      if (!signal?.aborted && serial === sequence.current) {
        setIndexFailed(true);
        onError(errorMessage(e));
      }
    }
  }, [onError, publish]);
  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh]);

  const mutate = useCallback((path: string, options: RequestInit, edit?: Membership & { paper: SavedItem }) => {
    if (edit) {
      pending.current = [...pending.current, edit];
      if (visible.current) {
        visible.current = applyMembership(visible.current, edit);
        setIndex(visible.current);
      }
    } else setFolderJobs(n => n + 1);
    jobs.current++;
    const job = queue.current.then(async () => {
      try {
        await request(path, options);
        if (edit && confirmed.current) {
          confirmed.current = applyMembership(confirmed.current, edit);
          const rows = getCached<SavedItem[]>(savedItemsKey);
          if (rows && edit.present && !rows.some(row => row.item_key === edit.key)) {
            setCached(savedItemsKey, [edit.paper, ...rows]);
          } else if (rows && !confirmed.current.memberships[edit.key]) {
            setCached(savedItemsKey, rows.filter(row => row.item_key !== edit.key));
          }
        }
        return true;
      } catch (e) {
        onError(errorMessage(e));
        return false;
      } finally {
        sequence.current++;
        if (edit) {
          pending.current = pending.current.filter(other => other !== edit);
          publish();
        } else setFolderJobs(n => n - 1);
        if (--jobs.current === 0) {
          invalidateCache(savedItemsKey);
          void loadCached(savedItemsKey).catch(() => {});
          void refresh();
        }
      }
    });
    queue.current = job.then(() => {});
    return job;
  }, [onError, publish, refresh]);
  const membership = useCallback((id: string, paper: FeedItem, toggle: boolean) => {
    const item = collectable(paper);
    const key = item.item_key;
    const present = !toggle || !visible.current?.memberships[key]?.includes(id);
    const path = base + "/" + encodeURIComponent(id) + "/items";
    const edit = { id, key, present, paper: { ...item, saved_at: new Date().toISOString() } };
    return present ? mutate(path, json("POST", item), edit)
      : mutate(path + "?" + new URLSearchParams({ item_key: key }), { method: "DELETE" }, edit);
  }, [mutate]);
  const toggle = useCallback((id: string, paper: FeedItem) => membership(id, paper, true), [membership]);
  const add = useCallback((id: string, paper: FeedItem) => membership(id, paper, false), [membership]);
  const retry = useCallback(() => { void refresh(); }, [refresh]);
  const pendingItems = pending.current;
  return useMemo(() => ({
    pendingItems, index, tree, indexFailed, working: folderJobs > 0, retry, toggle, add,
    create: (name: string, options: { paper?: FeedItem; parent_id?: string | null } = {}) =>
      mutate(base, json("POST", { name, ...options })),
    rename: (id: string, name: string) => mutate(base + "/" + encodeURIComponent(id), json("PATCH", { name })),
    remove: (id: string) => mutate(base + "/" + encodeURIComponent(id), { method: "DELETE" }),
  }), [pendingItems, index, tree, indexFailed, folderJobs, retry, toggle, add, mutate]);
}
const Context = createContext<ReturnType<typeof useCollectionStore> | null>(null);
export function CollectionsProvider({ children, onError }: { children: ReactNode; onError: (message: string) => void }) {
  const store = useCollectionStore(onError);
  return <Context.Provider value={store}>{children}</Context.Provider>;
}
export function useCollections() {
  const store = useContext(Context);
  if (!store) throw new Error("Missing CollectionsProvider");
  return store;
}
