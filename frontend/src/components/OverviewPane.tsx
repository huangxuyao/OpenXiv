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
    catch (reason) { setOpenError(reason instanceof Error ? reason.message : '打开论文失败。') }
    finally { setOpening(null) }
  }

  if (!paper.arxiv_id) return null
  return <section className="overview-related" aria-label="关联推荐论文">
    <div className="overview-related-header"><h2>关联推荐论文</h2><small>Semantic Scholar</small></div>
    {(error || feed?.degraded) && <div className="notice related-notice" role="status">
      <span>{feed?.stale ? '暂时无法刷新，正在显示缓存推荐。' : '暂时无法加载关联推荐。'} {error || feed?.message}</span>
      <button type="button" className="btn" onClick={() => setAttempt(n => n + 1)}>重试</button>
    </div>}
    {!feed && !error && <p className="panel-status" role="status">正在查找关联论文…</p>}
    {feed && !feed.items.length && !feed.degraded && <p className="panel-status">暂无关联论文。</p>}
    {openError && <p className="notice" role="alert">{openError}</p>}
    {feed?.items.map((item, index) => <article className="overview-related-paper" key={item.paper_id || item.arxiv_id || index}>
      <div><h3>{item.title}</h3><p>{[item.authors?.slice(0, 3).join(', '), item.year].filter(Boolean).join(' · ')}</p></div>
      {item.arxiv_id ? <button className="btn" type="button" disabled={!!opening} onClick={() => void open(item.arxiv_id!)}>
        {opening === item.arxiv_id ? <LoaderCircle className="as-spin" size={14}/> : <BookOpen size={14}/>}打开精读
      </button> : item.paper_id && <a className="btn" target="_blank" rel="noreferrer" href={`https://www.semanticscholar.org/paper/${encodeURIComponent(item.paper_id)}`}>查看论文 <ArrowUpRight size={14}/></a>}
    </article>)}
  </section>
}

function Overview({ paper, settings, onSettings, onOverview, onOpen, onPage }: OverviewProps) {
  const [skill, setSkill] = useSkillSelection('analysis')
  const [partial, setPartial] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [generatedModel, setGeneratedModel] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => { active.current?.abort(); active.current = null }, [])

  async function generate() {
    if (active.current) return
    if (!settings?.chat_model) {
      setError('请在设置中选择深度问答模型，然后生成论文概览。')
      return
    }
    const controller = new AbortController()
    active.current = controller
    setPartial('')
    setError('')
    let answer = ''
    try {
      const result = await stream(paperPath(paper.id, '/overview/generate'), { skill_id: skill || undefined }, chunk => {
        if (controller.signal.aborted) return
        answer += chunk
        setPartial(answer)
      }, controller.signal)
      if (active.current !== controller || controller.signal.aborted) return
      onOverview(result.overview ?? answer)
      setGeneratedModel(result.model)
    } catch (reason) {
      if (active.current === controller && !controller.signal.aborted) setError(reason instanceof Error ? reason.message : '生成概览失败。')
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
      <div className="overview-identifier"><BookOpen size={14}/>{paper.arxiv_id ? `arXiv · ${paper.arxiv_id}` : '本地论文'}</div>
      <h1>{paper.title}</h1>
      {!!paper.authors?.length && <p>{paper.authors.join(', ')}</p>}
    </header>
    <div className="overview-section-header">
      <h2>精读概览</h2>
      <button className="btn" type="button" onClick={generating ? () => active.current?.abort() : () => void generate()}>
        {generating ? <Square size={13}/> : paper.overview ? <RefreshCw size={14}/> : <Sparkles size={14}/>}
        {generating ? '停止生成' : paper.overview ? '重新生成' : '生成概览'}
      </button>
    </div>
    <div className="overview-model"><SkillSelector role="analysis" value={skill} onChange={setSkill} disabled={generating}/><Cpu size={13}/>{generatedModel ? `生成模型 · ${generatedModel}` : `当前模型 · ${settings?.chat_model?.model || '未配置'}`}</div>
    {error && <div className="notice as-error" role="alert"><span>{error}</span><button className="btn" type="button" onClick={onSettings}>模型设置</button></div>}
    {content ? <Markdown onPage={onPage}>{content}</Markdown> : generating ? <p className="panel-status" role="status">正在生成概览…</p> : <div className="overview-empty">
      {paper.abstract ? <><h3>论文摘要</h3><Markdown>{paper.abstract}</Markdown></> : <p>生成精读概览，梳理研究问题、方法、实验和局限。</p>}
    </div>}
    <RelatedPapers paper={paper} onOpen={onOpen}/>
  </article></div>
}

export default function OverviewPane(props: OverviewProps) {
  return <Overview key={props.paper.id} {...props}/>
}
