import { useI18n } from '../i18n'
import { localizeError } from '../i18n/errors'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Check, Plus, Trash2 } from 'lucide-react'
import { errorMessage, json, request } from '../api/client'
import type { FeishuConfig, ModelRef, Provider, Settings } from '../types'
import Dialog from './Dialog'
import { SkillSelector, skillRoles } from './SkillSelector'

type SettingsKey = keyof typeof import('../i18n/settings').settingsMessages
type Feedback =
  | { key: SettingsKey; values?: Record<string, string>; error?: boolean }
  | { message: string; error: true }
type ModelRole = 'translation_model' | 'chat_model' | 'archive_model'
const roles: [ModelRole, SettingsKey][] = [
  ['translation_model', 'settings.translationModel'],
  ['chat_model', 'settings.chatModel'],
  ['archive_model', 'settings.archiveModel'],
]

const cliNames: Record<Exclude<Provider['provider_type'], 'openai'>, string> = {
  claude_cli: 'Claude CLI',
  codex_cli: 'Codex CLI',
  gemini_cli: 'Gemini CLI',
  agy_cli: 'AGY CLI',
}

type Preset = Pick<Provider, 'name' | 'provider_type'> & {
  model: string
  base_url?: string
  supports_vision?: boolean
}

const presets: Preset[] = [
  { name: 'OpenAI', provider_type: 'openai', base_url: 'https://api.openai.com/v1', model: 'gpt-4.1-mini', supports_vision: true },
  { name: 'DeepSeek', provider_type: 'openai', base_url: 'https://api.deepseek.com', model: 'deepseek-flash' },
  { name: 'OpenRouter', provider_type: 'openai', base_url: 'https://openrouter.ai/api/v1', model: 'openai/gpt-4.1-mini', supports_vision: true },
  { name: 'Ollama', provider_type: 'openai', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen3:8b' },
  { name: 'Claude CLI', provider_type: 'claude_cli', model: 'sonnet' },
  { name: 'Codex CLI', provider_type: 'codex_cli', model: 'gpt-5.4', supports_vision: true },
  { name: 'Gemini CLI', provider_type: 'gemini_cli', model: 'auto' },
  { name: 'AGY CLI', provider_type: 'agy_cli', model: 'gemini-4-hydrogen-medium' },
]

function textOnly(providerType: Provider['provider_type']) {
  return providerType === 'claude_cli' || providerType === 'gemini_cli'
}

function FeedbackLine({ value }: { value: Feedback | null }) {
  const { t, locale } = useI18n()
  if (!value) return null
  return <p className={value.error ? 'notice' : 'ps-success'} role={value.error ? 'alert' : 'status'}>
    {!value.error && <Check size={15} />}{'message' in value ? localizeError(value.message, locale) : t(value.key, value.values)}
  </p>
}

function Profile({ profile, update, remove }: {
  profile: Provider; update: (p: Provider) => void; remove: () => void
}) {
  const { t } = useI18n()
  const cliName = profile.provider_type === 'openai' ? null : cliNames[profile.provider_type]
  const allowVision = !textOnly(profile.provider_type)
  const [models, setModels] = useState(profile.models.join(', '))
  const [key, setKey] = useState(profile.api_key.startsWith('sk-***') ? '' : profile.api_key)
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [testing, setTesting] = useState(false)
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])

  function change(patch: Partial<Provider>) {
    active.current?.abort()
    setTesting(false)
    setFeedback(null)
    update({ ...profile, ...patch })
  }

  async function test() {
    active.current?.abort()
    const controller = new AbortController()
    active.current = controller
    setFeedback(null)
    setTesting(true)
    try {
      await request('/api/settings/test-provider', {
        ...json('POST', {
          provider_id: profile.id, provider_type: profile.provider_type, base_url: profile.base_url.trim(),
          model: profile.models[0], api_key: profile.api_key,
        }),
        signal: controller.signal,
      })
      if (!controller.signal.aborted) setFeedback({ key: 'settings.connected', values: { model: profile.models[0] } })
    } catch (error) {
      if (!controller.signal.aborted) setFeedback({ message: errorMessage(error), error: true })
    } finally {
      if (!controller.signal.aborted) setTesting(false)
    }
  }

  return <section className="ps-section">
    <div className="ps-section-heading">
      <h3>{t('settings.profile')}</h3>
      <button className="icon-btn" type="button" aria-label={t('settings.removeProvider')} title={t('settings.removeProvider')} onClick={remove}>
        <Trash2 size={16}/>
      </button>
    </div>
    <label className="ps-field">{t('settings.name')}
      <input value={profile.name} onChange={e => change({ name: e.target.value })} placeholder={t('settings.providerName')} />
    </label>
    <label className="ps-field">{t('settings.providerType')}
      <select value={profile.provider_type} onChange={e => {
        const provider_type = e.target.value as Provider['provider_type']
        setKey('')
        change({ provider_type, base_url: '', api_key: '', has_api_key: false,
          supports_vision: !textOnly(provider_type) && profile.supports_vision })
      }}>
        <option value="openai">{t('settings.openaiCompatible')}</option>
        {Object.entries(cliNames).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
      </select>
    </label>
    {cliName ? <p className="ps-help">
      {t('settings.localCli', { provider: cliName })}{!allowVision && <> {t('settings.textOnly')}</>}
    </p> : <>
    <label className="ps-field">{t('settings.endpoint')}
      <input type="url" value={profile.base_url} onChange={e => change({ base_url: e.target.value })}
        placeholder="https://api.example.com/v1" spellCheck={false} />
    </label>
    <label className="ps-field">{t('settings.apiKey')}
      <input type="password" autoComplete="new-password" value={key}
        placeholder={profile.has_api_key ? t('settings.storedKey') : t('settings.enterKey')}
        onChange={e => { setKey(e.target.value); change({ api_key: e.target.value }) }} />
    </label>
    </>}
    <label className="ps-field">{t('settings.modelIds')}
      <textarea rows={2} value={models} placeholder={t('settings.modelListHint')} spellCheck={false} onChange={e => {
        const value = e.target.value
        setModels(value)
        change({ models: [...new Set(value.split(/[,，\n]/).map(m => m.trim()).filter(Boolean))] })
      }} />
    </label>
    <div className="ps-actions">
      {allowVision && <label className="ps-check"><input type="checkbox" checked={profile.supports_vision}
        onChange={e => change({ supports_vision: e.target.checked })} />{t('settings.visionInput')}</label>}
      <button type="button" className="btn" disabled={testing || !profile.models.length || (!cliName && !profile.base_url.trim())} onClick={test}>
        {testing ? t('settings.testing') : t('settings.test')}
      </button>
    </div>
    <FeedbackLine value={feedback} />
  </section>
}

