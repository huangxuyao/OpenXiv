import { useI18n } from "../i18n";
import { memo, useMemo, useId, useLayoutEffect, useRef, useState } from "react";
import { Bookmark, Clock, Plus } from "lucide-react";
import { collectable, folderDisplayName, READ_LATER, useCollections } from "../api/collections";
import type { FeedItem, Paper } from "../types";

type Collectable = ReturnType<typeof collectable>;

function FolderPicker({ paper }: { paper: Collectable }) {
  const { t } = useI18n();
  const laterLabel = t("library.later");
  const { index, tree, working, toggle, create, retry } = useCollections();
  const ids = index?.memberships[paper.item_key] ?? [];
  const [name, setName] = useState("");
  return <>
    <div className="folder-checks">{index ? tree.map(({ folder, ancestors }) =>
      <label key={folder.id} style={{ paddingInlineStart: 9 + ancestors.length * 14 }}
        title={[...ancestors, folder].map(row => folderDisplayName(row, laterLabel)).join(" › ")}><input type="checkbox" checked={ids.includes(folder.id)}
        onChange={() => void toggle(folder.id, paper)} /><span>{folderDisplayName(folder, laterLabel)}</span></label>)
      : <button className="btn" onClick={retry}>{t("library.reloadFolders")}</button>}</div>
    <form className="folder-input" onSubmit={async e => {
      e.preventDefault();
      if (name.trim() && await create(name.trim(), { paper })) setName("");
    }}>
      <button type="submit" disabled={!index || !name.trim() || working} aria-label={t("library.createAndSave")}><Plus /></button>
      <input aria-label={t("library.createAndSave")} placeholder={t("library.createFolder")} value={name} onChange={e => setName(e.target.value)} />
    </form>
  </>;
}

const SaveControls = memo(function SaveControls({ paper, saved, later, ready, toggle }: {
  paper: Collectable; saved: boolean; later: boolean; ready: boolean;
  toggle: ReturnType<typeof useCollections>["toggle"];
}) {
  const { t } = useI18n();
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
      aria-label={t("library.save")} title={t("library.save")} aria-expanded={open} data-active={saved}>
      <Bookmark /><span>{t("library.save")}</span>
    </button>
    <button className="save-action" type="button" disabled={!ready} aria-label={t("library.later")} title={t("library.later")}
      aria-pressed={later} onClick={() => void toggle(READ_LATER, paper)}><Clock /><span>{t("library.later")}</span></button>
    <div id={id} popover="auto" ref={panel} role="dialog" aria-label={t("library.saveTo")} className="collection-popover"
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
