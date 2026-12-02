import { readerError } from '../i18n/reader'
import { useI18n, type MessageKey } from '../i18n'
import { useEffect, useRef, useState } from 'react'
import {
  ArrowUp, ArrowUpRight, AtSign, BookOpen, ChartNoAxesColumn, ChevronDown, ClipboardList,
  Cpu, GitCompareArrows, Layers3, Quote, Route, Sparkles, Square, Trash2, X,
} from 'lucide-react'
import { cropImage, errorMessage, paperPath, request, stream } from '../api/client'
import type { AssistantTab, Attachment, Message, ModelRef, Paper, PaperDetail, Settings, TranslationItem, TranslationRequest } from '../types'
import Markdown from './Markdown'
import { SkillSelector, useSkillSelection } from './SkillSelector'
import { TranslationSession, useTranslationSession } from './TranslationSession'

type AssistantPaper = Pick<PaperDetail, 'id' | 'crops' | 'highlights' | 'messages' | 'translations'>

interface AssistantProps {
  ready: boolean
  paper: AssistantPaper
  settings: Settings | null
  onSettings: () => void
  onPage: (page: number) => void
  attachment: Attachment | null
  onAttach: (attachment: Attachment | null) => void
  question: { prompt: MessageKey; key: number } | null
  onMessages: (messages: Message[]) => void
  activeTab: AssistantTab
  onTab: (tab: AssistantTab) => void
  pendingTranslation: (TranslationRequest & { key: number }) | null
  onConsumeTranslation: (key: number) => void
  onTranslations: (update: (items: TranslationItem[]) => TranslationItem[]) => void
}

const starters = [
  { text: 'reader.baseline', Icon: GitCompareArrows },
  { text: 'reader.method', Icon: Layers3 },
  { text: 'reader.reproduce', Icon: ClipboardList },
  { text: 'reader.readingList', Icon: Route },
] as const

function ContextPreview({ paper, quote, page, crop, onPage }: {
  paper: AssistantPaper; quote?: string | null; page?: number | null; crop?: string | null; onPage: (page: number) => void
}) {
  const { t } = useI18n()
  const image = crop && paper.crops.find(item => item.id === crop)
  return <>
    {quote && <blockquote className="as-quote">
      <span><Quote size={12}/> {t('reader.quote')} {page && <button type="button" onClick={() => onPage(page)}>{t('reader.pageShort', { page })}</button>}</span>
      <p>{quote}</p>
    </blockquote>}
    {image && <button type="button" className="as-crop" onClick={() => onPage(image.page)} title={t('reader.viewOriginalPage', { page: image.page })}>
      <img src={cropImage(paper.id, image.id)} alt={image.caption || t('reader.selectedCapture')}/>
      <span>{image.caption || t('reader.paperCapture')} · {t('reader.pageShort', { page: image.page })}</span>
    </button>}
  </>
}

