import { readerError } from '../i18n/reader'
import { useI18n } from '../i18n'
import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, BookOpen, Cpu, LoaderCircle, RefreshCw, Sparkles, Square } from 'lucide-react'
import { paperPath, request, stream } from '../api/client'
import type { Feed, PaperDetail, Settings } from '../types'
import Markdown from './Markdown'
import { SkillSelector, useSkillSelection } from './SkillSelector'

interface OverviewProps {
  paper: PaperDetail
  settings: Settings | null
  onSettings: () => void
  onOverview: (value: string) => void
  onOpen: (arxiv: string) => Promise<void>
  onPage?: (page: number) => void
}

function RelatedPapers({ paper, onOpen }: Pick<OverviewProps, 'paper' | 'onOpen'>) {
  const { locale, t } = useI18n()
  const [feed, setFeed] = useState<Feed | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [opening, setOpening] = useState<string | null>(null)
  const [openError, setOpenError] = useState('')

  useEffect(() => {
    if (!paper.arxiv_id) return
    const controller = new AbortController()
    setFeed(null)
    setError('')
    request<Feed>(paperPath(paper.id, '/recommendations'), { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setFeed(data) })
      .catch(reason => { if (!controller.signal.aborted) setError(String(reason instanceof Error ? reason.message : reason)) })
    return () => controller.abort()
  }, [paper.id, paper.arxiv_id, attempt])

  async function open(id: string) {
    setOpening(id)
    setOpenError('')
    try { await onOpen(id) }
    catch (reason) { setOpenError(reason instanceof Error ? reason.message : 'reader.paperOpenFailed') }
    finally { setOpening(null) }
  }

  if (!paper.arxiv_id) return null
  return <section className="overview-related" aria-label={t('reader.recommendations')}>
    <div className="overview-related-header"><h2>{t('reader.recommendations')}</h2><small>Semantic Scholar</small></div>
    {(error || feed?.degraded) && <div className="notice related-notice" role="status">
      <span>{feed?.stale ? t('reader.cachedRecommendations') : t('reader.recommendationsFailed')} {readerError(error || feed?.message || '', locale)}</span>
      <button type="button" className="btn" onClick={() => setAttempt(n => n + 1)}>{t('reader.retry')}</button>
    </div>}
    {!feed && !error && <p className="panel-status" role="status">{t('reader.findingRelated')}</p>}
    {feed && !feed.items.length && !feed.degraded && <p className="panel-status">{t('reader.noRelated')}</p>}
    {openError && <p className="notice" role="alert">{readerError(openError, locale)}</p>}
    {feed?.items.map((item, index) => <article className="overview-related-paper" key={item.paper_id || item.arxiv_id || index}>
      <div><h3>{item.title}</h3><p>{[item.authors?.slice(0, 3).join(', '), item.year].filter(Boolean).join(' · ')}</p></div>
      {item.arxiv_id ? <button className="btn" type="button" disabled={!!opening} onClick={() => void open(item.arxiv_id!)}>
        {opening === item.arxiv_id ? <LoaderCircle className="as-spin" size={14}/> : <BookOpen size={14}/>}{t('reader.openReader')}
      </button> : item.paper_id && <a className="btn" target="_blank" rel="noreferrer" href={`https://www.semanticscholar.org/paper/${encodeURIComponent(item.paper_id)}`}>{t('reader.viewPaper')} <ArrowUpRight size={14}/></a>}
    </article>)}
  </section>
}

function Overview({ paper, settings, onSettings, onOverview, onOpen, onPage }: OverviewProps) {
  const { locale, t } = useI18n()
  const [skill, setSkill] = useSkillSelection('analysis')
  const [partial, setPartial] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [generatedModel, setGeneratedModel] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => { active.current?.abort(); active.current = null }, [])

  async function generate() {
    if (active.current) return
    if (!settings?.chat_model) {
      setError('reader.overviewChooseModel')
      return
    }
    const controller = new AbortController()
    active.current = controller
    setPartial('')
    setError('')
    let answer = ''
    try {
      const result = await stream(paperPath(paper.id, '/overview/generate'), { skill_id: skill || undefined, output_lang: locale }, chunk => {
        if (controller.signal.aborted) return
        answer += chunk
        setPartial(answer)
      }, controller.signal)
      if (active.current !== controller || controller.signal.aborted) return
      onOverview(result.overview ?? answer)
      setGeneratedModel(result.model)
    } catch (reason) {
      if (active.current === controller && !controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'reader.overviewFailed')
    } finally {
      if (active.current === controller) {
        active.current = null
        setPartial(null)
      }
    }
  }

  const generating = partial !== null
  const content = partial ?? paper.overview
  return <div className="overview-pane"><article className="overview-page">
    <header className="overview-title">
      <div className="overview-identifier"><BookOpen size={14}/>{paper.arxiv_id ? `arXiv · ${paper.arxiv_id}` : t('reader.localPaper')}</div>
      <h1>{paper.title}</h1>
      {!!paper.authors?.length && <p>{paper.authors.join(', ')}</p>}
    </header>
    <div className="overview-section-header">
      <h2>{t('reader.overview')}</h2>
      <button className="btn" type="button" onClick={generating ? () => active.current?.abort() : () => void generate()}>
        {generating ? <Square size={13}/> : paper.overview ? <RefreshCw size={14}/> : <Sparkles size={14}/>}
        {generating ? t('reader.stopGenerating') : paper.overview ? t('reader.regenerate') : t('reader.generateOverview')}
      </button>
    </div>
    <div className="overview-model"><SkillSelector role="analysis" value={skill} onChange={setSkill} disabled={generating}/><Cpu size={13}/>{generatedModel ? t('reader.generatedModel', { model: generatedModel }) : t('reader.currentModel', { model: settings?.chat_model?.model || t('reader.notConfigured') })}</div>
    {error && <div className="notice as-error" role="alert"><span>{readerError(error, locale)}</span><button className="btn" type="button" onClick={onSettings}>{t('reader.modelSettings')}</button></div>}
    {content ? <Markdown onPage={onPage}>{content}</Markdown> : generating ? <p className="panel-status" role="status">{t('reader.generatingOverview')}</p> : <div className="overview-empty">
      {paper.abstract ? <><h3>{t('reader.abstract')}</h3><Markdown>{paper.abstract}</Markdown></> : <p>{t('reader.overviewHint')}</p>}
    </div>}
    <RelatedPapers paper={paper} onOpen={onOpen}/>
  </article></div>
}

export default function OverviewPane(props: OverviewProps) {
  return <Overview key={props.paper.id} {...props}/>
}
