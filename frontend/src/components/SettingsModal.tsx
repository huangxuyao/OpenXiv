import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Check, Plus, Trash2 } from 'lucide-react'
import { errorMessage, json, request } from '../api/client'
import type { FeishuConfig, ModelRef, Provider, Settings } from '../types'
import Dialog from './Dialog'
import { SkillSelector, skillRoles } from './SkillSelector'

type Feedback = { text: string; error?: boolean }
type ModelRole = 'translation_model' | 'chat_model' | 'archive_model'
const roles: [ModelRole, string][] = [
  ['translation_model', '快速翻译模型'],
  ['chat_model', '深度问答 / 识图模型'],
  ['archive_model', '归档总结模型'],
]

const providerTypes: Record<Provider['provider_type'], string> = {
  openai: 'OpenAI 兼容 API',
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
  { name: 'Ollama 本地', provider_type: 'openai', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen3:8b' },
  { name: 'Claude CLI', provider_type: 'claude_cli', model: 'sonnet' },
  { name: 'Codex CLI', provider_type: 'codex_cli', model: 'gpt-5.4', supports_vision: true },
  { name: 'Gemini CLI', provider_type: 'gemini_cli', model: 'auto' },
  { name: 'AGY CLI', provider_type: 'agy_cli', model: 'gemini-4-hydrogen-medium' },
]

function textOnly(providerType: Provider['provider_type']) {
  return providerType === 'claude_cli' || providerType === 'gemini_cli'
}

function FeedbackLine({ value }: { value: Feedback | null }) {
  if (!value) return null
  return <p className={value.error ? 'notice' : 'ps-success'} role={value.error ? 'alert' : 'status'}>
    {!value.error && <Check size={15} />}{value.text}
  </p>
}

function Profile({ profile, update, remove }: {
  profile: Provider; update: (p: Provider) => void; remove: () => void
}) {
  const local = profile.provider_type !== 'openai'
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
      if (!controller.signal.aborted) setFeedback({ text: '已连接 · ' + profile.models[0] })
    } catch (error) {
      if (!controller.signal.aborted) setFeedback({ text: errorMessage(error), error: true })
    } finally {
      if (!controller.signal.aborted) setTesting(false)
    }
  }

  return <section className="ps-section">
    <div className="ps-section-heading">
      <h3>服务商配置</h3>
      <button className="icon-btn" type="button" aria-label="移除此服务商" title="移除此服务商" onClick={remove}>
        <Trash2 size={16}/>
      </button>
    </div>
    <label className="ps-field">名称
      <input value={profile.name} onChange={e => change({ name: e.target.value })} placeholder="服务商名称" />
    </label>
    <label className="ps-field">服务商类型
      <select value={profile.provider_type} onChange={e => {
        const provider_type = e.target.value as Provider['provider_type']
        setKey('')
        change({ provider_type, base_url: '', api_key: '', has_api_key: false,
          supports_vision: !textOnly(provider_type) && profile.supports_vision })
      }}>
        {Object.entries(providerTypes).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
      </select>
    </label>
    {local ? <p className="ps-help">使用本机已登录的 {providerTypes[profile.provider_type]}。{allowVision ? '' : '此接入支持文本输入。'}</p> : <>
    <label className="ps-field">接口地址
      <input type="url" value={profile.base_url} onChange={e => change({ base_url: e.target.value })}
        placeholder="https://api.example.com/v1" spellCheck={false} />
    </label>
    <label className="ps-field">API Key
      <input type="password" autoComplete="new-password" value={key}
        placeholder={profile.has_api_key ? '已保存 · 留空保留当前密钥' : '输入密钥（本地服务可留空）'}
        onChange={e => { setKey(e.target.value); change({ api_key: e.target.value }) }} />
    </label>
    </>}
    <label className="ps-field">模型 ID
      <textarea rows={2} value={models} placeholder="多个模型用逗号或换行分隔" spellCheck={false} onChange={e => {
        const value = e.target.value
        setModels(value)
        change({ models: [...new Set(value.split(/[,，\n]/).map(m => m.trim()).filter(Boolean))] })
      }} />
    </label>
    <div className="ps-actions">
      {allowVision && <label className="ps-check"><input type="checkbox" checked={profile.supports_vision}
        onChange={e => change({ supports_vision: e.target.checked })} />支持图像输入</label>}
      <button type="button" className="btn" disabled={testing || !profile.models.length || (!local && !profile.base_url.trim())} onClick={test}>
        {testing ? '正在测试…' : '测试连接'}
      </button>
    </div>
    <FeedbackLine value={feedback} />
  </section>
}

