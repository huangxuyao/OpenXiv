import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { BookOpen, Check, Download, ExternalLink, FileText, Presentation, RotateCcw } from 'lucide-react'
import { cropImage, download, errorMessage, json, paperPath, request } from '../api/client'
import { useI18n } from '../i18n'
import { localizeError } from '../i18n/errors'
import type { ArchiveFormat, PaperDetail, Settings, SlideDeck, SlideSpec } from '../types'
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
interface DraftState { format: ArchiveFormat; title: string; markdown: string; deck: SlideDeck | null }
interface Result { url: string; document_id: string; uploaded_crops: number; warnings: string[] }
type ByFormat<T> = Partial<Record<ArchiveFormat, T>>
type Action = 'draft' | 'publish' | 'pptx' | 'docx' | 'markdown' | 'markdown-bundle'
const formats = ['lark', 'pptx', 'docx', 'markdown'] as const
const icons = { lark: BookOpen, pptx: Presentation, docx: FileText, markdown: Download }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
const isText = (value: unknown): value is string => typeof value === 'string'
const textList = (value: unknown) => Array.isArray(value) && value.every(isText)

// Both the draft endpoint and the JSON editor feed the same preview.
function readDeck(raw: unknown): SlideDeck {
  if (!isRecord(raw) || !isText(raw.title)) throw new Error('title')
  for (const key of ['subtitle', 'authors']) {
    if (raw[key] !== undefined && !isText(raw[key])) throw new Error(key)
  }
  if (!Array.isArray(raw.slides) || !raw.slides.length) throw new Error('slides')
  const slides = raw.slides.map((slide: unknown, index: number) => {
    const path = `slides[${index}]`
    if (!isRecord(slide) || !isText(slide.title)) throw new Error(path + '.title')
    for (const key of ['layout', 'kicker', 'summary', 'figure_caption', 'formula', 'speaker_notes']) {
      if (slide[key] !== undefined && !isText(slide[key])) throw new Error(path + '.' + key)
    }
    if (slide.figure_id != null && !isText(slide.figure_id)) throw new Error(path + '.figure_id')
    const lists = {
      bullets: (v: unknown) => isText(v) || (isRecord(v) && isText(v.lead) && isText(v.text)),
      metrics: (v: unknown) => isRecord(v) && isText(v.value) && isText(v.label) && (v.delta === undefined || isText(v.delta)),
      columns: (v: unknown) => isRecord(v) && isText(v.heading) && textList(v.items),
    }
    for (const [key, valid] of Object.entries(lists)) {
      const list = slide[key]
      if (list !== undefined && (!Array.isArray(list) || !list.every(valid))) throw new Error(path + '.' + key)
    }
    const table = slide.table
    // The API uses an empty object for a slide without a table.
    if (isRecord(table) && !Object.keys(table).length) return { ...slide, table: null }
    if (table != null && !(isRecord(table) && textList(table.headers) && Array.isArray(table.rows) && table.rows.every(textList))) {
      throw new Error(path + '.table')
    }
    return slide
  })
  return { ...raw, title: raw.title, slides } as unknown as SlideDeck
}

function SlideIndex({ index, total }: { index: number; total: number }) {
  const { t } = useI18n()
  return <span className="ps-slide-index" aria-label={t('settings.archive.slideIndex', { index, total })}>
    {String(index).padStart(2, '0')} / {String(total).padStart(2, '0')}
  </span>
}

