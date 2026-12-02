import { collectable } from "./collections";
import { getCached, invalidateCache, loadCached, papersKey, savedItemsKey, setCached } from "./cache";
import type { FeedItem, Paper, PaperDetail } from "../types";

export type SavedItem = FeedItem & { item_key: string; last_added_at?: string; saved_at: string };

export interface ShelfItem {
  paper: ReturnType<typeof collectable>;
  local?: Paper;
  date: string;
}

export function localShelfItem(local: Paper): ShelfItem {
  return { paper: { ...collectable(local), local_paper_id: local.id }, local, date: local.updated_at };
}

export function savedShelf(saved: SavedItem[], history: ShelfItem[]): ShelfItem[] {
  const locals = new Map<string, Paper>();
  for (const { paper, local } of history) {
    if (local && !locals.has(paper.item_key)) locals.set(paper.item_key, local);
  }
  // The items endpoint already orders memberships by their most recent addition.
  return saved.map(paper => {
    const local = locals.get(paper.item_key);
    return {
      paper: local ? { ...paper, local_paper_id: local.id } : paper,
      local,
      date: paper.last_added_at ?? paper.saved_at,
    };
  });
}

export function recordIngest(paper: Paper | PaperDetail) {
  const rows = getCached<Paper[]>(papersKey);
  if (rows) {
    let summary: Paper = paper;
    if ("messages" in paper) {
      const { messages, highlights, crops, translations, overview, ...metadata } = paper;
      summary = metadata;
    }
    setCached(papersKey, [summary, ...rows.filter(row => row.id !== paper.id)]
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at)));
  }
  // Ingest can also link a previously saved catalog item to its new local PDF.
  for (const key of [papersKey, savedItemsKey]) {
    invalidateCache(key);
    void loadCached(key).catch(() => {});
  }
}