function WikiFields({ value, update }: { value: FeishuConfig; update: (f: FeishuConfig) => void }) {
  const { t } = useI18n()
  const [testing, setTesting] = useState(false)
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])
  const target = value.wiki_url || value.parent_node_token

  function change(patch: Partial<FeishuConfig>) {
    active.current?.abort()
    setTesting(false)
    setFeedback(null)
    update({ ...value, ...patch })
  }

  async function verify() {
    active.current?.abort()
    const controller = new AbortController()
    active.current = controller
    setTesting(true)
    setFeedback(null)
    try {
      const node = await request<{ node_token: string; title: string; space_id: string }>('/api/settings/test-feishu', {
        ...json('POST', { wiki_url_or_token: target.trim() }), signal: controller.signal,
      })
      if (!controller.signal.aborted) {
        update({ ...value, parent_node_token: node.node_token, space_id: node.space_id, target_title: node.title })
        setFeedback({ key: 'settings.verified' })
      }
    } catch (error) {
      if (!controller.signal.aborted) setFeedback({ error: true, message: errorMessage(error) })
    } finally {
      if (!controller.signal.aborted) setTesting(false)
    }
  }

  return <section className="ps-section">
    <h3>{t('settings.wiki')}</h3>
    <label className="ps-field">{t('settings.nodeLink')}
      <input value={target} placeholder="https://your-org.feishu.cn/wiki/... / https://your-org.larksuite.com/wiki/..." spellCheck={false}
        onChange={e => {
          const raw = e.target.value
          change({ wiki_url: raw.includes('://') ? raw : '', parent_node_token: raw.includes('://') ? '' : raw, space_id: '', target_title: '' })
        }} />
    </label>
    <p className="ps-help">{t('settings.defaultLibraryHint')} {t('settings.brandSetup', {
      feishu: 'lark-cli config init --brand feishu', lark: 'lark-cli config init --brand lark',
    })}</p>
    <label className="ps-field">{t('settings.spaceId')}
      <input value={value.space_id} placeholder={t('settings.spaceHint')}
        onChange={e => change({ space_id: e.target.value, target_title: '' })} />
    </label>
    <div className="ps-actions">
      <button type="button" className="btn" disabled={!target.trim() || testing} onClick={verify}>
        {testing ? t('settings.verifying') : t('settings.verify')}
      </button>
    </div>
    <FeedbackLine value={feedback} />
    {value.target_title && <p className="ps-target">{t('settings.targetNode')} <strong>{value.target_title}</strong></p>}
  </section>
}

