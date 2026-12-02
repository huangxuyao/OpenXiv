import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowUp, Check, Copy, Cpu, Languages, MessageSquareQuote, Square, Trash2, X } from 'lucide-react'
import { cropImage, errorMessage, paperPath, request, stream } from '../api/client'
import type { Attachment, ModelRef, TranslationItem, TranslationRequest } from '../types'
import Markdown from './Markdown'

type UpdateItems = (update: (items: TranslationItem[]) => TranslationItem[]) => void
type Trigger = TranslationRequest & { key: number }

export function useTranslationSession(paperId: string, override: ModelRef | null, skill: string, onUpdate: UpdateItems,
  trigger: Trigger | null, onConsume: (key: number) => void) {
  const [live, setLive] = useState<TranslationRequest | null>(null)
  const [output, setOutput] = useState('')
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => { active.current?.abort(); active.current = null }, [])
  const submit = useCallback(async (source: TranslationRequest) => {
    if (active.current || (!source.text?.trim() && !source.crop_id)) return false
    const controller = new AbortController()
    active.current = controller
    setLive(source)
    setOutput('')
    setError('')
    try {
      // Leaving the default unbound lets the server choose a vision model for crops.
      const done = await stream(paperPath(paperId, '/translate'), { ...source, model_ref: override, skill_id: skill || undefined }, delta => {
        if (!controller.signal.aborted) setOutput(text => text + delta)
      }, controller.signal)
      if (active.current !== controller) return false
      const saved = done.translation
      if (!saved) throw new Error('未收到已保存的译文。')
      onUpdate(items => [...items, saved])
      return true
    } catch (reason) {
      if (!controller.signal.aborted) setError(errorMessage(reason))
      return false
    } finally {
      if (active.current === controller) {
        active.current = null
        setLive(null)
        setOutput('')
      }
    }
  }, [paperId, override, skill, onUpdate])

  useEffect(() => {
    if (!trigger || live || deleting) return
    const timer = window.setTimeout(() => {
      if (active.current) return
      const { key, ...source } = trigger
      onConsume(key)
      void submit(source)
    }, 0)
    return () => window.clearTimeout(timer)
  }, [trigger, live, deleting, submit, onConsume])

  async function remove(id?: string) {
    if (active.current) return false
    const controller = new AbortController()
    active.current = controller
    setDeleting(true)
    setError('')
    try {
      const path = '/translations' + (id ? '/' + encodeURIComponent(id) : '')
      await request(paperPath(paperId, path), { method: 'DELETE', signal: controller.signal })
      if (controller.signal.aborted) return false
      onUpdate(items => id ? items.filter(item => item.id !== id) : [])
      return true
    } catch (reason) {
      if (!controller.signal.aborted) setError(errorMessage(reason))
      return false
    } finally {
      if (active.current === controller) { active.current = null; setDeleting(false) }
    }
  }
  return { live, output, busy: !!live || deleting, error, setError, submit, remove, stop: () => active.current?.abort() }
}

function Source({ paperId, source, onPage }: {
  paperId: string; source: TranslationRequest; onPage: (page: number) => void
}) {
  const [expanded, setExpanded] = useState(false)
  const text = source.text || ''
  const long = text.length > 240 || text.split('\n').length > 4
  const image = source.crop_id && <img src={cropImage(paperId, source.crop_id)} alt="论文原文截图" loading="lazy"/>
  return <>
    {text && <blockquote className="tr-source">
      <p className={long && !expanded ? 'tr-clamped' : undefined}>{text}</p>
      {long && <button type="button" className="as-text-action" aria-expanded={expanded}
        onClick={() => setExpanded(value => !value)}>{expanded ? '收起原文' : '展开原文'}</button>}
    </blockquote>}
    {image && (source.page
      ? <button type="button" className="tr-image" title={`查看第 ${source.page} 页原图`} onClick={() => onPage(source.page!)}>{image}</button>
      : <div className="tr-image">{image}</div>)}
  </>
}

type CardProps = {
  item: TranslationItem; busy: boolean; onPage: (page: number) => void; onAsk: (context: Attachment) => void
  onDelete: (id: string) => void; onError: (reason: string) => void
}