function SlideCard({ slide, index, total, paperId }: { slide: SlideSpec; index: number; total: number; paperId: string }) {
  const { t } = useI18n()
  const table = slide.table
  return <article className={`ps-slide-card${slide.layout === 'takeaways' ? ' is-dark' : ''}`}>
    <header className="ps-slide-bar">
      <SlideIndex index={index} total={total} />
      {slide.kicker && <span className="ps-slide-kicker">{slide.kicker}</span>}
      {slide.layout && <span className="ps-slide-layout">{slide.layout.replaceAll('_', ' ')}</span>}
    </header>
    <h3>{slide.title}</h3>
    {slide.summary && <p className="ps-slide-summary">{slide.summary}</p>}
    <div className="ps-slide-body" data-layout={slide.figure_id ? slide.layout : undefined}>
      {slide.figure_id && <figure className="ps-slide-figure">
        <img src={cropImage(paperId, slide.figure_id)} alt={slide.figure_caption || slide.title} loading="lazy" />
        {slide.figure_caption && <figcaption>{slide.figure_caption}</figcaption>}
      </figure>}
      <div className="ps-slide-content">
        {!!slide.metrics?.length && <dl className="ps-slide-metrics">{slide.metrics.map((metric, i) => <div key={i}>
          <dt>{metric.label}</dt><dd><strong>{metric.value}</strong>{metric.delta && <small>{metric.delta}</small>}</dd>
        </div>)}</dl>}
        {!!slide.bullets?.length && <ul>{slide.bullets.map((bullet, i) => <li key={i}>{typeof bullet === 'string'
          ? bullet : <>{bullet.lead && <strong>{bullet.lead} </strong>}{bullet.text}</>}</li>)}</ul>}
        {!!slide.columns?.length && <div className="ps-slide-columns">{slide.columns.map((column, i) => <section key={i}>
          <h4>{column.heading}</h4><ul>{column.items.map((item, j) => <li key={j}>{item}</li>)}</ul>
        </section>)}</div>}
        {slide.formula && <Markdown>{`$$${slide.formula}$$`}</Markdown>}
        {!!table?.headers.length && <div className="ps-slide-table"><table>
          <thead><tr>{table.headers.map((header, i) => <th scope="col" key={i}>{header}</th>)}</tr></thead>
          <tbody>{table.rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
        </table></div>}
      </div>
    </div>
    {slide.speaker_notes && <details className="ps-slide-notes">
      <summary>{t('settings.archive.notes')}</summary><p>{slide.speaker_notes}</p>
    </details>}
  </article>
}

function DeckPreview({ deck, paperId }: { deck: SlideDeck; paperId: string }) {
  const total = deck.slides.length + 1
  return <div className="ps-slide-preview-list">
    <article className="ps-slide-card is-dark ps-slide-cover">
      <SlideIndex index={1} total={total} />
      <h3>{deck.title}</h3>
      {deck.subtitle && <p>{deck.subtitle}</p>}
      {deck.authors && <p className="ps-slide-authors">{deck.authors}</p>}
    </article>
    {deck.slides.map((slide, i) => <SlideCard key={i} slide={slide} paperId={paperId} index={i + 2} total={total} />)}
  </div>
}

function FeishuLink({ url, label }: { url: string; label: string }) {
  return /^https?:\/\//i.test(url) ? <a className="ps-link" href={url} target="_blank" rel="noreferrer">
    {label}<ExternalLink size={14} />
  </a> : <span>{url}</span>
}

function Published({ result, title }: { result: Result; title: string }) {
  const { t, locale } = useI18n()
  return <section className="ps-section" role="status">
    <h3 className="ps-success"><Check size={18}/>{t('settings.archive.created')}</h3>
    <p>{title}</p>
    <p className="ps-help">{t('settings.archive.embedded', { count: result.uploaded_crops })}</p>
    <FeishuLink url={result.url} label={t('settings.archive.open')} />
    {!!result.warnings?.length && <div className="notice">
      <strong>{t('settings.archive.missingAssets')}</strong>
      <ul>{result.warnings.map((warning, i) => {
        const crop = /^Crop (.+?) \(page (\d+)\): ([\s\S]*)$/.exec(warning)
        return <li key={i}>{crop
          ? t('settings.archive.cropWarning', { id: crop[1], page: crop[2], detail: localizeError(crop[3], locale) })
          : localizeError(warning, locale)}</li>
      })}</ul>
    </div>}
  </section>
}

export default function FeishuArchiveModal(props: Props) {
  return <Archive key={props.paper.id} {...props} />
}

function Archive({ paper, settings, onClose, onPublished, onSettings }: Props) {
  const { t, locale } = useI18n()
  const studioId = useId()
  const [activeFormat, setActiveFormat] = useState<ArchiveFormat>('lark')
  const [drafts, setDrafts] = useState<Partial<Record<ArchiveFormat, DraftState>>>({})
  const activeDraft = drafts[activeFormat]
  const pptx = activeFormat === 'pptx'
  const [skillId, setSkillId] = useSkillSelection('archive', activeFormat)
  const clips = paper.crops
  const [selection, setSelection] = useState(() => clips.filter(c => c.is_ppt_clip).map(c => c.id))
  const ids = clips.map(c => c.id).filter(id => selection.includes(id))
  const [sourceModes, setSourceModes] = useState<ByFormat<boolean>>({})
  const editing = !!sourceModes[activeFormat]
  const [jsonText, setJsonText] = useState<string | null>(null)
  const [jsonError, setJsonError] = useState<{ field?: string } | null>(null)
  const [location, setLocation] = useState<'default' | 'library' | 'custom'>('default')
  const [node, setNode] = useState('')
  const [result, setResult] = useState<Result | null>(null)
  const published = activeFormat === 'lark' && result
  const [errors, setErrors] = useState<ByFormat<{ message: string; action: Action }>>({})
  const error = errors[activeFormat]
  const [pendingByFormat, setPending] = useState<ByFormat<Action>>({})
  const pending = pendingByFormat[activeFormat]
  const requests = useRef<ByFormat<AbortController>>({})
  useEffect(() => {
    const controllers = requests.current
    return () => Object.values(controllers).forEach(controller => controller.abort())
  }, [])
  const configuredTarget = settings?.feishu.target_title || settings?.feishu.parent_node_token || settings?.feishu.wiki_url

  function saveDraft(draft: DraftState) {
    setDrafts(previous => ({ ...previous, [draft.format]: draft }))
  }

  function editJson(text: string) {
    setJsonText(text)
    if (!activeDraft) return
    try {
      const deck = readDeck(JSON.parse(text))
      saveDraft({ ...activeDraft, title: deck.title, deck })
      setJsonError(null)
    } catch (e) {
      setJsonError(e instanceof SyntaxError ? {} : { field: errorMessage(e) })
    }
  }

  async function run(action: Action) {
    if (requests.current[activeFormat]) return
    const controller = new AbortController()
    requests.current[activeFormat] = controller
    setPending(previous => ({ ...previous, [activeFormat]: action }))
    setErrors(previous => ({ ...previous, [activeFormat]: undefined }))
    try {
      if (action === 'draft') {
        const next = await request<DraftState>(paperPath(paper.id, '/archive/draft'), {
          ...json('POST', { format: activeFormat, output_lang: locale, include_crop_ids: ids, skill_id: skillId || undefined }),
          signal: controller.signal,
        })
        if (controller.signal.aborted) return
        if (!next || next.format !== activeFormat || !isText(next.title) || !isText(next.markdown)) {
          throw new Error(t('settings.archive.badResponse'))
        }
        let deck: SlideDeck | null = null
        if (pptx) {
          try { deck = readDeck(next.deck) } catch { throw new Error(t('settings.archive.badResponse')) }
          setJsonText(null)
          setJsonError(null)
        }
        saveDraft({ format: activeFormat, title: deck?.title ?? next.title, markdown: next.markdown, deck })
        setSourceModes(previous => ({ ...previous, [activeFormat]: false }))
        if (activeFormat === 'lark') setResult(null)
      } else if (activeDraft) {
        const content = { title: activeDraft.title.trim(), markdown: activeDraft.markdown, crop_ids: ids }
        if (action === 'publish') {
          const parent = location === 'default' ? null : location === 'custom' ? node.trim() : ''
          const response = await request<Result>(paperPath(paper.id, '/archive/publish'), {
            ...json('POST', { ...content, parent_node_token: parent }), signal: controller.signal,
          })
          if (controller.signal.aborted) return
          setResult(response)
          onPublished(response.url)
        } else {
          const extension = action === 'markdown-bundle' ? 'zip' : action === 'markdown' ? 'md' : action
          const safeTitle = content.title.replace(/[<>:"/\\|?*\u0000-\u001f\u007f]+/g, '-')
            .replace(/\s+/g, ' ').slice(0, 120).replace(/^[ .-]+|[ .-]+$/g, '') || 'paper-archive'
          await download(paperPath(paper.id, `/archive/export/${action}`), `${safeTitle}.${extension}`, {
            ...json('POST', pptx ? { ...content, deck: activeDraft.deck } : content), signal: controller.signal,
          })
        }
      }
    } catch (e) {
      if (!controller.signal.aborted) setErrors(previous => ({ ...previous, [activeFormat]: { message: errorMessage(e), action } }))
    } finally {
      delete requests.current[activeFormat]
      if (!controller.signal.aborted) setPending(previous => ({ ...previous, [activeFormat]: undefined }))
    }
  }

  function navigateTabs(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const next = { ArrowRight: (index + 1) % 4, ArrowLeft: (index + 3) % 4, Home: 0, End: 3 }[event.key]
    if (next === undefined) return
    event.preventDefault()
    setActiveFormat(formats[next])
    document.getElementById(`${studioId}-${formats[next]}`)?.focus()
  }

  const invalid = !activeDraft?.title.trim() || (pptx ? !!jsonError || !activeDraft.deck : !activeDraft.markdown.trim())
  const publishLocked = pendingByFormat.lark === 'publish'
  const withBundle = activeFormat === 'markdown' && ids.length > 0
  const formatLabel = t(`settings.archive.tab.${activeFormat}`)

  return <Dialog title={t('settings.archive.title')} onClose={onClose} locked={publishLocked} footer={
    <div className="ps-archive-actions" aria-label={t('settings.archive.actions')} role="group">
      {!activeDraft ? <>
        <button type="button" className="btn" onClick={onClose}>{t('settings.cancel')}</button>
        <button type="button" className="btn primary" disabled={!!pending} onClick={() => run('draft')}>
          {pending ? t('settings.archive.generating') : t('settings.archive.generate', { format: formatLabel })}
        </button>
      </> : published ? <button type="button" className="btn primary" onClick={onClose}>{t('settings.archive.done')}</button> :
        activeFormat === 'lark' ? <>
          <label className="ps-field">{t('settings.archive.destination')}
            <select value={location} disabled={!!pending} onChange={e => setLocation(e.target.value as typeof location)}>
              <option value="default">{t('settings.archive.defaultTarget', { target: configuredTarget || t('settings.archive.library') })}</option>
              <option value="library">{t('settings.archive.library')}</option>
              <option value="custom">{t('settings.archive.customTarget')}</option>
            </select>
          </label>
          {location === 'custom' && <label className="ps-field">{t('settings.archive.parentToken')}
            <input value={node} disabled={!!pending} placeholder={t('settings.archive.tokenHint')} spellCheck={false} onChange={e => setNode(e.target.value)} />
          </label>}
          <button type="button" className="btn primary" disabled={!!pending || invalid ||
            (location === 'custom' && !/^[a-zA-Z0-9][a-zA-Z0-9_-]*$/.test(node.trim()))} onClick={() => run('publish')}>
            {pending === 'publish' ? t('settings.archive.publishing') : t('settings.archive.publish')}
          </button>
        </> : <>
          <button type="button" className={withBundle ? 'btn' : 'btn primary'} disabled={!!pending || invalid} onClick={() => run(activeFormat)}>
            <Download />{pending === activeFormat ? t('settings.archive.exporting') : t(`settings.archive.${activeFormat}`)}
          </button>
          {withBundle && <button type="button" className="btn primary" disabled={!!pending || invalid} onClick={() => run('markdown-bundle')}>
            <Download />{pending === 'markdown-bundle' ? t('settings.archive.exporting') : t('settings.archive.bundle')}
          </button>}
        </>}
    </div>
  }>
    <div className="ps-export-tabs" role="tablist" aria-label={t('settings.archive.formats')}>
      {formats.map((format, index) => {
        const Icon = icons[format]
        const selected = format === activeFormat
        return <button key={format} type="button" role="tab" id={`${studioId}-${format}`}
          aria-controls={`${studioId}-panel`} aria-selected={selected} tabIndex={selected ? 0 : -1}
          disabled={publishLocked} onKeyDown={e => navigateTabs(e, index)} onClick={() => setActiveFormat(format)}>
          <Icon size={17} /><span>{t(`settings.archive.tab.${format}`)}</span>
          {drafts[format] && <span className="ps-drafted-dot" role="img" aria-label={t('settings.archive.drafted')} />}
        </button>
      })}
    </div>
    <div role="tabpanel" id={`${studioId}-panel`} aria-labelledby={`${studioId}-${activeFormat}`}>
      <p className="ps-help ps-format-hint">{t(`settings.archive.hint.${activeFormat}`)}</p>
      {error && <p className="notice" role="alert">
        {localizeError(error.message, locale)}{error.action === 'publish' && <> {t('settings.archive.publishHint')}</>}
      </p>}
      <fieldset className="ps-form ps-archive-form" disabled={!!pending}>
        <section className="ps-section">
          {!activeDraft && <>
            <h3 className="ps-paper-title">{paper.title}</h3>
            <div className="ps-actions"><span className="ps-target">{t('settings.archive.model')} <strong>{settings?.archive_model?.model || t('settings.archive.unconfigured')}</strong></span>
              <button className="btn" type="button" onClick={onSettings}>{t('settings.archive.configure')}</button></div>
          </>}
          <div className="ps-archive-skill">
            <SkillSelector role="archive" format={activeFormat} value={skillId} onChange={setSkillId} />
            {activeDraft && <button type="button" className="btn" onClick={() => run('draft')}>
              <RotateCcw />{pending === 'draft' ? t('settings.archive.generating') : t('settings.archive.regenerate')}
            </button>}
          </div>
        </section>
        <section className="ps-section">
          <h3>{t('settings.archive.screenshots')} <span className="ps-count">{ids.length} / {clips.length}</span></h3>
          {!!clips.length && <div className="ps-archive-clips">{clips.map(c => <label className="ps-archive-clip" key={c.id}>
            <input type="checkbox" checked={ids.includes(c.id)} onChange={e => {
              const checked = e.target.checked
              setSelection(previous => checked ? [...previous, c.id] : previous.filter(id => id !== c.id))
            }} />
            <img src={cropImage(paper.id, c.id)} alt="" loading="lazy" />
            <span title={c.caption}><small className="ps-page">{t('settings.archive.page', { page: c.page })}</small>{c.caption || t('settings.archive.untitledCrop')}</span>
          </label>)}</div>}
        </section>
        {activeDraft && (published ? <Published result={published} title={activeDraft.title} /> : <section className="ps-section">
          <label className="ps-field">{t('settings.archive.documentTitle')}
            <input value={activeDraft.title} disabled={pptx && !!jsonError} onChange={e => {
              const title = e.target.value
              const deck = activeDraft.deck ? { ...activeDraft.deck, title } : null
              saveDraft({ ...activeDraft, title, deck })
              if (pptx) setJsonText(null)
            }} />
          </label>
          <div className="ps-switch ps-preview-switch" role="group" aria-label={t('settings.archive.bodyMode')}>
            <button type="button" aria-pressed={!editing} disabled={pptx && !!jsonError}
              onClick={() => setSourceModes(previous => ({ ...previous, [activeFormat]: false }))}>
              {t(pptx ? 'settings.archive.slidePreview' : 'settings.archive.preview')}
            </button>
            <button type="button" aria-pressed={editing} onClick={() => setSourceModes(previous => ({ ...previous, [activeFormat]: true }))}>
              {t(pptx ? 'settings.archive.editJson' : 'settings.archive.edit')}
            </button>
          </div>
          {editing ? <textarea className="ps-markdown-editor" aria-label={t(pptx ? 'settings.archive.editJson' : 'settings.archive.editor')}
            rows={14} aria-invalid={pptx && !!jsonError} aria-describedby={pptx && jsonError ? studioId + '-error' : undefined}
            value={pptx ? jsonText ?? JSON.stringify(activeDraft.deck, null, 2) : activeDraft.markdown}
            onChange={e => pptx ? editJson(e.target.value) : saveDraft({ ...activeDraft, markdown: e.target.value })} /> :
            activeDraft.deck ? <DeckPreview deck={activeDraft.deck} paperId={paper.id} /> :
              <div className="ps-archive-preview"><Markdown paperId={paper.id}>{activeDraft.markdown}</Markdown></div>}
          {pptx && jsonError && <p className="notice" role="alert" id={studioId + '-error'}>{jsonError.field
            ? t('settings.archive.invalidDeck', { field: jsonError.field }) : t('settings.archive.invalidJson')}</p>}
          {activeFormat === 'lark' && paper.feishu_url && <p className="ps-help">{t('settings.archive.newDocument')} <FeishuLink url={paper.feishu_url} label={t('settings.archive.previous')} /></p>}
        </section>)}
      </fieldset>
    </div>
  </Dialog>
}
