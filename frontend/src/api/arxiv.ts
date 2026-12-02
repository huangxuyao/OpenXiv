import type { FeedItem } from "../types";

const idPattern = /^(\d{2}(?:0[1-9]|1[0-2])\.\d{4,5}|[a-z][a-z0-9.-]*\/\d{2}(?:0[1-9]|1[0-2])\d{3})(?:v[1-9]\d*)?$/;

export function normalizeArxiv(input: string) {
  const value = input.trim();
  const direct = idPattern.exec(value);
  if (direct) return direct[1];
  const match = /^(?:https?:\/\/)?(?:www\.)?(arxiv|alphaxiv)\.org\/([^/?#]+)\/([^?#]+?)(?:[?#].*)?$/i.exec(value);
  if (!match) return null;
  const modes = match[1].toLowerCase() === "arxiv" ? ["abs", "pdf", "html"] : ["abs", "pdf", "overview"];
  const path = match[3].replace(/\/$/, "");
  const id = match[2] === "pdf" ? path.replace(/\.pdf$/, "") : path;
  return modes.includes(match[2]) ? idPattern.exec(id)?.[1] ?? null : null;
}

export function coverUrl(item: Pick<FeedItem, "arxiv_id" | "image_url">) {
  const params = new URLSearchParams();
  if (item.image_url) params.set("url", item.image_url);
  if (item.arxiv_id) params.set("arxiv_id", item.arxiv_id);
  return params.size ? "/api/discover/cover?" + params : undefined;
}
