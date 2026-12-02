import { readerError } from '../i18n/reader'
import { useI18n } from '../i18n'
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
  const { locale, t } = useI18n()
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
    <img className="ps-clip-image" src={url} alt={crop.caption || t('reader.captureFromPage', { page: crop.page })} loading="lazy"/>
    <div className="ps-clip-content">
      <div className="ps-section-heading"><span className="ps-page">{t('reader.pageShort', { page: crop.page })}</span>
        <div className="ps-icon-row">
          <a className="icon-btn" href={url} download={paperId + '-p' + crop.page + '-' + crop.id + '.png'} aria-label={t('reader.downloadPng')} title={t('reader.downloadPng')}><Download size={15}/></a>
          <button className="icon-btn" type="button" disabled={busy} onClick={() => setConfirmDelete(true)} aria-label={t('reader.deleteClip')} title={t('reader.deleteClip')}><Trash2 size={15}/></button>
        </div>
      </div>
      <label className="ps-check"><input type="checkbox" checked={crop.is_ppt_clip} disabled={busy}
        onChange={() => apply('ppt')} />{t('reader.markClip')}</label>
      <label className="ps-field">{t('reader.caption')}
        <textarea value={caption} rows={2} disabled={busy} placeholder={t('reader.addCaption')} onChange={e => setEdit(e.target.value)} />
      </label>
      {confirmDelete ? <div className="ps-delete">
        <p>{t('reader.confirmDeleteClip')}</p>
        <div className="ps-actions">
          <button className="btn" type="button" disabled={busy} onClick={() => setConfirmDelete(false)}>{t('reader.cancel')}</button>
          <button className="btn ps-danger" type="button" disabled={busy} onClick={() => apply('delete')}>{t('reader.confirmDelete')}</button>
        </div>
      </div> : caption !== crop.caption && <button className="btn" type="button" disabled={busy} onClick={() => apply('save')}>{t('reader.saveCaption')}</button>}
      {error && <p className="notice" role="alert">{readerError(error, locale)}</p>}
    </div>
  </article>
}

export default function PptClipsDrawer({ paper, onClose, onCrop, onDelete }: {
  paper: PaperDetail; onClose: () => void; onCrop: (c: Crop) => void; onDelete: (id: string) => void
}) {
  const { t } = useI18n()
  const [pending, setPending] = useState(0)
  const [filter, setFilter] = useState<'ppt' | 'all'>('ppt')
  const clips = paper.crops.filter(crop => crop.is_ppt_clip)
  const visible = filter === 'ppt' ? clips : paper.crops
  return <Dialog drawer title={`${t('reader.slides')} (${clips.length})`} onClose={onClose} locked={pending > 0}>
    <div className="ps-switch ps-clip-filter" role="group" aria-label={t('reader.filterCaptures')}>
      <button type="button" aria-pressed={filter === 'ppt'} onClick={() => setFilter('ppt')}>{t('reader.slides')} ({clips.length})</button>
      <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>{t('reader.allCaptures')} ({paper.crops.length})</button>
    </div>
    {visible.length ? <div className="ps-clip-grid">
      {visible.map(c => <Clip key={c.id} paperId={paper.id} crop={c} onCrop={onCrop} onDelete={onDelete}
        onBusy={delta => setPending(p => p + delta)} />)}
    </div> : <div className="ps-empty"><Image size={28} strokeWidth={1.5} />
      <h3>{filter === 'ppt' ? t('reader.noClips') : t('reader.noCaptures')}</h3>
      <p>{paper.crops.length ? t('reader.saveClipHint') : t('reader.captureHintEmpty')}</p>
    </div>}
  </Dialog>
}
