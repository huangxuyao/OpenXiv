import { useRef, useState } from 'react'
import { Download, Image, Trash2 } from 'lucide-react'
import { cropImage, errorMessage, json, paperPath, request } from '../api/client'
import type { Crop, PaperDetail } from '../types'
import Dialog from './Dialog'

interface ClipProps {
  paperId: string
  crop: Crop
  onCrop: (c: Crop) => void
  onDelete: (id: string) => void
  onBusy: (delta: number) => void
}

function Clip({ paperId, crop, onCrop, onDelete, onBusy }: ClipProps) {
  const [edit, setEdit] = useState<string | null>(null)
  const caption = edit ?? crop.caption
  const [error, setError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const url = cropImage(paperId, crop.id)

  async function apply(action: 'save' | 'ppt' | 'delete') {
    if (lock.current) return
    lock.current = true
    setBusy(true)
    onBusy(1)
    setError('')
    const path = paperPath(paperId, '/crops/' + encodeURIComponent(crop.id))
    try {
      if (action !== 'delete') {
        const patch = action === 'save' ? { caption } : { is_ppt_clip: !crop.is_ppt_clip }
        const result = await request<Crop>(path, json('PATCH', patch))
        onCrop(result)
        if (action === 'save') setEdit(null)
      } else {
        await request(path, { method: 'DELETE' })
        onDelete(crop.id)
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      onBusy(-1)
      lock.current = false
      setBusy(false)
    }
  }

  return <article className="ps-clip">
    <img className="ps-clip-image" src={url} alt={crop.caption || ('第 ' + crop.page + ' 页截图')} loading="lazy"/>
    <div className="ps-clip-content">
      <div className="ps-section-heading"><span className="ps-page">P.{crop.page}</span>
        <div className="ps-icon-row">
          <a className="icon-btn" href={url} download={paperId + '-p' + crop.page + '-' + crop.id + '.png'} aria-label="下载 PNG" title="下载 PNG"><Download size={15}/></a>
          <button className="icon-btn" type="button" disabled={busy} onClick={() => setConfirmDelete(true)} aria-label="删除此素材" title="删除此素材"><Trash2 size={15}/></button>
        </div>
      </div>
      <label className="ps-check"><input type="checkbox" checked={crop.is_ppt_clip} disabled={busy}
        onChange={() => apply('ppt')} />标为 PPT 素材</label>
      <label className="ps-field">图注
        <textarea value={caption} rows={2} disabled={busy} placeholder="添加图注…" onChange={e => setEdit(e.target.value)} />
      </label>
      {confirmDelete ? <div className="ps-delete">
        <p>删除此截图及其 PNG 文件？</p>
        <div className="ps-actions">
          <button className="btn" type="button" disabled={busy} onClick={() => setConfirmDelete(false)}>取消</button>
          <button className="btn ps-danger" type="button" disabled={busy} onClick={() => apply('delete')}>确认删除</button>
        </div>
      </div> : caption !== crop.caption && <button className="btn" type="button" disabled={busy} onClick={() => apply('save')}>保存图注</button>}
      {error && <p className="notice" role="alert">{error}</p>}
    </div>
  </article>
}

export default function PptClipsDrawer({ paper, onClose, onCrop, onDelete }: {
  paper: PaperDetail; onClose: () => void; onCrop: (c: Crop) => void; onDelete: (id: string) => void
}) {
  const [pending, setPending] = useState(0)
  const [filter, setFilter] = useState<'ppt' | 'all'>('ppt')
  const clips = paper.crops.filter(crop => crop.is_ppt_clip)
  const visible = filter === 'ppt' ? clips : paper.crops
  return <Dialog drawer title={`PPT 素材 (${clips.length})`} onClose={onClose} locked={pending > 0}>
    <div className="ps-switch ps-clip-filter" role="group" aria-label="截图筛选">
      <button type="button" aria-pressed={filter === 'ppt'} onClick={() => setFilter('ppt')}>PPT 素材 ({clips.length})</button>
      <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>全部截图 ({paper.crops.length})</button>
    </div>
    {visible.length ? <div className="ps-clip-grid">
      {visible.map(c => <Clip key={c.id} paperId={paper.id} crop={c} onCrop={onCrop} onDelete={onDelete}
        onBusy={delta => setPending(p => p + delta)} />)}
    </div> : <div className="ps-empty"><Image size={28} strokeWidth={1.5} />
      <h3>{filter === 'ppt' ? '还没有 PPT 素材' : '还没有截图'}</h3>
      <p>{paper.crops.length ? '在「全部截图」中勾选「标为 PPT 素材」即可收藏。' : '在论文中框选图片或公式，即可保存截图。'}</p>
    </div>}
  </Dialog>
}
