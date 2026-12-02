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
  { format: 'docx', label: '导出 Word (.docx)', icon: FileText },
  { format: 'pptx', label: '导出 PPT (.pptx)', icon: Presentation },
  { format: 'markdown', label: '下载 Markdown (.md)', icon: Download },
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
  const clips = paper.crops
  const [selection, setSelection] = useState(() => clips.filter(c => c.is_ppt_clip).map(c => c.id))
  const ids = clips.map(c => c.id).filter(id => selection.includes(id))
  const [skillId, setSkillId] = useSkillSelection('archive')
  const [draft, setDraft] = useState<Draft | null>(null)
  const [editing, setEditing] = useState(false)
  const [location, setLocation] = useState<'default' | 'library' | 'custom'>('default')
  const [node, setNode] = useState('')
  const [result, setResult] = useState<Result | null>(null)
  const [error, setError] = useState('')
  const [pending, setPending] = useState<Action | null>(null)
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])
  const configuredTarget = settings?.feishu.target_title || settings?.feishu.parent_node_token || settings?.feishu.wiki_url

  async function run(action: Action) {
    if (active.current || (result && (action === 'draft' || action === 'publish'))) return
    const controller = new AbortController()
    active.current = controller
    setPending(action)
    setError('')
    try {
      if (action === 'draft') {
        const next = await request<Draft>(paperPath(paper.id, '/archive/draft'), {
          ...json('POST', { include_crop_ids: ids, skill_id: skillId || undefined }), signal: controller.signal,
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
        const message = errorMessage(e)
        setError(action === 'publish' ? message + ' 请先在飞书确认文档状态，再决定是否重试。' : message)
      }
    } finally {
      if (!controller.signal.aborted) setPending(null)
      active.current = null
    }
  }

  const invalidDraft = !draft?.title.trim() || !draft.markdown.trim()

  return <Dialog title="归档导出" onClose={onClose} locked={pending === 'publish'} footer={
    draft ? <div className="ps-archive-actions" aria-label="归档操作" role="group">
      {archiveExports.map(({ format, label, icon: Icon }) => <button type="button" key={format} className="btn"
        disabled={!!pending || invalidDraft} onClick={() => run(format)}>
        <Icon />{pending === format ? '正在导出…' : label}
      </button>)}
      {result ? <button type="button" className="btn primary" onClick={onClose}>完成</button> :
        <button type="button" className="btn primary" disabled={!!pending || invalidDraft ||
          (location === 'custom' && !/^[a-zA-Z0-9][a-zA-Z0-9_-]*$/.test(node.trim()))} onClick={() => run('publish')}>
          {pending === 'publish' ? '正在写入飞书…' : '写入飞书知识库'}
        </button>}
    </div> : <>
      <button type="button" className="btn" onClick={onClose}>取消</button>
      <button type="button" className="btn primary" disabled={!!pending} onClick={() => run('draft')}>
        {pending === 'draft' ? '正在生成预览…' : '生成归档预览'}
      </button>
    </>
  }>
    {error && <p className="notice" role="alert">{error}</p>}
    {result ? <section className="ps-section">
      <h3 className="ps-success"><Check size={18}/>文档已创建</h3>
      <p>{draft?.title}</p>
      <p className="ps-help">已嵌入 {result.uploaded_crops} 张截图。</p>
      <FeishuLink url={result.url} label="打开飞书文档" />
      {!!result.warnings?.length && <div className="notice" role="status">
        <strong>以下素材未成功嵌入</strong>
        <ul>{result.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>
      </div>}
    </section> : <fieldset className="ps-form ps-archive-form" disabled={!!pending}>
      <section className="ps-section">
        {!draft && <>
          <h3 className="ps-paper-title">{paper.title}</h3>
          <p className="ps-help">归档草稿汇集论文全文、{paper.highlights.length} 条高亮、{paper.messages.length} 条对话消息和选中的截图。</p>
          <div className="ps-actions"><span className="ps-target">归档模型 <strong>{settings?.archive_model?.model || '未配置'}</strong></span>
            <button className="btn" type="button" onClick={onSettings}>模型与知识库设置</button></div>
        </>}
        <div className="ps-archive-skill">
          <SkillSelector role="archive" value={skillId} onChange={setSkillId} />
          {draft && <button type="button" className="btn" onClick={() => run('draft')}>
            <RotateCcw />{pending === 'draft' ? '正在生成…' : '重新生成'}
          </button>}
        </div>
      </section>
      {draft && <section className="ps-section">
        <label className="ps-field">文档标题
          <input value={draft.title} onChange={e => setDraft({ ...draft, title: e.target.value })} />
        </label>
        <div className="ps-section-heading">
          <h3>归档正文</h3>
          <div className="ps-switch" role="group" aria-label="正文显示方式">
            <button type="button" aria-pressed={!editing} onClick={() => setEditing(false)}>预览</button>
            <button type="button" aria-pressed={editing} onClick={() => setEditing(true)}>编辑 Markdown</button>
          </div>
        </div>
        {editing ? <textarea className="ps-markdown-editor" aria-label="Markdown 正文" rows={12}
          value={draft.markdown} onChange={e => setDraft({ ...draft, markdown: e.target.value })} /> :
          <div className="ps-archive-preview"><Markdown>{draft.markdown}</Markdown></div>}
      </section>}
      {!!clips.length && <section className="ps-section">
        <h3>归档截图 <span className="ps-count">{ids.length}/{clips.length}</span></h3>
        <div className="ps-archive-clips">
          {clips.map(c => <label className="ps-archive-clip" key={c.id}>
            <input type="checkbox" checked={ids.includes(c.id)} onChange={e => {
              const checked = e.target.checked
              setSelection(previous => checked ? [...previous, c.id] : previous.filter(id => id !== c.id))
            }}/>
            <img src={cropImage(paper.id, c.id)} alt="" loading="lazy"/>
            <span><small className="ps-page">P.{c.page}</small>{c.caption || '未命名截图'}</span>
          </label>)}
        </div>
      </section>}
      {draft && <section className="ps-section">
        <label className="ps-field">飞书归档位置
          <select value={location} onChange={e => setLocation(e.target.value as typeof location)}>
            <option value="default">使用设置 · {configuredTarget || '我的文档库'}</option>
            <option value="library">我的文档库</option>
            <option value="custom">指定其他父节点</option>
          </select>
        </label>
        {location === 'custom' && <label className="ps-field">父节点 Token
          <input value={node} placeholder="Wiki 链接中 /wiki/ 后的 Token" spellCheck={false} onChange={e => setNode(e.target.value)} />
        </label>}
        {paper.feishu_url && <p className="ps-help">写入飞书会创建新文档。 <FeishuLink url={paper.feishu_url} label="查看上次归档" /></p>}
      </section>}
    </fieldset>}
  </Dialog>
}
