import ConfirmDeleteDialog from "./ConfirmDeleteDialog";
import { useI18n } from "../i18n";
import { useState } from "react";
import { Check, Pencil, Plus, Trash2, X } from "lucide-react";
import { folderDisplayName, useCollections, type Folder } from "../api/collections";

export default function CollectionFilters({ selected, onSelect }: {
  selected: string; onSelect: (id: string) => void;
}) {
  const { t } = useI18n();
  const { index, working, create, rename, remove, retry } = useCollections();
  const [deleteTarget, setDeleteTarget] = useState<Folder | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [name, setName] = useState("");
  if (!index) return <button className="btn" onClick={retry}>{t("library.reloadFolders")}</button>;
  function edit(id: string, initial: string) { setName(initial); setEditing(id); }
  return <div className="collection-filters" role="group" aria-label={t("library.savedFolders")}>
    <button className="folder-pill" aria-pressed={!selected} onClick={() => { setEditing(null); onSelect(""); }}>
      {t("library.allSaved")} <small>({Object.keys(index.memberships).length})</small></button>
    {index.collections.map(folder => <div className="folder-group" key={folder.id}>
      <button className="folder-pill" aria-pressed={folder.id === selected} onClick={() => { setEditing(null); onSelect(folder.id); }}>
        {folderDisplayName(folder, t("library.later"))} <small>({folder.item_count})</small></button>
      {!folder.is_system && folder.id === selected && <div className="folder-tools">
        <button className="icon-btn" title={t("library.rename")} aria-label={t("library.rename")} disabled={working}
          onClick={() => edit(folder.id, folder.name)}><Pencil /></button>
        <button className="icon-btn" title={t("library.deleteFolder")} aria-label={t("library.deleteFolder")} disabled={working}
          onClick={() => setDeleteTarget(folder)}><Trash2 /></button>
      </div>}
    </div>)}
    {editing === null ? <button className="new-folder" onClick={() => edit("", "")}><Plus />{t("library.createFolder")}</button>
      : <form className="folder-input" onSubmit={async e => {
        e.preventDefault();
        if (name.trim() && await (editing ? rename(editing, name.trim()) : create(name.trim()))) setEditing(null);
      }}>
        <input autoFocus aria-label={editing ? t("library.newName") : t("library.folderName")} placeholder={t("library.folderName")} value={name}
          onChange={e => setName(e.target.value)} onKeyDown={e => { if (e.key === "Escape") setEditing(null); }} />
        <button disabled={working || !name.trim()} aria-label={t("library.saveName")}><Check /></button>
        <button type="button" aria-label={t("library.cancel")} onClick={() => setEditing(null)}><X /></button>
      </form>}
    {deleteTarget && <ConfirmDeleteDialog title={t("library.deleteFolder")}
      message={t("library.confirmDeleteTree", { name: deleteTarget.name })} onCancel={() => setDeleteTarget(null)}
      onDelete={async () => {
        setDeleteTarget(null);
        if (await remove(deleteTarget.id)) { setEditing(null); onSelect(""); }
      }} />}
  </div>;
}