function WikiFields({ value, update }: { value: FeishuConfig; update: (f: FeishuConfig) => void }) {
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
        setFeedback({ text: '已验证知识库节点' })
      }
    } catch (error) {
      if (!controller.signal.aborted) setFeedback({ error: true, text: errorMessage(error) })
    } finally {
      if (!controller.signal.aborted) setTesting(false)
    }
  }

  return <section className="ps-section">
    <h3>飞书知识库</h3>
    <label className="ps-field">Wiki 链接或父节点 Token
      <input value={target} placeholder="https://example.feishu.cn/wiki/…" spellCheck={false}
        onChange={e => {
          const raw = e.target.value
          change({ wiki_url: raw.includes('://') ? raw : '', parent_node_token: raw.includes('://') ? '' : raw, space_id: '', target_title: '' })
        }} />
    </label>
    <p className="ps-help">留空时，归档将写入飞书「我的文档库」。</p>
    <label className="ps-field">知识空间 ID
      <input value={value.space_id} placeholder="验证节点后自动填入，也可手动填写"
        onChange={e => change({ space_id: e.target.value, target_title: '' })} />
    </label>
    <div className="ps-actions">
      <button type="button" className="btn" disabled={!target.trim() || testing} onClick={verify}>
        {testing ? '正在解析…' : '验证并解析知识库节点'}
      </button>
    </div>
    <FeedbackLine value={feedback} />
    {value.target_title && <p className="ps-target">目标节点 <strong>{value.target_title}</strong></p>}
  </section>
}

function available(ref: ModelRef | null, providers: Provider[]) {
  return ref && providers.some(p => p.id === ref.provider_id && p.models.includes(ref.model)) ? ref : null
}