function available(ref: ModelRef | null, providers: Provider[]) {
  return ref && providers.some(p => p.id === ref.provider_id && p.models.includes(ref.model)) ? ref : null
}

export default function SettingsModal({ onClose, onSaved }: { onClose: () => void; onSaved: (s: Settings) => void }) {
  const { t, locale, setLocale } = useI18n()
  const [draft, setDraft] = useState<Settings | null>(null)
  const [section, setSection] = useState<'models' | 'wiki'>('models')
  const [profileId, setProfileId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Feedback | null>(null)
  const [reload, setReload] = useState(0)
  const originals = useRef<Provider[]>([])
  const submitLock = useRef(false)
  useEffect(() => {
    const controller = new AbortController()
    setError(null)
    request<Settings>('/api/settings', { signal: controller.signal }).then(value => {
      if (controller.signal.aborted) return
      originals.current = value.providers
      setDraft(value)
      setProfileId(value.providers[0]?.id || '')
    }).catch(e => { if (!controller.signal.aborted) setError({ error: true, message: errorMessage(e) }) })
    return () => controller.abort()
  }, [reload])

  function add(preset?: Preset) {
    const p: Provider = {
      id: 'provider-' + crypto.randomUUID(), name: preset?.name ?? '', api_key: '', has_api_key: false,
      provider_type: preset?.provider_type ?? 'openai', base_url: preset?.base_url ?? '',
      models: preset ? [preset.model] : [], supports_vision: preset?.supports_vision ?? false,
    }
    setDraft(current => {
      if (!current) return current
      const next = { ...current, providers: [...current.providers, p] }
      if (preset && !current.providers.length) {
        const ref = { provider_id: p.id, model: preset.model }
        for (const [role] of roles) next[role] ??= ref
      }
      return next
    })
    setProfileId(p.id)
  }

  async function save(e: FormEvent) {
    e.preventDefault()
    if (!draft || submitLock.current) return
    setError(null)
    for (const p of draft.providers) {
      let endpoint: URL | null = null
      try { endpoint = new URL(p.base_url) } catch { /* Display the invalid profile below. */ }
      const previous = originals.current.find(item => item.id === p.id)
      let problem: SettingsKey | undefined
      if (!p.name.trim()) problem = 'settings.nameRequired'
      else if (p.provider_type !== 'openai') continue
      else if (!endpoint || !['http:', 'https:'].includes(endpoint.protocol) || endpoint.username || endpoint.password || endpoint.search || endpoint.hash) problem = 'settings.invalidEndpoint'
      else if (previous?.has_api_key && new URL(previous.base_url).origin !== endpoint.origin &&
               (!p.api_key.trim() || p.api_key.startsWith('sk-***'))) problem = 'settings.newKeyRequired'
      if (problem) {
        setSection('models')
        setProfileId(p.id)
        setError({ key: problem, error: true })
        return
      }
    }
    if (draft.feishu.space_id.trim() && !draft.feishu.wiki_url.trim() && !draft.feishu.parent_node_token.trim()) {
      setSection('wiki')
      setError({ key: 'settings.targetRequired', error: true })
      return
    }
    const settings = { ...draft, feishu: {
      ...draft.feishu,
      wiki_url: draft.feishu.wiki_url.trim(),
      parent_node_token: draft.feishu.parent_node_token.trim(),
      space_id: draft.feishu.space_id.trim(),
    } }
    for (const [role] of roles) settings[role] = available(draft[role], draft.providers)
    submitLock.current = true
    setBusy(true)
    try {
      const result = await request<Settings>('/api/settings', json('PUT', settings))
      onSaved(result)
      onClose()
    } catch (err) {
      setError({ error: true, message: errorMessage(err) })
    } finally {
      submitLock.current = false
      setBusy(false)
    }
  }

  const selected = draft?.providers.find(p => p.id === profileId)
  return <Dialog title={t('settings.title')} onClose={onClose} locked={busy} footer={<>
    <button type="button" className="btn" disabled={busy} onClick={onClose}>{t('settings.cancel')}</button>
    <button type="submit" form="ps-settings-form" className="btn primary" disabled={!draft || busy}>{busy ? t('settings.saving') : t('settings.save')}</button>
  </>}>
    <div className="ps-language-row">
      <span id="ps-language-label">{t('settings.language')}</span>
      <div className="ps-switch" role="group" aria-labelledby="ps-language-label">
        <button type="button" lang="zh" aria-pressed={locale === 'zh'} onClick={() => setLocale('zh')}>中文</button>
        <button type="button" lang="en" aria-pressed={locale === 'en'} onClick={() => setLocale('en')}>English</button>
      </div>
    </div>
    <FeedbackLine value={error} />
    {!draft ? error ? <button className="btn" onClick={() => setReload(n => n + 1)}>{t('settings.reload')}</button> :
      <p className="ps-help" role="status">{t('settings.loading')}</p> :
      <form id="ps-settings-form" noValidate onSubmit={save}>
        <fieldset className="ps-form" disabled={busy}>
          <div className="ps-switch" role="group" aria-label={t('settings.categories')}>
            <button type="button" aria-pressed={section === 'models'} onClick={() => setSection('models')}>{t('settings.models')}</button>
            <button type="button" aria-pressed={section === 'wiki'} onClick={() => setSection('wiki')}>{t('settings.wiki')}</button>
          </div>
          {section === 'models' ? <>
            <section className="ps-section">
              <h3 id="ps-provider-presets">{t('settings.addProvider')}</h3>
              <div className="ps-options" role="group" aria-labelledby="ps-provider-presets">
                {presets.map(preset => <button className="btn" type="button" key={preset.name}
                  onClick={() => add(preset)}>{preset.name === 'Ollama' ? t('settings.localOllama') : preset.name}</button>)}
                <button className="btn" type="button" onClick={() => add()}><Plus size={15} />{t('settings.custom')}</button>
              </div>
            </section>
            {draft.providers.length > 0 && <div className="ps-profiles" role="group" aria-label={t('settings.providers')}>
              {draft.providers.map(p => <button type="button" className="btn" key={p.id} aria-pressed={p.id === profileId}
                onClick={() => setProfileId(p.id)}>{p.name || t('settings.newProvider')}</button>)}
            </div>}
            {selected && <Profile key={selected.id} profile={selected}
              update={p => setDraft(s => s && ({ ...s, providers: s.providers.map(v => v.id === p.id ? p : v) }))}
              remove={() => {
                const providers = draft.providers.filter(p => p.id !== selected.id)
                setDraft({ ...draft, providers })
                setProfileId(providers[0]?.id || '')
              }} />}
            <section className="ps-section">
              <h3>{t('settings.defaultModels')}</h3>
              {roles.map(([role, label]) => <label key={role} className="ps-field">{t(label)}
                <select value={JSON.stringify(available(draft[role], draft.providers))} onChange={e => {
                  const value = JSON.parse(e.target.value) as ModelRef | null
                  setDraft({ ...draft, [role]: value })
                }}>
                  <option value="null">{t('settings.noneSelected')}</option>
                  {draft.providers.map(p => <optgroup key={p.id} label={p.name || t('settings.newProvider')}>
                    {p.models.map(model => <option key={model} value={JSON.stringify({ provider_id: p.id, model })}>
                      {p.name || t('settings.newProvider')} · {model}{p.supports_vision ? ' · ' + t('settings.vision') : ''}
                    </option>)}
                  </optgroup>)}
                </select>
              </label>)}
            </section>
            <section className="ps-section">
              <h3>{t('settings.defaultSkills')}</h3>
              {skillRoles.map(role => <SkillSelector key={role} role={role} value={draft[`${role}_skill`] || ''} allowDefault
                onChange={id => setDraft({ ...draft, [`${role}_skill`]: id || null })}/>)}
            </section>
          </> : <WikiFields value={draft.feishu} update={feishu => setDraft(s => s && ({ ...s, feishu }))} />}
        </fieldset>
      </form>}
  </Dialog>
}
