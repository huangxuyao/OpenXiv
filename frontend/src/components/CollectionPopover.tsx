import { memo, useMemo, useId, useLayoutEffect, useRef, useState } from "react";
import { Bookmark, Clock, Plus } from "lucide-react";
import { collectable, READ_LATER, useCollections } from "../api/collections";
import type { FeedItem, Paper } from "../types";

type Collectable = ReturnType<typeof collectable>;

function FolderPicker({ paper }: { paper: Collectable }) {
  const { index, tree, working, toggle, create, retry } = useCollections();
  const ids = index?.memberships[paper.item_key] ?? [];
  const [name, setName] = useState("");
  return <>
    <div className="folder-checks">{index ? tree.map(({ folder, ancestors }) =>
      <label key={folder.id} style={{ paddingInlineStart: 9 + ancestors.length * 14 }}
        title={[...ancestors, folder].map(row => row.name).join(" › ")}><input type="checkbox" checked={ids.includes(folder.id)}
        onChange={() => void toggle(folder.id, paper)} /><span>{folder.name}</span></label>)
      : <button className="btn" onClick={retry}>重新加载文件夹</button>}</div>
    <form className="folder-input" onSubmit={async e => {
      e.preventDefault();
      if (name.trim() && await create(name.trim(), { paper })) setName("");
    }}>
      <button type="submit" disabled={!index || !name.trim() || working} aria-label="新建文件夹并收藏"><Plus /></button>
      <input aria-label="新建文件夹并收藏" placeholder="新建文件夹" value={name} onChange={e => setName(e.target.value)} />
    </form>
  </>;
}

const SaveControls = memo(function SaveControls({ paper, saved, later, ready, toggle }: {
  paper: Collectable; saved: boolean; later: boolean; ready: boolean;
  toggle: ReturnType<typeof useCollections>["toggle"];
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();

  useLayoutEffect(() => {
    const popover = panel.current;
    const anchor = trigger.current;
    if (!open || !popover || !anchor) return;
    const position = () => {
      const rect = anchor.getBoundingClientRect();
      const height = popover.offsetHeight;
      const above = rect.bottom + height + 12 > window.innerHeight && rect.top > window.innerHeight - rect.bottom;
      popover.style.top = Math.max(6, Math.min(window.innerHeight - height - 6, above ? rect.top - height - 6 : rect.bottom + 6)) + "px";
      popover.style.left = Math.max(6, Math.min(rect.left, window.innerWidth - popover.offsetWidth - 6)) + "px";
    };
    position();
    const observer = new ResizeObserver(position);
    observer.observe(popover);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
    };
  }, [open]);

  return <div className="save-controls" onClick={e => e.stopPropagation()}>
    <button className="save-action bookmark-action" ref={trigger} type="button" popoverTarget={id}
      aria-label="收藏" title="收藏" aria-expanded={open} data-active={saved}>
      <Bookmark /><span>收藏</span>
    </button>
    <button className="save-action" type="button" disabled={!ready} aria-label="稍后读" title="稍后读"
      aria-pressed={later} onClick={() => void toggle(READ_LATER, paper)}><Clock /><span>稍后读</span></button>
    <div id={id} popover="auto" ref={panel} role="dialog" aria-label="收藏到文件夹" className="collection-popover"
      onToggle={e => setOpen(e.currentTarget.matches(":popover-open"))}>
      {open && <FolderPicker paper={paper} />}
    </div>
  </div>;
});

export default function CollectionPopover({ item }: { item: FeedItem | Paper }) {
  const { index, toggle } = useCollections();
  const paper = useMemo(() => collectable(item), [item]);
  const ids = index?.memberships[paper.item_key];
  return <SaveControls paper={paper} ready={!!index} saved={!!ids?.length}
    later={!!ids?.includes(READ_LATER)} toggle={toggle} />;
}
