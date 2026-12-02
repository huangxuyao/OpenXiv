import { useState } from "react";
import { Check, Pencil, Plus, Trash2, X } from "lucide-react";
import { useCollections } from "../api/collections";

export default function CollectionFilters({ selected, onSelect }: {
  selected: string; onSelect: (id: string) => void;
}) {
  const { index, working, create, rename, remove, retry } = useCollections();
  const [editing, setEditing] = useState<string | null>(null);
  const [name, setName] = useState("");
  if (!index) return <button className="btn" onClick={retry}>重新加载文件夹</button>;
  function edit(id: string, initial: string) { setName(initial); setEditing(id); }
  return <div className="collection-filters" role="group" aria-label="收藏文件夹">
    <button className="folder-pill" aria-pressed={!selected} onClick={() => { setEditing(null); onSelect(""); }}>
      全部收藏 <small>({Object.keys(index.memberships).length})</small></button>
    {index.collections.map(folder => <div className="folder-group" key={folder.id}>
      <button className="folder-pill" aria-pressed={folder.id === selected} onClick={() => { setEditing(null); onSelect(folder.id); }}>
        {folder.name} <small>({folder.item_count})</small></button>
      {!folder.is_system && folder.id === selected && <div className="folder-tools">
        <button className="icon-btn" title="重命名文件夹" aria-label="重命名文件夹" disabled={working}
          onClick={() => edit(folder.id, folder.name)}><Pencil /></button>
        <button className="icon-btn" title="删除文件夹" aria-label="删除文件夹" disabled={working} onClick={async () => {
          if (window.confirm(`删除「${folder.name}」？仅收在此文件夹中的论文将移出收藏。`) && await remove(folder.id)) {
            setEditing(null); onSelect("");
          }
        }}><Trash2 /></button>
      </div>}
    </div>)}
    {editing === null ? <button className="new-folder" onClick={() => edit("", "")}><Plus />新建文件夹</button>
      : <form className="folder-input" onSubmit={async e => {
        e.preventDefault();
        if (name.trim() && await (editing ? rename(editing, name.trim()) : create(name.trim()))) setEditing(null);
      }}>
        <input autoFocus aria-label={editing ? "文件夹新名称" : "文件夹名称"} placeholder="文件夹名称" value={name}
          onChange={e => setName(e.target.value)} onKeyDown={e => { if (e.key === "Escape") setEditing(null); }} />
        <button disabled={working || !name.trim()} aria-label="保存名称"><Check /></button>
        <button type="button" aria-label="取消" onClick={() => setEditing(null)}><X /></button>
      </form>}
  </div>;
}