export default function SettingsModal({ onClose, onSaved }: { onClose: () => void; onSaved: (s: Settings) => void }) {
  const [draft, setDraft] = useState<Settings | null>(null)
  const [section, setSection] = useState<'models' | 'wiki'>('models')
  const [profileId, setProfileId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)
  const originals = useRef<Provider[]>([])
  const submitLock = useRef(false)
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    request<Settings>('/api/settings', { signal: controller.signal }).then(value => {
      if (controller.signal.aborted) return
      originals.current = value.providers
      setDraft(value)
      setProfileId(value.providers[0]?.id || '')
    }).catch(e => { if (!controller.signal.aborted) setError(errorMessage(e)) })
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
    setError('')
    for (const p of draft.providers) {
      let endpoint: URL | null = null
      try { endpoint = new URL(p.base_url) } catch { /* Display the invalid profile below. */ }
      const previous = originals.current.find(item => item.id === p.id)
      let problem = ''
      if (!p.name.trim()) problem = '请填写服务商名称。'
      else if (p.provider_type !== 'openai') continue
      else if (!endpoint || !['http:', 'https:'].includes(endpoint.protocol) || endpoint.username || endpoint.password || endpoint.search || endpoint.hash) problem = '请填写有效的 HTTP(S) 接口地址。'
      else if (previous?.has_api_key && new URL(previous.base_url).origin !== endpoint.origin &&
               (!p.api_key.trim() || p.api_key.startsWith('sk-***'))) problem = '接口域名或端口已更改，请输入新地址的 API Key。'
      if (problem) {
        setSection('models')
        setProfileId(p.id)
        setError(problem)
        return
      }
    }
    if (draft.feishu.space_id.trim() && !draft.feishu.wiki_url.trim() && !draft.feishu.parent_node_token.trim()) {
      setSection('wiki')
      setError('请同时填写知识库链接或父节点 Token，以确定文档位置。')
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
      setError(errorMessage(err))
    } finally {
      submitLock.current = false
      setBusy(false)
    }
  }

  const selected = draft?.providers.find(p => p.id === profileId)
  return <Dialog title="设置" onClose={onClose} locked={busy} footer={<>
    <button type="button" className="btn" disabled={busy} onClick={onClose}>取消</button>
    <button type="submit" form="ps-settings-form" className="btn primary" disabled={!draft || busy}>{busy ? '正在保存…' : '保存设置'}</button>
  </>}>
    {error && <p className="notice" role="alert">{error}</p>}
    {!draft ? error ? <button className="btn" onClick={() => setReload(n => n + 1)}>重新加载</button> :
      <p className="ps-help" role="status">正在读取设置…</p> :
      <form id="ps-settings-form" noValidate onSubmit={save}>
        <fieldset className="ps-form" disabled={busy}>
          <div className="ps-switch" role="group" aria-label="设置分类">
            <button type="button" aria-pressed={section === 'models'} onClick={() => setSection('models')}>模型配置</button>
            <button type="button" aria-pressed={section === 'wiki'} onClick={() => setSection('wiki')}>飞书知识库</button>
          </div>
          {section === 'models' ? <>
            <section className="ps-section">
              <h3 id="ps-provider-presets">快速添加服务商</h3>
              <div className="ps-options" role="group" aria-labelledby="ps-provider-presets">
                {presets.map(preset => <button className="btn" type="button" key={preset.name}
                  onClick={() => add(preset)}>{preset.name}</button>)}
                <button className="btn" type="button" onClick={() => add()}><Plus size={15} />自定义</button>
              </div>
            </section>
            {draft.providers.length > 0 && <div className="ps-profiles" role="group" aria-label="已添加服务商">
              {draft.providers.map(p => <button type="button" className="btn" key={p.id} aria-pressed={p.id === profileId}
                onClick={() => setProfileId(p.id)}>{p.name || '新服务商'}</button>)}
            </div>}
            {selected && <Profile key={selected.id} profile={selected}
              update={p => setDraft(s => s && ({ ...s, providers: s.providers.map(v => v.id === p.id ? p : v) }))}
              remove={() => {
                const providers = draft.providers.filter(p => p.id !== selected.id)
                setDraft({ ...draft, providers })
                setProfileId(providers[0]?.id || '')
              }} />}
            <section className="ps-section">
              <h3>默认模型</h3>
              {roles.map(([role, label]) => <label key={role} className="ps-field">{label}
                <select value={JSON.stringify(available(draft[role], draft.providers))} onChange={e => {
                  const value = JSON.parse(e.target.value) as ModelRef | null
                  setDraft({ ...draft, [role]: value })
                }}>
                  <option value="null">未选择</option>
                  {draft.providers.map(p => <optgroup key={p.id} label={p.name || '新服务商'}>
                    {p.models.map(model => <option key={model} value={JSON.stringify({ provider_id: p.id, model })}>
                      {p.name || '新服务商'} · {model}{p.supports_vision ? ' · 视觉' : ''}
                    </option>)}
                  </optgroup>)}
                </select>
              </label>)}
            </section>
            <section className="ps-section">
              <h3>默认技能</h3>
              {skillRoles.map(role => <SkillSelector key={role} role={role} value={draft[`${role}_skill`] || ''} allowDefault
                onChange={id => setDraft({ ...draft, [`${role}_skill`]: id || null })}/>)}
            </section>
          </> : <WikiFields value={draft.feishu} update={feishu => setDraft(s => s && ({ ...s, feishu }))} />}
        </fieldset>
      </form>}
  </Dialog>
}