function TranslationCard({ item, busy, onPage, onAsk, onDelete, onError }: CardProps) {
  const { page, crop_id, source_text } = item
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const timer = window.setTimeout(() => setCopied(false), 1500)
    return () => window.clearTimeout(timer)
  }, [copied])
  async function copy() {
    try {
      await navigator.clipboard.writeText(item.translated_text)
      setCopied(true)
    } catch { onError('复制失败，请选择译文后手动复制。') }
  }
  return <article className="tr-card">
    <header className="tr-card-head">
      {page && <button type="button" className="paper-citation" title={`查看第 ${page} 页`} onClick={() => onPage(page)}>P.{page}</button>}
      <span className="tr-model" title={item.model}>{item.model}</span>
      <div className="tr-actions">
        <button type="button" className="icon-btn" title="转入分析追问" aria-label="转入分析追问" disabled={!source_text && !crop_id}
          onClick={() => onAsk({ quote_text: source_text || undefined, quote_page: page ?? undefined, crop_id: crop_id ?? undefined })}><MessageSquareQuote size={15}/></button>
        <button type="button" className="icon-btn" title={copied ? '已复制' : '复制译文'} aria-label={copied ? '已复制' : '复制译文'} onClick={() => void copy()}>
          {copied ? <Check size={15}/> : <Copy size={15}/>}</button>
        <button type="button" className="icon-btn" title="删除译文" aria-label="删除译文" disabled={busy} onClick={() => onDelete(item.id)}><Trash2 size={15}/></button>
      </div>
    </header>
    <Source paperId={item.paper_id} source={{ text: source_text, crop_id: crop_id ?? undefined, page: page ?? undefined }} onPage={onPage}/>
    <Markdown onPage={onPage}>{item.translated_text}</Markdown>
  </article>
}

interface SessionProps {
  paperId: string; items: TranslationItem[]; visible: boolean; ready: boolean; model?: string
  picker: ReactNode; onPage: CardProps['onPage']; onAsk: CardProps['onAsk']; onSettings: () => void
  session: ReturnType<typeof useTranslationSession>
}

export function TranslationSession({ paperId, items, visible, ready, model, picker, session, onPage, onAsk, onSettings }: SessionProps) {
  const [draft, setDraft] = useState('')
  const transcript = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  const { live, output, error, busy } = session
  useEffect(() => { if (live) pinned.current = true }, [live])
  useEffect(() => {
    const panel = transcript.current
    if (visible && panel && pinned.current) panel.scrollTop = panel.scrollHeight
  }, [visible, live, output, items])
  async function sendDraft() {
    if (ready && await session.submit({ text: draft.trim() })) setDraft('')
  }
  return <div className="as-session" hidden={!visible}>
    <div className="as-transcript" ref={transcript} onScroll={event => {
      const el = event.currentTarget
      if (visible) pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 70
    }}>
      {!items.length && !live ? <div className="as-welcome tr-welcome">
        <div className="as-glyph"><Languages size={25} strokeWidth={1.4}/></div>
        <p>划词或框选左侧论文中的段落、公式或图表，译文会按顺序持续保存在这里，方便与原文对照阅读。</p>
        {model && <span className="tr-model"><Cpu size={12}/>{model}</span>}
      </div> : <div className="as-thread tr-thread">
        {items.map(item => <TranslationCard key={item.id} item={item} busy={busy} onPage={onPage} onAsk={onAsk}
          onDelete={id => void session.remove(id)} onError={session.setError}/>)}
        {live && <article className="tr-card" aria-busy="true">
          <header className="tr-card-head">
            {live.page && <button type="button" className="paper-citation" onClick={() => onPage(live.page!)}>P.{live.page}</button>}
            <span className="as-thinking" role="status">正在翻译…</span>
            <button type="button" className="icon-btn tr-stop" title="停止翻译" aria-label="停止翻译" onClick={session.stop}><Square size={13}/></button>
          </header>
          <Source paperId={paperId} source={live} onPage={onPage}/>
          {output && <Markdown onPage={onPage}>{output}</Markdown>}
        </article>}
      </div>}
    </div>
    <div className="as-footer">
      {error && <div className="notice as-error" role="alert"><span>{error}</span>
        <button type="button" className="as-text-action" onClick={onSettings}>设置</button>
        <button type="button" className="icon-btn" aria-label="关闭提示" onClick={() => session.setError('')}><X size={13}/></button>
      </div>}
      <div className="as-composer">
        <textarea rows={2} aria-label="待翻译原文" placeholder="输入或粘贴待翻译的原文…" disabled={busy} value={draft}
          onChange={event => setDraft(event.target.value)} onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.nativeEvent.keyCode !== 229) {
              event.preventDefault()
              void sendDraft()
            }
          }}/>
        <div className="as-composer-tools">{picker}
          {live ? <button type="button" className="as-send" aria-label="停止翻译" title="停止翻译" onClick={session.stop}><Square size={14} fill="currentColor"/></button>
            : <button type="button" className="as-send" aria-label="发送翻译" title="发送翻译" disabled={!ready || busy || !draft.trim()}
                onClick={() => void sendDraft()}><ArrowUp size={19}/></button>}
        </div>
      </div>
    </div>
  </div>
}
