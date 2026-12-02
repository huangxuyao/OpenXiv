import { useI18n } from '../i18n'
import { memo } from 'react'
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown'
import { fromMarkdown } from 'mdast-util-from-markdown'
import { visit } from 'unist-util-visit'
import { cropImage } from '../api/client'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import type { Link, Root } from 'mdast'
import { findAndReplace } from 'mdast-util-find-and-replace'
import 'katex/dist/katex.min.css'
import './assistant.css'

function pageCitations() {
  return (tree: Root) => {
    findAndReplace(tree, [/\[\s*p\s*\.\s*([1-9]\d*)\s*\]/gi, (label: string, page: string): Link => ({
      type: 'link', url: `#paper-page-${page}`, children: [{ type: 'text', value: label }],
    })], { ignore: ['link', 'linkReference'] })
  }
}

function normalizeProse(source: string) {
  const opener = /\\[\\$]|\\\(|\\\[|\$\$|\$/g
  let output = ''
  let start = 0
  for (let match; (match = opener.exec(source)); ) {
    const delimiter = match[0]
    if (delimiter === '\\\\' || delimiter === '\\$') continue
    const inline = delimiter === '\\(' || delimiter === '$'
    const closing = delimiter === '\\(' ? '\\)' : delimiter === '\\[' ? '\\]' : delimiter
    let end: number
    if (delimiter === '$') {
      // A dollar in a price must not borrow the opener of the next expression.
      const close = /\\.|\$+|\n[ \t]*\n/g
      close.lastIndex = opener.lastIndex
      let candidate
      do { candidate = close.exec(source) } while (candidate?.[0].startsWith('\\'))
      end = candidate?.[0] === '$' ? candidate.index : -1
      if (/^\d/.test(source[opener.lastIndex] ?? '') &&
          (end < 0 || /^\d[\d.,]*(?:[,:;!?]\s*|\s+[\p{L}]{2,}|\s+$)/u.test(source.slice(opener.lastIndex, end)))) {
        output += source.slice(start, match.index) + '\\$'
        start = opener.lastIndex
        continue
      }
    } else {
      end = source.indexOf(closing, opener.lastIndex)
    }
    if (end < 0) continue
    const body = source.slice(opener.lastIndex, end).trim()
      .replace(/\\[bB]igl(?=\()/g, '\\left').replace(/\\[bB]igr(?=\))/g, '\\right')
    if (!body) continue
    const before = source.slice(start, match.index)
    output += inline ? before + '$' + body + '$' : before.replace(/[ \t]+$/, '') + '\n\n$$\n' + body + '\n$$\n\n'
    start = end + closing.length
    opener.lastIndex = start
  }
  return (output + source.slice(start))
    // A closing ** between CJK punctuation and a letter cannot close emphasis.
    .replace(/\*\*([^*\n]*?)(（[^（）\n]*\$(?:\\.|[^$\n])+\$[^（）\n]*）|\$(?:\\.|[^$\n])+\$)\*\*/g,
      (_, prefix: string, math: string) => prefix.trimEnd()
        ? '**' + prefix.trimEnd() + '**' + prefix.slice(prefix.trimEnd().length) + math : prefix + math)
}

function normalizeMath(source: string) {
  if (!/\$|\\[([]/.test(source)) return source
  if (!/[`~]/.test(source)) return normalizeProse(source)
  // Use CommonMark's actual code ranges, including nested fences and multi-backtick spans.
  let start = 0
  let output = ''
  visit(fromMarkdown(source), node => {
    if (node.type !== 'inlineCode' && node.type !== 'code') return
    const from = node.position?.start.offset
    const to = node.position?.end.offset
    if (from === undefined || to === undefined) return
    if (node.type === 'code' && !/^[ \t]*(?:`{3,}|~{3,})/.test(source.slice(from, to))) return
    output += normalizeProse(source.slice(start, from)) + source.slice(from, to)
    start = to
  })
  return output + normalizeProse(source.slice(start))
}

interface MarkdownProps { children: string; onPage?: (page: number) => void; paperId?: string }

export default memo(function Markdown({ children, onPage, paperId }: MarkdownProps) {
  const { t } = useI18n()
  return <div className="paper-markdown">
    <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath, pageCitations]} rehypePlugins={[[rehypeKatex, { throwOnError: false, strict: false, errorColor: 'currentColor' }]]}
      urlTransform={(url, key, node) => paperId && node.tagName === 'img' && key === 'src' && url.startsWith('crop:')
        ? url : defaultUrlTransform(url)}
      components={{
        p({ node, children }) {
          const hasFigure = paperId && node?.children.some(child => child.type === 'element' &&
            child.tagName === 'img' && String(child.properties.src).startsWith('crop:'))
          return hasFigure ? <div>{children}</div> : <p>{children}</p>
        },
        img({ src, alt, title }) {
          if (paperId && typeof src === 'string' && src.startsWith('crop:')) {
            return <figure className="paper-inline-figure">
              <img src={cropImage(paperId, src.slice(5))} alt={alt || ''} loading="lazy" />
              {alt && <figcaption>{alt}</figcaption>}
            </figure>
          }
          return <img src={src || undefined} alt={alt || ''} title={title} />
        },
        a({ href, children: label }) {
          const page = href?.match(/^#paper-page-([1-9]\d*)$/)
          if (page) return onPage
            ? <button type="button" className="paper-citation" onClick={() => onPage(Number(page[1]))} title={t('reader.jumpPage', { page: page[1] })}>{label}</button>
            : <span className="paper-citation">{label}</span>
          return <a href={href} target="_blank" rel="noreferrer">{label}</a>
        },
      }}>
      {normalizeMath(children)}
    </ReactMarkdown>
  </div>
})
