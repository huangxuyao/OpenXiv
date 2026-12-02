import { memo, useState } from "react";
import { FolderClosed, Trash2, X } from "lucide-react";
import { coverUrl } from "../api/arxiv";
import { paperPath } from "../api/client";
import type { Folder, PreviewItem } from "../api/collections";
import type { FeedItem } from "../types";
import type { ShelfItem } from "../api/library";
import CollectionPopover from "./CollectionPopover";

export const PAPER_DRAG_TYPE = "application/x-openxiv-item-key";

export function LibraryCover({ item }: { item: PreviewItem }) {
  const src = item.local_paper_id ? paperPath(item.local_paper_id, "/cover") : coverUrl(item);
  const [failed, setFailed] = useState<string>();
  if (src && src !== failed) return <img className="library-cover" src={src} alt="" loading="lazy"
    decoding="async" draggable={false} onError={() => setFailed(src)} />;
  return <span aria-hidden="true" className="library-typeset"><strong>{item.title}</strong><i /><i /></span>;
}

function LibraryShelfCard({ item, folders, onOpen, onRemove, onDelete, disabled }: {
  item: ShelfItem; folders: Folder[]; onOpen: (paper: FeedItem) => void; onRemove?: (item: ShelfItem) => void;
  onDelete?: (item: ShelfItem) => void; disabled: boolean;
}) {
  const { paper, local, date } = item;
  const title = local?.title ?? paper.title;
  return <article className="library-shelf-card" draggable onDragStart={e => {
    if ((e.target as Element).closest(".library-cover-actions")) { e.preventDefault(); return; }
    e.dataTransfer.effectAllowed = "copy";
    e.dataTransfer.setData(PAPER_DRAG_TYPE, paper.item_key);
  }}>
    <div className="library-cover-frame">
      <LibraryCover item={paper} />
      <div className="library-cover-actions" onClick={e => e.stopPropagation()}>
        <CollectionPopover item={paper} />
        {onRemove && <button className="icon-btn" disabled={disabled} onClick={() => onRemove(item)} title="从文件夹移除" aria-label="从文件夹移除"><X /></button>}
        {onDelete && <button className="icon-btn" disabled={disabled} onClick={() => onDelete(item)} title="删除本地论文" aria-label="删除本地论文"><Trash2 /></button>}
      </div>
    </div>
    <h3><button className="library-open-paper" disabled={disabled} onClick={() => onOpen(paper)} title={title}>{title}</button></h3>
    <p className="library-paper-date"><time dateTime={date}>{local ? date.slice(0, 10) : "添加于 " + new Date(date).toLocaleDateString("zh-CN", {year: "numeric", month: "long", day: "numeric"})}</time>
      {local && " · " + local.page_count + " 页"}</p>
    {folders.length > 0 && <div className="library-tags">{folders.map(folder =>
      <span key={folder.id} title={folder.name}><FolderClosed />{folder.name}</span>)}</div>}
  </article>;
}

export default memo(LibraryShelfCard, (previous, next) =>
  previous.item === next.item && previous.disabled === next.disabled && previous.onOpen === next.onOpen &&
  previous.onRemove === next.onRemove && previous.onDelete === next.onDelete &&
  previous.folders.length === next.folders.length && previous.folders.every((folder, i) =>
    folder.id === next.folders[i].id && folder.name === next.folders[i].name));