function Assistant({ paper, ready, settings, onSettings, onPage, attachment, onAttach, question, onMessages,
  activeTab, onTab, pendingTranslation, onConsumeTranslation, onTranslations }: AssistantProps) {
  const { locale, t } = useI18n()
  const [analysisSkill, setAnalysisSkill] = useSkillSelection('analysis')
  const [translationSkill, setTranslationSkill] = useSkillSelection('translation')
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState<Message | null>(null)
  const [answer, setAnswer] = useState('')
  const [notice, setNotice] = useState('')
  const [chatModel, setChatModel] = useState<ModelRef | null>(null)
  const [translateModel, setTranslateModel] = useState<ModelRef | null>(null)
  const [mounted, setMounted] = useState<string[]>([])
  const [library, setLibrary] = useState<Paper[] | null>(null)
  const [libraryError, setLibraryError] = useState('')
  const [libraryAttempt, setLibraryAttempt] = useState(0)
  const [mention, setMention] = useState<{ start: number; end: number } | null>(null)
  const [headerMenu, setHeaderMenu] = useState<'stats' | 'clear' | null>(null)
  const [clearing, setClearing] = useState(false)
  const field = useRef<HTMLTextAreaElement>(null)
  const transcript = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  const active = useRef<AbortController | null>(null)
  const handledQuestion = useRef<number | null>(null)
  const queuedQuestion = useRef<{ key: number; prompt: MessageKey; context: Attachment | null } | null>(null)
  const latest = useRef({ attachment, onMessages, onAttach })
  useEffect(() => { latest.current = { attachment, onMessages, onAttach } }, [attachment, onMessages, onAttach])
  useEffect(() => () => { active.current?.abort(); active.current = null }, [])
  useEffect(() => { setHeaderMenu(null) }, [activeTab])

  useEffect(() => {
    const controller = new AbortController()
    setLibraryError('')
    request<Paper[]>('/api/papers', { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setLibrary(data) })
      .catch(reason => { if (!controller.signal.aborted) setLibraryError(errorMessage(reason)) })
    return () => controller.abort()
  }, [libraryAttempt])

  useEffect(() => {
    if (activeTab === 'chat' && attachment && !pending) field.current?.focus({ preventScroll: true })
  }, [activeTab, attachment, pending])

  useEffect(() => {
    const panel = transcript.current
    if (activeTab === 'chat' && panel && pinned.current) panel.scrollTop = panel.scrollHeight
  }, [activeTab, answer, pending, paper.messages])

  function validOverride(ref: ModelRef | null) {
    return ref && settings?.providers.some(p => p.id === ref.provider_id && p.models.includes(ref.model)) ? ref : null
  }
  const selected = validOverride(chatModel) ?? settings?.chat_model
  const translationOverride = validOverride(translateModel)
  const translation = useTranslationSession(paper.id, translationOverride, translationSkill, onTranslations, pendingTranslation, onConsumeTranslation)
  const translating = activeTab === 'translate'
  const chatCount = paper.messages.filter(m => m.role === 'assistant').length
  const translationCount = paper.translations.length
  const clearLabel = translating ? t('reader.clearTranslations') : t('reader.clearChat')
  const libraryTitle = (id: string) => library?.find(p => p.id === id)?.title || id
  const mentionFilter = mention ? draft.slice(mention.start + 1, mention.end).toLowerCase() : ''
  const choices = (library || []).filter(p =>
    p.id !== paper.id && !mounted.includes(p.id) && (p.title + (p.arxiv_id || '')).toLowerCase().includes(mentionFilter))
  const busy = !!pending || clearing
  const sessionBusy = translating ? translation.busy : busy

  async function send(text: string, context: Attachment | null) {
    const message = text.trim()
    if (!ready || !message || active.current) return
    setMention(null)
    setHeaderMenu(null)
    setDraft(text)
    if (!selected) {
      setNotice('reader.configureChatFirst')
      return
    }
    const controller = new AbortController()
    active.current = controller
    const now = new Date().toISOString()
    const user: Message = {
      id: crypto.randomUUID(), paper_id: paper.id, role: 'user', content: message, created_at: now,
      quote_text: context?.quote_text ?? null, quote_page: context?.quote_page ?? null,
      crop_id: context?.crop_id ?? null, attached_paper_ids: [...mounted],
    }
    pinned.current = true
    setNotice('')
    setPending(user)
    setAnswer('')
    let full = ''
    try {
      const result = await stream(paperPath(paper.id, '/chat'), {
        message, ...context, output_lang: locale, attached_paper_ids: mounted, model_ref: selected, skill_id: analysisSkill || undefined,
      }, chunk => {
        if (controller.signal.aborted) return
        full += chunk
        setAnswer(full)
      }, controller.signal)
      if (active.current !== controller || controller.signal.aborted) return
      // The backend's done event confirms the complete pair has been committed.
      const assistant: Message = {
        ...user, id: result.message_id || crypto.randomUUID(), role: 'assistant', content: full,
        quote_text: null, quote_page: null, crop_id: null, attached_paper_ids: [],
      }
      // Reload committed rows to obtain the server's user ID and concurrent turns.
      // If that read fails, the completed SSE result still contains the saved reply.
      let messages = [...paper.messages, user, assistant]
      try {
        messages = (await request<PaperDetail>(paperPath(paper.id), { signal: controller.signal })).messages
      } catch { /* Use the confirmed turn until the next library read. */ }
      if (active.current !== controller) return
      latest.current.onMessages(messages)
      setDraft('')
      if (latest.current.attachment === context) latest.current.onAttach(null)
    } catch (reason) {
      if (active.current === controller) {
        setNotice(controller.signal.aborted ? 'reader.replyStopped' : errorMessage(reason))
      }
    } finally {
      if (active.current === controller) {
        active.current = null
        setPending(null)
        setAnswer('')
        field.current?.focus()
      }
    }
  }

  // Defer external questions until the current turn is committed or stopped.
  // Scheduling also avoids starting a request during StrictMode's effect probe.
  useEffect(() => {
    if (!question || handledQuestion.current === question.key) return
    if (queuedQuestion.current?.key !== question.key) {
      queuedQuestion.current = { ...question, context: attachment }
    }
    if (busy) return
    const queued = queuedQuestion.current
    const timer = window.setTimeout(() => {
      handledQuestion.current = queued.key
      queuedQuestion.current = null
      void send(t(queued.prompt), queued.context)
    }, 0)
    return () => window.clearTimeout(timer)
  }, [question, attachment, busy, selected, mounted, analysisSkill, locale, t])

  async function clear() {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setClearing(true)
    setNotice('')
    try {
      await request(paperPath(paper.id, '/messages'), { method: 'DELETE', signal: controller.signal })
      if (!controller.signal.aborted) {
        latest.current.onMessages([])
        setHeaderMenu(null)
      }
    } catch (reason) {
      if (!controller.signal.aborted) setNotice(errorMessage(reason))
    } finally {
      if (active.current === controller) { active.current = null; setClearing(false) }
    }
  }

  function choosePaper(item: Paper) {
    if (!mention || mounted.length >= 32) return
    const { start, end } = mention
    setMounted(ids => [...ids, item.id])
    setDraft(draft.slice(0, start) + draft.slice(end))
    setMention(null)
    requestAnimationFrame(() => { field.current?.focus(); field.current?.setSelectionRange(start, start) })
  }

  function modelSelector(tab: AssistantTab, label: string) {
    if (!settings?.providers.some(p => p.models.length)) {
      return <button type="button" className="as-model-empty" onClick={onSettings}><Cpu size={13}/>{t('reader.configureModel')}</button>
    }
    const isTranslation = tab === 'translate'
    const override = isTranslation ? translationOverride : validOverride(chatModel)
    const defaultModel = isTranslation ? settings.translation_model : settings.chat_model
    const setOverride = isTranslation ? setTranslateModel : setChatModel
    return <label className="as-model-select" title={label}><Cpu size={13}/>
      <select aria-label={label} value={override ? JSON.stringify([override.provider_id, override.model]) : ''}
        onChange={event => {
          if (event.target.value === 'settings') return onSettings()
          if (!event.target.value) return setOverride(null)
          const [provider_id, model] = JSON.parse(event.target.value) as [string, string]
          setOverride({ provider_id, model })
        }}>
        <option value="">{defaultModel ? t('reader.defaultModel', { model: defaultModel.model }) : t('reader.chooseModel')}</option>
        {settings.providers.map(p => <optgroup label={p.name} key={p.id}>{p.models.map(model =>
          <option value={JSON.stringify([p.id, model])} key={model}>{model}</option>)}</optgroup>)}
        <option value="settings">{t('reader.modelSettingsMenu')}</option>
      </select><ChevronDown size={12}/>
    </label>
  }

  function renderUser(message: Message) {
    return <article key={message.id} className="as-message as-user">
      <div className="as-message-byline">{t('reader.you')}</div>
      <div className="as-user-bubble">
        <ContextPreview paper={paper} quote={message.quote_text} page={message.quote_page} crop={message.crop_id} onPage={onPage}/>
        {!!message.attached_paper_ids?.length && <div className="as-context-tags">{message.attached_paper_ids.map(id =>
          <span title={libraryTitle(id)} key={id}>@ {libraryTitle(id)}</span>)}</div>}
        <div className="as-user-text">{message.content}</div>
      </div>
    </article>
  }

  return <section className="assistant-pane" aria-label={t('reader.assistant')}>
    <header className="as-header">
      <div className="segment as-tabs" role="group" aria-label={t('reader.sessions')}>
        <button type="button" aria-pressed={!translating} onClick={() => onTab('chat')}>{t('reader.analysis')}{chatCount > 0 && <small>{chatCount}</small>}</button>
        <button type="button" aria-pressed={translating} onClick={() => onTab('translate')}>{t('reader.translation')}{translationCount > 0 && <small>{translationCount}</small>}</button>
      </div>
      {translating
        ? <SkillSelector role="translation" value={translationSkill} onChange={setTranslationSkill} disabled={translation.busy}/>
        : <SkillSelector role="analysis" value={analysisSkill} onChange={setAnalysisSkill} disabled={busy}/>}
      <div className="as-header-actions">
        <button type="button" className="icon-btn" title={t('reader.stats')} aria-label={t('reader.stats')} aria-expanded={headerMenu === 'stats'}
          onClick={() => setHeaderMenu(headerMenu === 'stats' ? null : 'stats')}><ChartNoAxesColumn size={16}/></button>
        <button type="button" className="icon-btn" title={clearLabel} aria-label={clearLabel} disabled={sessionBusy || !(translating ? translationCount : paper.messages.length)}
          aria-expanded={headerMenu === 'clear'} onClick={() => setHeaderMenu(headerMenu === 'clear' ? null : 'clear')}><Trash2 size={15}/></button>
      </div>
      {headerMenu && <div className="as-menu">
        {headerMenu === 'stats' ? <><h3>{t('reader.stats')}</h3><dl>
          {translating ? <div><dt>{t('reader.savedTranslations')}</dt><dd>{t('reader.entryCount', { count: translationCount })}</dd></div> : <div><dt>{t('reader.finishedTurns')}</dt><dd>{t('reader.turnCount', { count: chatCount })}</dd></div>}
          <div><dt>{t('reader.highlights')}</dt><dd>{t('reader.entryCount', { count: paper.highlights.length })}</dd></div>
          <div><dt>{t('reader.captures')}</dt><dd>{t('reader.captureCount', { count: paper.crops.length })}</dd></div>
        </dl><button type="button" className="btn" onClick={() => setHeaderMenu(null)}>{t('reader.close')}</button></> : <>
          <h3>{t('reader.confirmClear', { label: clearLabel })}</h3><p>{translating ? t('reader.deleteTranslationsWarning') : t('reader.deleteChatWarning')}</p>
          <div><button type="button" className="btn" disabled={sessionBusy} onClick={() => setHeaderMenu(null)}>{t('reader.cancel')}</button>{' '}
            <button type="button" className="btn primary" disabled={sessionBusy} onClick={() => {
              if (translating) { setHeaderMenu(null); void translation.remove() }
              else void clear()
            }}>{t('reader.clear')}</button></div>
        </>}
      </div>}
    </header>
    <div className="as-transcript" hidden={translating} ref={transcript} onScroll={event => {
      const panel = event.currentTarget
      pinned.current = panel.scrollHeight - panel.scrollTop - panel.clientHeight < 70
    }}>
      {!paper.messages.length && !pending ? <div className="as-welcome">
        <div className="as-glyph"><BookOpen size={27} strokeWidth={1.35}/></div>
        <h3>{t('reader.welcome')}</h3>
        <div className="as-starters">{starters.map(({ text, Icon }) =>
          <button type="button" key={text} disabled={!ready} onClick={() => void send(t(text), attachment)}>
            <span><Icon size={17} strokeWidth={1.55}/><ArrowUpRight size={13}/></span>{t(text)}
          </button>)}</div>
      </div> : <div className="as-thread">
        {paper.messages.map(m => m.role === 'user' ? renderUser(m) : <article key={m.id} className="as-message">
          <div className="as-message-byline"><Sparkles size={13}/>{t('reader.assistantByline')}</div><Markdown onPage={onPage}>{m.content}</Markdown>
        </article>)}
        {pending && <>{renderUser(pending)}<article className="as-message" aria-busy="true"><div className="as-message-byline"><Sparkles size={13}/>{t('reader.assistantByline')}</div>
          {answer ? <Markdown onPage={onPage}>{answer}</Markdown> : <p className="as-thinking" role="status">{t('reader.thinking')}</p>}
        </article></>}
      </div>}
    </div>
    <div className="as-footer" hidden={translating}>
      {notice && <div className="notice as-error" role="status"><span>{readerError(notice, locale)}</span>
        <button type="button" className="as-text-action" onClick={onSettings}>{t('reader.settings')}</button>
        <button type="button" className="icon-btn" aria-label={t('reader.dismiss')} onClick={() => setNotice('')}><X size={13}/></button>
      </div>}
      <div className="as-composer">
        {mention && <div className="as-picker" aria-label={t('reader.availablePapers')}>
          <h3>{t('reader.citeReadPaper')}</h3>
          {libraryError ? <p>{readerError(libraryError, locale)} <button className="as-text-action" onClick={() => setLibraryAttempt(n => n + 1)}>{t('reader.retry')}</button></p>
            : !library ? <p>{t('reader.loadingHistory')}</p> : !choices.length ? <p>{t('reader.noMatches')}</p> :
              choices.map(p => <button type="button" key={p.id} onClick={() => choosePaper(p)}><BookOpen size={14}/><span>{p.title}</span></button>)}
        </div>}
        {attachment && !pending && <div className="as-staged">
          <ContextPreview paper={paper} quote={attachment.quote_text} page={attachment.quote_page} crop={attachment.crop_id} onPage={onPage}/>
          <button className="icon-btn" type="button" aria-label={t('reader.removeAttachment')} onClick={() => onAttach(null)}><X size={14}/></button>
        </div>}
        {!!mounted.length && <div className="as-context-tags">{mounted.map(id =>
          <button type="button" disabled={busy} key={id} onClick={() => setMounted(ids => ids.filter(v => v !== id))}
            title={t('reader.removePaper', { title: libraryTitle(id) })}>@ <span>{libraryTitle(id)}</span><X size={12}/></button>)}</div>}
        <textarea ref={field} rows={2} disabled={busy} aria-label={t('reader.question')} value={pending ? '' : draft} placeholder={t('reader.questionHint')}
          onChange={event => {
            const value = event.target.value
            const end = event.target.selectionStart
            const token = value.slice(0, end).match(/@([^\s@]*)$/)
            setDraft(value)
            setMention(token && mounted.length < 32 ? { start: end - token[0].length, end } : null)
          }}
          onKeyDown={event => {
            if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return
            if (event.key === 'Escape') setMention(null)
            if (event.key === 'Enter' && !event.shiftKey) {
              event.preventDefault()
              if (mention && choices[0]) choosePaper(choices[0])
              else if (!mention) void send(draft, attachment)
            }
          }}/>
        <div className="as-composer-tools">
          <button type="button" className="icon-btn" title={t('reader.citeReadPaper')} aria-label={t('reader.citeReadPaper')} aria-expanded={!!mention} disabled={busy || mounted.length >= 32}
            onClick={() => {
              if (mention) { setMention(null); return }
              const start = field.current?.selectionStart ?? draft.length
              const end = field.current?.selectionEnd ?? start
              setDraft(draft.slice(0, start) + '@' + draft.slice(end))
              setMention({ start, end: start + 1 })
              requestAnimationFrame(() => { field.current?.focus(); field.current?.setSelectionRange(start + 1, start + 1) })
            }}><AtSign size={16}/></button>
          {modelSelector('chat', t('reader.sendingModel'))}
          {pending ? <button type="button" className="as-send" aria-label={t('reader.stopGenerating')} title={t('reader.stopGenerating')} onClick={() => active.current?.abort()}><Square size={14} fill="currentColor"/></button>
            : <button type="button" className="as-send" aria-label={t('reader.sendQuestion')} title={t('reader.sendQuestion')} disabled={!ready || !draft.trim() || busy} onClick={() => void send(draft, attachment)}><ArrowUp size={19}/></button>}
        </div>
      </div>
    </div>
    <TranslationSession visible={translating} ready={ready} paperId={paper.id} items={paper.translations} session={translation}
      model={(translationOverride ?? settings?.translation_model)?.model} picker={modelSelector('translate', t('reader.translationModel'))}
      onPage={onPage} onAsk={context => { onAttach(context); onTab('chat') }} onSettings={onSettings}/>
  </section>
}

export default function AssistantPane(props: AssistantProps) {
  return <Assistant key={props.paper.id} {...props}/>
}
