import { useI18n } from '../i18n'
import { localizeError } from '../i18n/errors'
import { useEffect, useRef, useState } from 'react'
import { Check, Download, ExternalLink, FileText, Presentation, RotateCcw } from 'lucide-react'
import type { PaperDetail, Settings } from '../types'
import { cropImage, download, errorMessage, json, paperPath, request } from '../api/client'
import Dialog from './Dialog'
import Markdown from './Markdown'
import { SkillSelector, useSkillSelection } from './SkillSelector'

interface Props {
  paper: PaperDetail
  settings: Settings | null
  onClose: () => void
  onPublished: (url: string) => void
  onSettings: () => void
}
interface Draft { title: string; markdown: string }
interface Result { url: string; document_id: string; uploaded_crops: number; warnings: string[] }
const archiveExports = [
  { format: 'docx', label: 'settings.archive.docx', icon: FileText },
  { format: 'pptx', label: 'settings.archive.pptx', icon: Presentation },
  { format: 'markdown', label: 'settings.archive.markdown', icon: Download },
] as const
type Export = typeof archiveExports[number]['format']
type Action = 'draft' | 'publish' | Export

function FeishuLink({ url, label }: { url: string; label: string }) {
  return /^https?:\/\//i.test(url) ? <a className="ps-link" href={url} target="_blank" rel="noreferrer">
    {label}<ExternalLink size={14} />
  </a> : <span>{url}</span>
}

export default function FeishuArchiveModal(props: Props) {
  return <Archive key={props.paper.id} {...props} />
}

