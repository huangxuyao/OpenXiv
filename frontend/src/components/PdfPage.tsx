import { readerError } from '../i18n/reader'
import { useI18n } from '../i18n'
import { memo, useEffect, useMemo, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent } from 'react'
import { TextLayer, type PDFDocumentProxy, type PDFPageProxy, type RenderTask } from 'pdfjs-dist'
import { paperPath } from '../api/client'
import type { Crop, Highlight } from '../types'
import { boxStyle, captureImage, clamp, dragBox, imagePixels, readBox, relativePoint, type Box, type Point } from './pdfGeometry'

interface Props {
  pdf: PDFDocumentProxy
  page: number
  width: number
  defaultRatio: number
  active: boolean
  cropMode: boolean
  highlights: Highlight[]
  crops: Crop[]
  onCapture: (page: number, bbox: Box, png: string, anchor: Point) => void
  onExisting: (crop: Crop, anchor: Point) => void
  onError: (message: string) => void
}

type Mark = { box: Box; id: string; title: string; crop?: Crop }
type Drag = { pointer: number; start: Point; box: Box }

function PdfPage({ pdf, page, width, defaultRatio, active, cropMode, highlights, crops, onCapture, onExisting, onError }: Props) {
  const { locale, t } = useI18n()
  const host = useRef<HTMLDivElement>(null)
  const sheet = useRef<HTMLDivElement>(null)
  const [naturalSize, setNaturalSize] = useState({ width: 612, height: 612 * defaultRatio })
  const [problem, setProblem] = useState<{ textLayer: boolean; detail: string } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [drag, setDrag] = useState<Drag | null>(null)
  const gesture = useRef<Drag | null>(null)
  const ignoredClick = useRef(false)
  const [preview, setPreview] = useState<{ mark: Mark; at: Point } | null>(null)

  useEffect(() => {
    const container = host.current
    if (!active || !container || width <= 0) return
    let disposed = false
    let task: RenderTask | undefined
    let textLayer: TextLayer | undefined
    let proxy: PDFPageProxy | undefined
    const canvas = document.createElement('canvas')
    const layer = document.createElement('div')
    layer.className = 'textLayer'
    setProblem(null)
    async function draw() {
      proxy = await pdf.getPage(page)
      if (disposed) return
      const natural = proxy.getViewport({ scale: 1 })
      setNaturalSize(previous => previous.width === natural.width && previous.height === natural.height
        ? previous : { width: natural.width, height: natural.height })
      const viewport = proxy.getViewport({ scale: width / natural.width })
      // Cap extra Retina oversampling while keeping every saved crop at least 2x.
      const density = Math.max(2, Math.min(window.devicePixelRatio || 1, 8192 / viewport.width,
        8192 / viewport.height, Math.sqrt(24_000_000 / (viewport.width * viewport.height))))
      const pixelWidth = Math.ceil(viewport.width * density)
      const pixelHeight = Math.ceil(viewport.height * density)
      if (Math.max(pixelWidth, pixelHeight) > 32767 || pixelWidth * pixelHeight > 160_000_000) {
        throw new Error('reader.canvasSize')
      }
      canvas.width = pixelWidth
      canvas.height = pixelHeight
      canvas.setAttribute('aria-hidden', 'true')
      layer.style.setProperty('--total-scale-factor', String(viewport.scale * proxy.userUnit))
      container!.replaceChildren(canvas, layer)
      task = proxy.render({
        canvas, viewport, background: '#ffffff',
        transform: [canvas.width / viewport.width, 0, 0, canvas.height / viewport.height, 0, 0],
      })
      await task.promise
      if (disposed) return
      canvas.dataset.ready = 'true'
      textLayer = new TextLayer({ textContentSource: proxy.streamTextContent({ includeMarkedContent: true }), viewport, container: layer })
      await textLayer.render()
    }
    draw().catch(error => {
      if (!disposed) setProblem({ textLayer: !!canvas.dataset.ready, detail: error instanceof Error ? error.message : String(error) })
    })
    return () => {
      disposed = true
      textLayer?.cancel()
      task?.cancel()
      container.replaceChildren()
      canvas.width = canvas.height = 0
      proxy?.cleanup()
    }
  }, [pdf, page, width, active, attempt])

  const marks = useMemo(() => {
    const items: Mark[] = []
    for (const highlight of highlights) {
      for (const [index, rect] of highlight.rects.entries()) {
        const box = readBox(rect, naturalSize.width, naturalSize.height)
        if (box) items.push({ box, id: highlight.id + '-' + index, title: highlight.note || highlight.text })
      }
    }
    for (const crop of crops) {
      const box = readBox(crop.bbox, naturalSize.width, naturalSize.height)
      if (box) items.push({ box, id: crop.id, title: crop.caption, crop })
    }
    return items
  }, [crops, highlights, naturalSize])

  const findMark = (at: Point) => marks.findLast(({ box }) => at.x >= box.x && at.y >= box.y &&
    at.x <= box.x + box.width && at.y <= box.y + box.height)
  const atPointer = (e: { clientX: number; clientY: number }) => relativePoint(e.clientX, e.clientY, sheet.current!.getBoundingClientRect())
  const startDrag = (e: ReactPointerEvent<HTMLDivElement>) => {
    ignoredClick.current = false
    setPreview(null)
    if (!(cropMode || e.altKey) || e.button !== 0 || !e.isPrimary || (e.target as Element).closest('button')) return
    e.preventDefault()
    if (!host.current?.querySelector('canvas[data-ready]')) return
    window.getSelection()?.removeAllRanges()
    const start = atPointer(e)
    gesture.current = { start, pointer: e.pointerId, box: dragBox(start, start) }
    setDrag(gesture.current)
    ignoredClick.current = true
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  const move = (e: ReactPointerEvent<HTMLDivElement>) => {
    const at = atPointer(e)
    const current = gesture.current
    if (current && current.pointer === e.pointerId) {
      current.box = dragBox(current.start, at)
      setDrag({ ...current })
    } else if (e.pointerType === 'mouse' && !e.buttons && !cropMode && !e.altKey) {
      const mark = findMark(at)
      setPreview(previous => mark ? previous?.mark.id === mark.id ? previous : { mark, at } : null)
    }
  }
  function resetDrag() {
    gesture.current = null
    setDrag(null)
  }
  useEffect(() => {
    if (!drag) return
    const escape = (e: KeyboardEvent) => { if (e.key === 'Escape') resetDrag() }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [!!drag])

  const finishDrag = (e: ReactPointerEvent<HTMLDivElement>) => {
    const current = gesture.current
    if (!current || current.pointer !== e.pointerId) return
    const box = dragBox(current.start, atPointer(e))
    resetDrag()
    const source = host.current?.querySelector<HTMLCanvasElement>('canvas[data-ready]')
    const bounds = e.currentTarget.getBoundingClientRect()
    if (!source || box.width * bounds.width < 4 || box.height * bounds.height < 4) return
    try {
      onCapture(page, box, captureImage(source, box), { x: e.clientX, y: e.clientY })
    } catch (error) {
      onError(error instanceof Error ? error.message : String(error))
    }
  }

  const canvas = drag ? host.current?.querySelector('canvas') : null
  const pixels = drag && canvas ? imagePixels(drag.box, canvas.width, canvas.height) : null
  return (
    <section className={`pdf-sheet${cropMode || drag ? ' crop-cursor' : ''}`} data-pdf-page={page} aria-label={t('reader.pageLabel', { page })}
      style={{ width, height: width * naturalSize.height / naturalSize.width }} ref={sheet}
      onPointerDownCapture={startDrag} onPointerMove={move} onPointerUp={finishDrag} onPointerCancel={resetDrag}
      onLostPointerCapture={resetDrag} onPointerLeave={() => setPreview(null)}
      onClick={e => {
        if (ignoredClick.current || cropMode || !window.getSelection()?.isCollapsed || (e.target as Element).closest('button')) return
        const mark = findMark(atPointer(e))
        if (mark?.crop) onExisting(mark.crop, { x: e.clientX, y: e.clientY })
      }}>
      <div className="pdf-surface" ref={host} />
      {active && marks.map(mark => <span key={mark.id} aria-hidden="true" style={boxStyle(mark.box)}
        className={mark.crop ? 'pdf-crop-mark' : 'pdf-highlight-mark'} />)}
      {drag && <div className="pdf-drag-box" style={boxStyle(drag.box)}>
        {pixels && <span>{pixels.width} × {pixels.height} px</span>}
      </div>}
      {active && preview && !drag && !cropMode && <aside role="tooltip" className="pdf-mark-preview"
        style={{ left: clamp(preview.at.x * width + 8, Math.max(0, width - 176)), top: clamp(preview.at.y * width * naturalSize.height / naturalSize.width + 12, Math.max(0, width * naturalSize.height / naturalSize.width - 86)) }}>
        {preview.mark.crop && <img alt="" src={paperPath(preview.mark.crop.paper_id, '/crops/' + preview.mark.crop.id + '/image')} />}
        {preview.mark.title || (preview.mark.crop && t(preview.mark.crop.is_ppt_clip ? 'reader.slides' : 'reader.capture'))}
      </aside>}
      {active && problem && <div className="pdf-page-error" role="alert">{t(problem.textLayer ? 'reader.textLayerFailed' : 'reader.pageFailed', { detail: readerError(problem.detail, locale) })}<button type="button" onClick={() => setAttempt(n => n + 1)}>{t('reader.retry')}</button></div>}
    </section>
  )
}

export default memo(PdfPage)
