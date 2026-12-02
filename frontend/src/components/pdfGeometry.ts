import type { Rect } from '../types'

export type Point = { x: number; y: number }
export type Box = Point & { width: number; height: number }
export type TextPart = { page: number; text: string; rects: Box[] }

export const clamp = (n: number, max = 1) => Math.max(0, Math.min(n, max))

export function relativePoint(x: number, y: number, bounds: DOMRect): Point {
  return { x: clamp((x - bounds.left) / bounds.width), y: clamp((y - bounds.top) / bounds.height) }
}

export function dragBox(a: Point, b: Point): Box {
  return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y) }
}

export function imagePixels(box: Box, width: number, height: number): Box {
  const x = Math.floor(box.x * width + 1e-9)
  const y = Math.floor(box.y * height + 1e-9)
  return {
    x, y,
    width: Math.min(width, Math.ceil((box.x + box.width) * width - 1e-9)) - x,
    height: Math.min(height, Math.ceil((box.y + box.height) * height - 1e-9)) - y,
  }
}

export function captureImage(source: HTMLCanvasElement, box: Box): string {
  const pixels = imagePixels(box, source.width, source.height)
  const clip = source.ownerDocument.createElement('canvas')
  try {
    clip.width = pixels.width
    clip.height = pixels.height
    const ctx = clip.getContext('2d', { alpha: false })
    if (!ctx) throw new Error('reader.canvasUnavailable')
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, clip.width, clip.height)
    // A canvas CSS filter affects only display. drawImage reads its original pixels.
    ctx.drawImage(source, pixels.x, pixels.y, pixels.width, pixels.height, 0, 0, clip.width, clip.height)
    const png = clip.toDataURL('image/png')
    if (!png.startsWith('data:image/png;base64,')) throw new Error('reader.captureTooLarge')
    return png
  } finally {
    clip.width = clip.height = 0
  }
}

export function readBox(source: Rect, pageWidth: number, pageHeight: number): Box | null {
  let [x, y, right, bottom] = Array.isArray(source)
    ? source
    : [source.x ?? source.left ?? source.x0, source.y ?? source.top ?? source.y0,
      source.right ?? source.x1 ?? (source.x ?? source.left) + (source.width ?? source.w),
      source.bottom ?? source.y1 ?? (source.y ?? source.top) + (source.height ?? source.h)]
  if (![x, y, right, bottom].every(Number.isFinite)) return null
  // Older callers may supply coordinates in page units instead of fractions.
  if (Math.max(x, y, right, bottom) > 1.00001) {
    x /= pageWidth
    right /= pageWidth
    y /= pageHeight
    bottom /= pageHeight
  }
  const box = dragBox({ x: clamp(x), y: clamp(y) }, { x: clamp(right), y: clamp(bottom) })
  return box.width && box.height ? box : null
}

export function boxStyle(box: Box) {
  return { left: box.x * 100 + '%', top: box.y * 100 + '%', width: box.width * 100 + '%', height: box.height * 100 + '%' }
}

// Read only glyph-bearing nodes. Range.getClientRects() on an entire marked-content
// group can also return ancestor rectangles, covering adjacent columns or a whole page.
export function selectedParts(scroller: HTMLElement, selection: Selection): TextPart[] {
  if (!selection.rangeCount || selection.isCollapsed) return []
  const range = selection.getRangeAt(0)
  const pageOf = (node: Node) => (node.nodeType === 1 ? node as Element : node.parentElement)
    ?.closest<HTMLElement>('.textLayer')?.closest<HTMLElement>('[data-pdf-page]')
  const start = pageOf(range.startContainer)
  const end = pageOf(range.endContainer)
  if (!start || !end || !scroller.contains(start) || !scroller.contains(end)) return []
  const parts: TextPart[] = []
  for (let page = Number(start.dataset.pdfPage); page <= Number(end.dataset.pdfPage); page++) {
    const sheet = scroller.querySelector<HTMLElement>(`[data-pdf-page="${page}"]`)
    const layer = sheet?.querySelector('.textLayer')
    if (!layer || !sheet) continue
    const bounds = sheet.getBoundingClientRect()
    const slice = document.createRange()
    slice.selectNodeContents(layer)
    if (page === Number(start.dataset.pdfPage)) slice.setStart(range.startContainer, range.startOffset)
    if (page === Number(end.dataset.pdfPage)) slice.setEnd(range.endContainer, range.endOffset)
    const fragment = slice.cloneContents()
    fragment.querySelectorAll('br').forEach(br => br.replaceWith('\n'))
    const text = fragment.textContent?.trim()
    if (!text) continue
    const rects: Box[] = []
    const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT)
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!slice.intersectsNode(node)) continue
      const glyphs = document.createRange()
      glyphs.selectNodeContents(node)
      if (slice.startContainer === node) glyphs.setStart(node, slice.startOffset)
      if (slice.endContainer === node) glyphs.setEnd(node, slice.endOffset)
      for (const rect of glyphs.getClientRects()) {
        const box = dragBox(relativePoint(rect.left, rect.top, bounds), relativePoint(rect.right, rect.bottom, bounds))
        if (box.width > 0 && box.height > 0) rects.push(box)
      }
    }
    if (rects.length) parts.push({ page, text, rects })
  }
  return parts
}