function Archive({ paper, settings, onClose, onPublished, onSettings }: Props) {
  const { t, locale } = useI18n()
  const clips = paper.crops
  const [selection, setSelection] = useState(() => clips.filter(c => c.is_ppt_clip).map(c => c.id))
  const ids = clips.map(c => c.id).filter(id => selection.includes(id))
  const [skillId, setSkillId] = useSkillSelection('archive')
  const [draft, setDraft] = useState<Draft | null>(null)
  const [editing, setEditing] = useState(false)
  const [location, setLocation] = useState<'default' | 'library' | 'custom'>('default')
  const [node, setNode] = useState('')
  const [result, setResult] = useState<Result | null>(null)
  const [error, setError] = useState<{ message: string; action: Action } | null>(null)
  const [pending, setPending] = useState<Action | null>(null)
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])
  const configuredTarget = settings?.feishu.target_title || settings?.feishu.parent_node_token || settings?.feishu.wiki_url

  async function run(action: Action) {
    if (active.current || (result && (action === 'draft' || action === 'publish'))) return
    const controller = new AbortController()
    active.current = controller
    setPending(action)
    setError(null)
    try {
      if (action === 'draft') {
        const next = await request<Draft>(paperPath(paper.id, '/archive/draft'), {
          ...json('POST', { output_lang: locale, include_crop_ids: ids, skill_id: skillId || undefined }), signal: controller.signal,
        })
        if (!controller.signal.aborted) setDraft(next)
      } else if (draft && action === 'publish') {
        const parent = location === 'default' ? null : location === 'custom' ? node.trim() : ''
        const response = await request<Result>(paperPath(paper.id, '/archive/publish'), {
          ...json('POST', { title: draft.title.trim(), markdown: draft.markdown, crop_ids: ids, parent_node_token: parent }),
          signal: controller.signal,
        })
        if (!controller.signal.aborted) {
          setResult(response)
          onPublished(response.url)
        }
      } else if (action !== 'publish' && draft) {
        const extension = action === 'markdown' ? 'md' : action
        const filename = draft.title.trim().replace(/[<>:"/\\|?*\u0000-\u001f]/g, '-').slice(0, 120)
        await download(paperPath(paper.id, `/archive/export/${action}`), `${filename}.${extension}`, {
          ...json('POST', { title: draft.title.trim(), markdown: draft.markdown, crop_ids: ids }),
          signal: controller.signal,
        })
      }
    } catch (e) {
      if (!controller.signal.aborted) {
        setError({ message: errorMessage(e), action })
      }
    } finally {
      if (!controller.signal.aborted) setPending(null)
      active.current = null
    }
  }

  const invalidDraft = !draft?.title.trim() || !draft.markdown.trim()

  return <Dialog title={t('settings.archive.title')} onClose={onClose} locked={pending === 'publish'} footer={
    draft ? <div className="ps-archive-actions" aria-label={t('settings.archive.actions')} role="group">
      {archiveExports.map(({ format, label, icon: Icon }) => <button type="button" key={format} className="btn"
        disabled={!!pending || invalidDraft} onClick={() => run(format)}>
        <Icon />{pending === format ? t('settings.archive.exporting') : t(label)}
      </button>)}
      {result ? <button type="button" className="btn primary" onClick={onClose}>{t('settings.archive.done')}</button> :
        <button type="button" className="btn primary" disabled={!!pending || invalidDraft ||
          (location === 'custom' && !/^[a-zA-Z0-9][a-zA-Z0-9_-]*$/.test(node.trim()))} onClick={() => run('publish')}>
          {pending === 'publish' ? t('settings.archive.publishing') : t('settings.archive.publish')}
        </button>}
    </div> : <>
      <button type="button" className="btn" onClick={onClose}>{t('settings.cancel')}</button>
      <button type="button" className="btn primary" disabled={!!pending} onClick={() => run('draft')}>
        {pending === 'draft' ? t('settings.archive.generatingPreview') : t('settings.archive.generatePreview')}
      </button>
    </>
  }>
    {error && <p className="notice" role="alert">
      {localizeError(error.message, locale)}{error.action === 'publish' && <> {t('settings.archive.publishHint')}</>}
    </p>}
    {result ? <section className="ps-section">
      <h3 className="ps-success"><Check size={18}/>{t('settings.archive.created')}</h3>
      <p>{draft?.title}</p>
      <p className="ps-help">{t('settings.archive.embedded', { count: result.uploaded_crops })}</p>
      <FeishuLink url={result.url} label={t('settings.archive.open')} />
      {!!result.warnings?.length && <div className="notice" role="status">
        <strong>{t('settings.archive.missingAssets')}</strong>
        <ul>{result.warnings.map((warning, i) => {
          const crop = /^Crop (.+?) \(page (\d+)\): ([\s\S]*)$/.exec(warning)
          return <li key={i}>{crop
            ? t('settings.archive.cropWarning', { id: crop[1], page: crop[2], detail: localizeError(crop[3], locale) })
            : localizeError(warning, locale)}</li>
        })}</ul>
      </div>}
    </section> : <fieldset className="ps-form ps-archive-form" disabled={!!pending}>
      <section className="ps-section">
        {!draft && <>
          <h3 className="ps-paper-title">{paper.title}</h3>
          <p className="ps-help">{t('settings.archive.summary', { highlights: paper.highlights.length, messages: paper.messages.length })}</p>
          <div className="ps-actions"><span className="ps-target">{t('settings.archive.model')} <strong>{settings?.archive_model?.model || t('settings.archive.unconfigured')}</strong></span>
            <button className="btn" type="button" onClick={onSettings}>{t('settings.archive.configure')}</button></div>
        </>}
        <div className="ps-archive-skill">
          <SkillSelector role="archive" value={skillId} onChange={setSkillId} />
          {draft && <button type="button" className="btn" onClick={() => run('draft')}>
            <RotateCcw />{pending === 'draft' ? t('settings.archive.generating') : t('settings.archive.regenerate')}
          </button>}
        </div>
      </section>
      {draft && <section className="ps-section">
        <label className="ps-field">{t('settings.archive.documentTitle')}
          <input value={draft.title} onChange={e => setDraft({ ...draft, title: e.target.value })} />
        </label>
        <div className="ps-section-heading">
          <h3>{t('settings.archive.body')}</h3>
          <div className="ps-switch" role="group" aria-label={t('settings.archive.bodyMode')}>
            <button type="button" aria-pressed={!editing} onClick={() => setEditing(false)}>{t('settings.archive.preview')}</button>
            <button type="button" aria-pressed={editing} onClick={() => setEditing(true)}>{t('settings.archive.edit')}</button>
          </div>
        </div>
        {editing ? <textarea className="ps-markdown-editor" aria-label={t('settings.archive.editor')} rows={12}
          value={draft.markdown} onChange={e => setDraft({ ...draft, markdown: e.target.value })} /> :
          <div className="ps-archive-preview"><Markdown>{draft.markdown}</Markdown></div>}
      </section>}
      {!!clips.length && <section className="ps-section">
        <h3>{t('settings.archive.screenshots')} <span className="ps-count">{ids.length}/{clips.length}</span></h3>
        <div className="ps-archive-clips">
          {clips.map(c => <label className="ps-archive-clip" key={c.id}>
            <input type="checkbox" checked={ids.includes(c.id)} onChange={e => {
              const checked = e.target.checked
              setSelection(previous => checked ? [...previous, c.id] : previous.filter(id => id !== c.id))
            }}/>
            <img src={cropImage(paper.id, c.id)} alt="" loading="lazy"/>
            <span><small className="ps-page">{t('settings.archive.page', { page: c.page })}</small>{c.caption || t('settings.archive.untitledCrop')}</span>
          </label>)}
        </div>
      </section>}
      {draft && <section className="ps-section">
        <label className="ps-field">{t('settings.archive.destination')}
          <select value={location} onChange={e => setLocation(e.target.value as typeof location)}>
            <option value="default">{t('settings.archive.defaultTarget', { target: configuredTarget || t('settings.archive.library') })}</option>
            <option value="library">{t('settings.archive.library')}</option>
            <option value="custom">{t('settings.archive.customTarget')}</option>
          </select>
        </label>
        {location === 'custom' && <label className="ps-field">{t('settings.archive.parentToken')}
          <input value={node} placeholder={t('settings.archive.tokenHint')} spellCheck={false} onChange={e => setNode(e.target.value)} />
        </label>}
        {paper.feishu_url && <p className="ps-help">{t('settings.archive.newDocument')} <FeishuLink url={paper.feishu_url} label={t('settings.archive.previous')} /></p>}
      </section>}
    </fieldset>}
  </Dialog>
}
