import { useI18n } from '../i18n'
import { memo } from 'react'
import ReactMarkdown from 'react-markdown'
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

// CommonMark consumes escaped brackets. Normalize paired TeX delimiters before
// parsing, skipping code spans and fenced code blocks so examples stay literal.
function normalizeMath(source: string) {
  const token = /^ {0,3}(`{3,}|~{3,})[^\n]*(?:\n|$)|(`+)|\\\\|\\\(|\\\[|(?<!\\)\$\$/gm
  let output = ''
  let start = 0
  for (let match; (match = token.exec(source)); ) {
    if (match[1]) {
      const fence = match[1]
      const close = new RegExp(`^ {0,3}${fence[0]}{${fence.length},}[ \\t]*(?:\\n|$)`, 'gm')
      close.lastIndex = token.lastIndex
      token.lastIndex = close.exec(source) ? close.lastIndex : source.length
      continue
    }
    if (match[2]) {
      const close = new RegExp(`(?<!\`)${match[2]}(?!\`)`, 'g')
      close.lastIndex = token.lastIndex
      if (close.exec(source)) token.lastIndex = close.lastIndex
      continue
    }
    if (match[0] === '\\\\') continue
    const inline = match[0] === '\\('
    const closing = inline ? '\\)' : match[0] === '\\[' ? '\\]' : '$$'
    const end = source.indexOf(closing, token.lastIndex)
    if (end < 0) continue
    const math = source.slice(token.lastIndex, end)
    output += source.slice(start, match.index)
    output += inline ? `$${math}$` : `\n\n$$\n${math.trim()}\n$$\n\n`
    start = end + closing.length
    token.lastIndex = start
  }
  return output + source.slice(start)
}

interface MarkdownProps { children: string; onPage?: (page: number) => void }

export default memo(function Markdown({ children, onPage }: MarkdownProps) {
  const { t } = useI18n()
  return <div className="paper-markdown">
    <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath, pageCitations]} rehypePlugins={[rehypeKatex]}
      components={{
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
